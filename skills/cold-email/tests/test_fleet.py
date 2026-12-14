#!/usr/bin/env python3
"""score_fleet.py: one verdict per sending domain, sample floors before any
cancel, a refused cancel on a fixable or under-sampled domain, and a
promote / buy count that never cancels into a shortfall."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from native_test_support import module

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
NEXT_FIX = "Next: fix the lines above and run this again."
fleet = module("score_fleet.py")

CLEAN_AUTH = {"spf": True, "dkim": True, "dmarc": True}


def domain(name, **changes):
    row = dict(domain=name, status="active", age_days=90, sent=600, replies=9,
               bounces=6, bounces_recipient=0, bounces_sender=0, auth=CLEAN_AUTH,
               blocklisted=False)
    row.update(changes)
    return row


IDLE = dict(sent=0, replies=0, bounces=0)


def verdict(row, **fleet_fields):
    data = dict(as_of="2026-12-10", domains=[row], **fleet_fields)
    return fleet.plan(data)["domains"][0]["verdict"]


def run(args, stdin=None):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "score_fleet.py"), *args],
                          input=stdin, capture_output=True, text=True, timeout=10)


class Verdicts(unittest.TestCase):
    def test_healthy(self):
        self.assertEqual(verdict(domain("a.example")), "HEALTHY")

    def test_warmup_and_reserve_are_not_judged(self):
        self.assertEqual(verdict(domain("a.example", status="warmup", **IDLE)), "WARMING")
        self.assertEqual(verdict(domain("a.example", status="reserve", **IDLE)), "RESERVE")

    def test_young_domain_never_judged_on_replies(self):
        self.assertEqual(verdict(domain("a.example", age_days=12, replies=0)), "TOO_YOUNG")
        self.assertEqual(verdict(domain("a.example", age_days=None, first_send=None)), "TOO_YOUNG")

    def test_age_from_first_send(self):
        self.assertEqual(verdict(domain("a.example", age_days=None, first_send="2026-11-30", replies=0)),
                         "TOO_YOUNG")
        self.assertEqual(verdict(domain("a.example", age_days=None, first_send="2026-08-01")), "HEALTHY")

    def test_under_send_floor(self):
        self.assertEqual(verdict(domain("a.example", sent=150, replies=0, bounces=1)), "LOW_SAMPLE")

    def test_fixable_auth_is_never_burned(self):
        row = domain("a.example", auth={"spf": True, "dkim": False, "dmarc": True},
                     replies=0, bounces=60, bounces_sender=40, bounces_recipient=5)
        self.assertEqual(verdict(row), "AUTH_FIX")
        self.assertEqual(verdict(domain("a.example", auth="fail")), "AUTH_FIX")

    def test_unknown_auth_is_checked_first(self):
        self.assertEqual(verdict(domain("a.example", auth="unknown")), "CHECK_AUTH")
        self.assertEqual(verdict(domain("a.example", auth={"spf": True, "dkim": None, "dmarc": True})),
                         "CHECK_AUTH")

    def test_blocklist_is_burned_at_any_age(self):
        self.assertEqual(verdict(domain("a.example", blocklisted=True, age_days=10, sent=20, replies=0, bounces=0)), "BURNED")

    def test_bounces_need_a_classified_sample(self):
        row = domain("a.example", bounces=40, bounces_sender=8, bounces_recipient=4)
        self.assertEqual(verdict(row), "BOUNCE_SAMPLE")

    def test_bounce_split_names_the_disease(self):
        self.assertEqual(verdict(domain("a.example", bounces=40, bounces_recipient=36, bounces_sender=4)),
                         "LIST_PROBLEM")
        self.assertEqual(verdict(domain("a.example", bounces=40, bounces_recipient=10, bounces_sender=30)),
                         "BURNED")
        self.assertEqual(verdict(domain("a.example", bounces=40, bounces_recipient=24, bounces_sender=16)),
                         "MIXED")

    def test_low_replies_need_placement_and_a_control(self):
        quiet = dict(replies=2)
        self.assertEqual(verdict(domain("a.example", **quiet)), "PLACEMENT_TEST")
        self.assertEqual(verdict(domain("a.example", placement_inbox=0.4, **quiet)), "PLACEMENT_TEST")
        self.assertEqual(verdict(domain("a.example", placement_inbox=0.4, control_inbox=0.9, **quiet)),
                         "BURNED")
        self.assertEqual(verdict(domain("a.example", placement_inbox=0.4, control_inbox=0.5, **quiet)),
                         "COPY_PROBLEM")
        self.assertEqual(verdict(domain("a.example", placement_inbox=0.9, **quiet)), "NOT_DELIVERABILITY")

    def test_thresholds_are_settable(self):
        row = domain("a.example", replies=4)  # 0.67% reply rate
        self.assertEqual(verdict(row), "PLACEMENT_TEST")
        self.assertEqual(verdict(row, thresholds={"reply_floor": 0.005}), "HEALTHY")


class Capacity(unittest.TestCase):
    def burned(self, name):
        return domain(name, bounces=40, bounces_recipient=5, bounces_sender=35)

    def test_promote_reserve_before_buying(self):
        data = dict(as_of="2026-12-10", daily_target=60, per_domain_daily=20,
                    domains=[domain("a.example"), domain("b.example"), self.burned("c.example"),
                             domain("r.example", status="reserve", **IDLE)])
        result = fleet.plan(data)
        self.assertEqual(result["capacity"]["promote"], ["r.example"])
        self.assertEqual(result["capacity"]["buy"], 0)
        self.assertEqual(result["domains"][2]["verdict"], "BURNED")

    def test_never_cancel_into_a_shortfall(self):
        data = dict(as_of="2026-12-10", daily_target=60, per_domain_daily=20,
                    domains=[domain("a.example"), domain("b.example"), self.burned("c.example")])
        result = fleet.plan(data)
        self.assertEqual(result["domains"][2]["verdict"], "HOLD_CANCEL")
        self.assertEqual(result["capacity"]["buy"], 1)

    def test_blocklisted_domain_is_not_held(self):
        data = dict(as_of="2026-12-10", daily_target=60, per_domain_daily=20,
                    domains=[domain("a.example"), domain("b.example"),
                             domain("c.example", blocklisted=True)])
        result = fleet.plan(data)
        self.assertEqual(result["domains"][2]["verdict"], "BURNED")
        self.assertEqual(result["capacity"]["buy"], 1)

    def test_warming_domains_count_toward_the_buy(self):
        data = dict(as_of="2026-12-10", daily_target=60, per_domain_daily=20,
                    domains=[domain("a.example"), domain("b.example"),
                             domain("w.example", status="warmup", **IDLE)])
        self.assertEqual(fleet.plan(data)["capacity"]["buy"], 0)

    def test_no_target_skips_capacity(self):
        result = fleet.plan(dict(as_of="2026-12-10", domains=[domain("a.example")]))
        self.assertIsNone(result["capacity"])


class ProposedCancels(unittest.TestCase):
    def test_cancel_refused_unless_burned(self):
        data = dict(as_of="2026-12-10", proposed_cancel=["a.example", "y.example", "z.example"],
                    domains=[domain("a.example", age_days=10),
                             domain("y.example", auth={"spf": True, "dkim": False, "dmarc": True}),
                             domain("z.example", blocklisted=True)])
        result = fleet.plan(data)
        refused = [r for r in result["reasons"] if r.startswith("cancel refused")]
        self.assertEqual(len(refused), 2)
        self.assertTrue(any("a.example" in r and "TOO_YOUNG" in r for r in refused))
        self.assertTrue(any("y.example" in r and "AUTH_FIX" in r for r in refused))

    def test_unknown_domain_in_cancel_list(self):
        data = dict(as_of="2026-12-10", proposed_cancel=["nope.example"], domains=[domain("a.example")])
        self.assertTrue(any("not in domains" in r for r in fleet.plan(data)["reasons"]))


class Cli(unittest.TestCase):
    def test_healthy_example_passes(self):
        result = run(["--file", str(EXAMPLES / "fleet-healthy.json")])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(result.stdout.strip().splitlines()[-1].startswith("Next: "))

    def test_mixed_example_lists_actions(self):
        result = run(["--file", str(EXAMPLES / "fleet.json")])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        actions = [l for l in result.stdout.splitlines() if l.startswith("- ")]
        self.assertTrue(actions)
        self.assertTrue(all(" → " in l for l in actions))
        self.assertEqual(result.stdout.strip().splitlines()[-1], NEXT_FIX)

    def test_json_has_fixes_and_next(self):
        data = json.loads(run(["--file", str(EXAMPLES / "fleet.json"), "--json"]).stdout)
        self.assertEqual(len(data["fixes"]), len(data["reasons"]))
        self.assertEqual(data["next"], NEXT_FIX)

    def test_bad_input_exits_2_without_echo(self):
        canary = "super-secret-token"
        cases = ['{"domains": "' + canary, "[]", '{"domains": []}',
                 '{"domains": [{"domain": "a.example", "sent": -1}]}',
                 '{"domains": [{"domain": "a.example", "sent": 10, "replies": 20}]}',
                 '{"domains": [{"domain": "a.example", "sent": 10, "bounces": 2, "bounces_sender": 3}]}',
                 '{"as_of": "' + canary + '", "domains": [{"domain": "a.example"}]}']
        for stdin in cases:
            result = run(["--stdin"], stdin=stdin)
            self.assertEqual(result.returncode, 2, stdin)
            self.assertNotIn(canary, result.stdout + result.stderr)
            self.assertNotIn("Traceback", result.stderr)


class ReviewFixes(unittest.TestCase):
    """Codex review A on PR #45."""

    def test_unsafe_reserve_is_not_promoted(self):
        data = dict(as_of="2026-12-10", daily_target=40, per_domain_daily=20,
                    domains=[domain("a.example"),
                             domain("r.example", status="reserve", auth="fail", blocklisted=True, **IDLE)])
        result = fleet.plan(data)
        self.assertEqual(result["domains"][1]["verdict"], "BURNED")
        self.assertEqual(result["capacity"]["promote"], [])
        self.assertEqual(result["capacity"]["buy"], 1)
        data["domains"][1].update(blocklisted=False)
        result = fleet.plan(data)
        self.assertEqual(result["domains"][1]["verdict"], "AUTH_FIX")
        self.assertEqual(result["capacity"]["promote"], [])

    def test_failed_auth_is_not_usable_capacity(self):
        data = dict(as_of="2026-12-10", daily_target=40, per_domain_daily=20,
                    domains=[domain("a.example"),
                             domain("f.example", auth="fail", **IDLE),
                             domain("c.example", bounces=40, bounces_recipient=5, bounces_sender=35)])
        result = fleet.plan(data)
        self.assertEqual(result["capacity"]["usable_now"], 20)
        self.assertEqual(result["domains"][2]["verdict"], "HOLD_CANCEL")
        self.assertEqual(result["capacity"]["repairable"], 1)
        self.assertEqual(result["capacity"]["buy"], 0)

    def test_warming_does_not_hide_a_current_shortfall(self):
        data = dict(as_of="2026-12-10", daily_target=40, per_domain_daily=20,
                    domains=[domain("a.example"), domain("w.example", status="warmup", age_days=2, **IDLE)])
        result = fleet.plan(data)
        self.assertFalse(result["ok"])
        self.assertEqual(result["capacity"]["buy"], 0)
        self.assertTrue(any("short by 20" in r for r in result["reasons"]))
        self.assertTrue(any("warming" in f for f in result["fixes"]))

    def test_hold_cancel_waits_for_a_warming_replacement(self):
        data = dict(as_of="2026-12-10", daily_target=40, per_domain_daily=20,
                    domains=[domain("a.example"),
                             domain("c.example", bounces=40, bounces_recipient=5, bounces_sender=35),
                             domain("w.example", status="warmup", age_days=10, **IDLE)])
        held = fleet.plan(data)["domains"][1]
        self.assertEqual(held["verdict"], "HOLD_CANCEL")
        self.assertNotIn("buy", held["action"])

    def test_status_and_threshold_types(self):
        cases = ['{"domains":[{"domain":"a.example","status":["active"]}]}',
                 '{"thresholds":{"min_classified_bounces":0},"domains":[{"domain":"a.example"}]}',
                 '{"thresholds":{"reply_floor":2},"domains":[{"domain":"a.example"}]}',
                 '{"domains":[{"domain":"a.example","sent":1' + "0" * 5000 + '}]}']
        for stdin in cases:
            result = run(["--stdin"], stdin=stdin)
            self.assertEqual(result.returncode, 2, stdin[:80])
            self.assertNotIn("Traceback", result.stderr)


class ReviewRound2(unittest.TestCase):
    """Codex reviews C and D on PR #45."""

    BURNED_ROW = dict(replies=0, placement_inbox=0.1, control_inbox=0.9)

    def test_no_capacity_means_no_cancel_now(self):
        data = dict(as_of="2026-12-10", domains=[domain("a.example", **self.BURNED_ROW)],
                    proposed_cancel=["a.example"])
        result = fleet.plan(data)
        row = result["domains"][0]
        self.assertEqual(row["verdict"], "BURNED")
        self.assertNotIn("now", row["action"])
        self.assertIn("daily_target", row["action"])
        self.assertTrue(any(r.startswith("cancel refused: a.example") for r in result["reasons"]))

    def test_blocklisted_still_cancels_without_capacity(self):
        data = dict(as_of="2026-12-10", domains=[domain("a.example", blocklisted=True)],
                    proposed_cancel=["a.example"])
        result = fleet.plan(data)
        self.assertIn("now", result["domains"][0]["action"])
        self.assertFalse(any(r.startswith("cancel refused") for r in result["reasons"]))

    def test_repairable_reserve_and_warmup_count_before_buying(self):
        for status in ("reserve", "warmup"):
            data = dict(as_of="2026-12-10", daily_target=40, per_domain_daily=20,
                        domains=[domain("a.example"),
                                 domain("r.example", status=status, auth="fail", **IDLE)])
            cap = fleet.plan(data)["capacity"]
            self.assertEqual((cap["repairable"], cap["buy"]), (1, 0), status)

    def test_missing_counts_are_not_zero(self):
        row = domain("a.example", placement_inbox=0.2, control_inbox=0.9)
        for key in ("replies", "bounces", "sent"):
            partial = {k: v for k, v in row.items() if k != key}
            self.assertEqual(verdict(partial), "NEEDS_DATA", key)
        self.assertNotEqual(verdict(domain("a.example", replies=0, bounces=0)), "NEEDS_DATA")

    def test_big_and_non_finite_numbers_exit_2(self):
        cases = ['{"daily_target":1' + "0" * 400 + ',"per_domain_daily":20,"domains":[{"domain":"a.example"}]}',
                 '{"domains":[{"domain":"a.example","sent":1' + "0" * 400 + '}]}',
                 '{"thresholds":{"bounce_ceiling":NaN},"domains":[{"domain":"a.example"}]}',
                 '{"domains":[{"domain":"a.example","placement_inbox":Infinity}]}']
        for stdin in cases:
            result = run(["--stdin"], stdin=stdin)
            self.assertEqual(result.returncode, 2, stdin[:60])
            self.assertNotIn("Traceback", result.stderr)

    def test_lone_surrogate_exits_2(self):
        for extra in ([], ["--json"]):
            result = run(["--stdin", *extra], stdin='{"domains":[{"domain":"\\ud800","auth":"pass","age_days":90,"sent":600,"replies":9,"bounces":0}]}')
            self.assertEqual(result.returncode, 2, extra)
            self.assertNotIn("Traceback", result.stderr)

    def test_bad_arguments_are_not_echoed(self):
        result = run(["--super-secret-canary"])
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("canary", result.stdout + result.stderr)


class ReviewRound4(unittest.TestCase):
    """Codex reviews G and H on PR #45."""

    def test_young_or_undated_domain_without_counts_is_not_capacity(self):
        burned = dict(domain="burned.example", age_days=90, auth="pass", sent=600, replies=0, bounces=0,
                      placement_inbox=0.1, control_inbox=0.9)
        for replacement in (dict(domain="replacement.example", age_days=1, auth="pass"),
                            dict(domain="replacement.example", auth="pass")):
            result = fleet.plan(dict(as_of="2026-12-10", daily_target=20, per_domain_daily=20,
                                     domains=[dict(burned), replacement]))
            verdicts = [d["verdict"] for d in result["domains"]]
            self.assertEqual(verdicts, ["HOLD_CANCEL", "NEEDS_DATA"], replacement)
            self.assertEqual(result["capacity"]["usable_now"], 0)

    def test_falsy_values_of_the_wrong_type_exit_2(self):
        cases = ['{"domains":[{"domain":"a.example","status":[]}]}',
                 '{"domains":[{"domain":"a.example","status":false}]}',
                 '{"domains":[{"domain":"a.example","status":0}]}',
                 '{"thresholds":[],"domains":[{"domain":"a.example"}]}',
                 '{"proposed_cancel":"","domains":[{"domain":"a.example"}]}']
        for stdin in cases:
            result = run(["--stdin"], stdin=stdin)
            self.assertEqual(result.returncode, 2, stdin)


class ReviewRound5(unittest.TestCase):
    """Codex review I on PR #45: missing counts earn no capacity credit."""

    BURNED = dict(domain="burned.example", age_days=90, auth="pass", sent=600, bounces=0,
                  placement_inbox=0.1, control_inbox=0.9)

    def test_unmeasured_domain_is_not_repair_credit(self):
        result = fleet.plan(dict(as_of="2026-12-10", daily_target=20, per_domain_daily=20,
                                 domains=[dict(self.BURNED)]))
        cap = result["capacity"]
        self.assertEqual(result["domains"][0]["verdict"], "NEEDS_DATA")
        self.assertEqual((cap["repairable"], cap["unmeasured"], cap["waiting"], cap["buy"]), (0, 1, 0, 1))
        self.assertTrue(any("measure" in f for f in result["fixes"]), result["fixes"])

    def test_unmeasured_domain_with_auth_trouble_is_not_repair_credit(self):
        for auth in ("fail", "unknown"):
            result = fleet.plan(dict(as_of="2026-12-10", daily_target=20, per_domain_daily=20,
                                     domains=[dict(self.BURNED, auth=auth)]))
            cap, d = result["capacity"], result["domains"][0]
            self.assertEqual((cap["repairable"], cap["unmeasured"], cap["waiting"], cap["buy"]), (0, 1, 0, 1), auth)
            self.assertIn("replies", d["why"], auth)
            self.assertIn("missing counts", d["action"], auth)

    def test_adding_the_count_turns_it_into_a_held_cancel(self):
        result = fleet.plan(dict(as_of="2026-12-10", daily_target=20, per_domain_daily=20,
                                 domains=[dict(self.BURNED, replies=0)]))
        self.assertEqual(result["domains"][0]["verdict"], "HOLD_CANCEL")
        self.assertEqual(result["capacity"]["buy"], 1)


class BadInputNext(unittest.TestCase):
    CANARY = "PRIVATE_INPUT_CANARY"

    def assert_bad_input(self, result):
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertNotIn(self.CANARY, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.splitlines()[-1].startswith("Next:"), result.stderr)

    def test_invalid_json_and_types_end_with_next(self):
        cases = ['{"private": "' + self.CANARY, json.dumps([self.CANARY])]
        cases += [json.dumps(data) for data in (
            {"domains": self.CANARY},
            {"domains": [{"domain": "a.example", "sent": self.CANARY}]},
        )]
        for payload in cases:
            for extra in ([], ["--json"]):
                with self.subTest(payload=payload, extra=extra):
                    self.assert_bad_input(run(["--stdin", *extra], stdin=payload))

    def test_usage_errors_end_with_next(self):
        cases = [[], ["--" + self.CANARY], ["--file"],
                 ["--stdin", "--file", self.CANARY], ["--json=" + self.CANARY]]
        for args in cases:
            with self.subTest(args=args):
                self.assert_bad_input(run(args))

    def test_file_errors_end_with_next(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            invalid_json = root / (self.CANARY + ".json")
            invalid_json.write_text('{"private": "' + self.CANARY, encoding="utf-8")
            invalid_utf8 = root / (self.CANARY + ".txt")
            invalid_utf8.write_bytes(b"\xff")
            for path in (root / self.CANARY, root, invalid_json, invalid_utf8):
                with self.subTest(path=path):
                    self.assert_bad_input(run(["--file", str(path)]))


if __name__ == "__main__":
    unittest.main()
