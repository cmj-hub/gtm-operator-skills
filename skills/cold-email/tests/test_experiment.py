#!/usr/bin/env python3
"""score_experiment.py: one variable per test, sending setup held fixed,
positive replies or meetings per sent, a power floor per arm, and a
beta-binomial readout that can say no call yet."""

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
exp = module("score_experiment.py")


def card(**changes):
    data = dict(hypothesis="Naming the job post in line one lifts positive replies",
                type="copy", changes=["copy"], metric="positive_reply_rate",
                baseline_rate=0.02, lift=0.5, min_sent_per_arm=3823)
    data.update(changes)
    return data


def reasons(data):
    return exp.check(data)["reasons"]


def run(args, stdin=None):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "score_experiment.py"), *args],
                          input=stdin, capture_output=True, text=True, timeout=10)


WINNER = dict(baseline={"sent": 4000, "positive_replies": 80}, variant={"sent": 4000, "positive_replies": 200})
BASELINE_WINS = dict(baseline={"sent": 4000, "positive_replies": 200}, variant={"sent": 4000, "positive_replies": 80})
NO_CALL = dict(baseline={"sent": 4000, "positive_replies": 80}, variant={"sent": 4000, "positive_replies": 100})
WORKED = dict(baseline={"sent": 500, "positive_replies": 10}, variant={"sent": 500, "positive_replies": 18})


class Card(unittest.TestCase):
    def test_good_card_passes(self):
        result = exp.check(card())
        self.assertTrue(result["ok"], result["reasons"])
        self.assertEqual(result["stage"], "card")

    def test_missing_hypothesis(self):
        self.assertTrue(any(r.startswith("missing hypothesis") for r in reasons(card(hypothesis=""))))

    def test_two_variables_refused(self):
        self.assertTrue(any(r.startswith("more than one variable") for r in reasons(card(changes=["copy", "list"]))))

    def test_changes_must_match_type(self):
        self.assertTrue(any(r.startswith("changes do not match type") for r in reasons(card(changes=["list"]))))

    def test_sending_setup_must_stay_fixed(self):
        for dim in ("infrastructure", "timing"):
            rs = reasons(card(type="combined", changes=["copy", dim]))
            self.assertTrue(any(r.startswith("sending setup changes") for r in rs), dim)

    def test_combined_is_allowed_but_labelled(self):
        result = exp.check(card(type="combined", changes=["copy", "list"]))
        self.assertTrue(result["ok"], result["reasons"])
        self.assertIn("hypothesis", result["note"])

    def test_open_rate_metric_refused(self):
        self.assertTrue(any(r.startswith("wrong metric") for r in reasons(card(metric="open_rate"))))
        self.assertTrue(any(r.startswith("wrong metric") for r in reasons(card(metric="reply_rate"))))

    def test_floor_too_low(self):
        self.assertTrue(any(r.startswith("sample floor too low") for r in reasons(card(min_sent_per_arm=50))))

    def test_two_percent_to_three_percent_needs_3823(self):
        self.assertEqual(exp.required_per_arm(0.02, 0.03), 3823)
        self.assertEqual(exp.required_per_arm(0.02, 0.024), 21109)
        self.assertEqual(exp.required_per_arm(0.005, 0.01), 4671)
        self.assertEqual(exp.required_per_arm(0.003, 0.006), 7811)
        rs = reasons(card(min_sent_per_arm=3822))
        self.assertTrue(any("3823" in r for r in rs))
        self.assertTrue(exp.check(card())["ok"])

    def test_absolute_floor_still_binds(self):
        rs = reasons(card(baseline_rate=0.4, min_sent_per_arm=100))
        self.assertTrue(any(r.startswith("sample floor too low") and "200" in r for r in rs))

    def test_default_floor_comes_from_the_baseline(self):
        data = card()
        del data["min_sent_per_arm"]
        result = exp.check(data)
        self.assertEqual(result["required_per_arm"], 3823)
        self.assertEqual(result["min_sent_per_arm"], 3823)

    def test_missing_baseline_rate(self):
        data = card()
        del data["baseline_rate"]
        self.assertTrue(any(r.startswith("missing baseline rate") for r in reasons(data)))

    def test_meetings_per_sent_are_allowed(self):
        data = card(metric="meetings_per_sent", baseline_rate=0.003, lift=1.0)
        del data["min_sent_per_arm"]
        result = exp.check(data)
        self.assertTrue(result["ok"], result["reasons"])
        self.assertEqual(result["required_per_arm"], 7811)
        self.assertEqual(result["min_sent_per_arm"], 7811)

    def test_meetings_readout_uses_the_meetings_field(self):
        data = card(metric="meetings_per_sent", baseline_rate=0.003, lift=1.0, min_sent_per_arm=7811,
                    baseline={"sent": 7811, "meetings": 20},
                    variant={"sent": 7811, "meetings": 28})
        result = exp.check(data)
        self.assertTrue(result["ok"], result["reasons"])
        self.assertEqual(result["count_key"], "meetings")
        self.assertIn(result["suggested_call"], ("no call yet", "variant wins", "drop variant / retain control"))


class Readout(unittest.TestCase):
    def test_running_without_a_call_is_fine(self):
        result = exp.check(card(baseline={"sent": 120, "positive_replies": 1},
                                variant={"sent": 118, "positive_replies": 3}))
        self.assertTrue(result["ok"], result["reasons"])
        self.assertEqual(result["stage"], "running")

    def test_early_call_refused(self):
        rs = reasons(card(baseline={"sent": 120, "positive_replies": 1},
                          variant={"sent": 118, "positive_replies": 6}, conclusion="variant wins"))
        self.assertTrue(any(r.startswith("concluded early") for r in rs))

    def test_posterior_winner_passes(self):
        result = exp.check(card(conclusion="variant wins", about=["copy"], **WINNER))
        self.assertTrue(result["ok"], result["reasons"])
        self.assertGreaterEqual(result["readout"]["p_lift"], 0.95)
        self.assertEqual(result["readout"]["call"], "variant wins")

    def test_drop_variant_when_probability_is_at_most_five_percent(self):
        result = exp.check(card(conclusion="drop variant / retain control", about=["copy"], **BASELINE_WINS))
        self.assertTrue(result["ok"], result["reasons"])
        self.assertLessEqual(result["readout"]["p_lift"], 0.05)

    def test_worked_example_ten_vs_eighteen_is_no_call_yet(self):
        self.assertEqual(exp.decide(500, 10, 500, 18, 0.5), "no call yet")
        p = exp.probability(500, 10, 500, 18, 1.5)
        self.assertGreater(p, 0.05)
        self.assertLess(p, 0.95)
        self.assertEqual(exp.probability(500, 10, 500, 18, 1.5), p)
        looked = exp.check(card(min_sent_per_arm=500, conclusion="variant wins", **WORKED))
        self.assertEqual(looked["readout"]["call"], "no call yet")
        self.assertTrue(any(r.startswith("no call yet") for r in looked["reasons"]))
        self.assertTrue(any("3823" in r for r in looked["reasons"]))

    def test_inconclusive_at_a_powered_floor_exits_clean(self):
        result = exp.check(card(conclusion="no call yet", **NO_CALL))
        self.assertTrue(result["ok"], result["reasons"])
        self.assertEqual(result["suggested_call"], "no call yet")
        self.assertEqual(result["readout"]["call"], "no call yet")
        alias = exp.check(card(conclusion="inconclusive", **NO_CALL))
        self.assertTrue(alias["ok"], alias["reasons"])

    def test_winner_claim_on_a_close_read_is_refused(self):
        rs = reasons(card(conclusion="variant wins", **NO_CALL))
        self.assertTrue(any(r.startswith("no call yet") for r in rs))

    def test_wrong_direction_refused(self):
        rs = reasons(card(conclusion="drop variant / retain control", **WINNER))
        self.assertTrue(any(r.startswith("call contradicts the counts") for r in rs))

    def test_quiet_call_refused_when_the_counts_pick_a_winner(self):
        rs = reasons(card(conclusion="no call yet", **WINNER))
        self.assertTrue(any(r.startswith("call contradicts the counts") for r in rs))

    def test_too_few_meetings_to_call(self):
        data = card(metric="meetings_per_sent", baseline_rate=0.003, lift=1.0, min_sent_per_arm=7811,
                    conclusion="variant wins",
                    baseline={"sent": 7811, "meetings": 0},
                    variant={"sent": 7811, "meetings": 7})
        self.assertTrue(any(r.startswith("too few meetings") for r in reasons(data)))

    def test_too_few_positives_to_call(self):
        rs = reasons(card(conclusion="variant wins",
                          baseline={"sent": 4000, "positive_replies": 0},
                          variant={"sent": 4000, "positive_replies": 7}))
        self.assertTrue(any(r.startswith("too few positive replies") for r in rs))

    def test_claim_outside_the_test_type(self):
        rs = reasons(card(type="list", changes=["list"], conclusion="variant wins",
                          about=["copy"], **WINNER))
        self.assertTrue(any(r.startswith("claim outside the test") for r in rs))

    def test_combined_cannot_name_the_winning_change(self):
        rs = reasons(card(type="combined", changes=["copy", "list"], conclusion="variant wins",
                          about=["copy"], **WINNER))
        self.assertTrue(any(r.startswith("claim outside the test") for r in rs))

    def test_no_call_does_not_claim_a_finding(self):
        result = exp.check(card(type="list", changes=["list"], conclusion="no call yet",
                                about=["copy"], **NO_CALL))
        self.assertTrue(result["ok"], result["reasons"])


class Cli(unittest.TestCase):
    def test_worked_example_file_says_no_call_yet(self):
        result = run(["--file", str(EXAMPLES / "experiment-nocall.json")])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("no call yet", result.stdout)
        self.assertIn("3823", result.stdout)
        self.assertTrue(result.stdout.strip().splitlines()[-1].startswith("Next: "))

    def test_card_example_passes(self):
        result = run(["--file", str(EXAMPLES / "experiment.json")])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(result.stdout.strip().splitlines()[-1].startswith("Next: "))

    def test_early_example_refused(self):
        result = run(["--file", str(EXAMPLES / "experiment-early.json")])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = [l for l in result.stdout.splitlines() if l.startswith("- ")]
        self.assertTrue(lines and all(" → " in l for l in lines))
        self.assertEqual(result.stdout.strip().splitlines()[-1], NEXT_FIX)

    def test_json_has_fixes_and_next(self):
        data = json.loads(run(["--file", str(EXAMPLES / "experiment-early.json"), "--json"]).stdout)
        self.assertEqual(len(data["fixes"]), len(data["reasons"]))
        self.assertEqual(data["next"], NEXT_FIX)

    def test_bad_input_exits_2_without_echo(self):
        canary = "super-secret-token"
        cases = ['{"hypothesis": "' + canary, "[]",
                 '{"changes": "copy"}',
                 '{"baseline": {"sent": 10, "positive_replies": 11}}',
                 '{"baseline": {"sent": -1, "positive_replies": 0}}',
                 '{"conclusion": "' + canary + '"}']
        for stdin in cases:
            result = run(["--stdin"], stdin=stdin)
            self.assertEqual(result.returncode, 2, stdin)
            self.assertNotIn(canary, result.stdout + result.stderr)
            self.assertNotIn("Traceback", result.stderr)


class ReviewFixes(unittest.TestCase):
    """Codex review A on PR #45."""

    def test_conclusion_without_counts_refused(self):
        rs = reasons(card(conclusion="variant wins", about=["offer"]))
        self.assertTrue(any(r.startswith("concluded early") for r in rs))

    def test_a_winner_still_cannot_claim_another_variable(self):
        rs = reasons(card(type="list", changes=["list"], conclusion="variant wins",
                          about=["copy"], **WINNER))
        self.assertTrue(any(r.startswith("claim outside the test") for r in rs))

    def test_direction_follows_the_counts(self):
        sparse = dict(baseline={"sent": 200, "positive_replies": 1},
                      variant={"sent": 20000, "positive_replies": 9})
        data = card(baseline_rate=0.4, min_sent_per_arm=200, **sparse)
        self.assertEqual(exp.check(data)["suggested_call"], "drop variant / retain control")
        rs = reasons(card(conclusion="variant wins", baseline_rate=0.4, min_sent_per_arm=200, **sparse))
        self.assertTrue(any(r.startswith("call contradicts the counts") for r in rs))

    def test_huge_integer_exits_2(self):
        result = run(["--stdin"], stdin='{"min_sent_per_arm": 1' + "0" * 5000 + '}')
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)


class ReviewRound2(unittest.TestCase):
    """Codex reviews C and D on PR #45."""

    def test_thin_data_is_no_call_yet(self):
        empty = dict(baseline={"sent": 4000, "positive_replies": 0}, variant={"sent": 4000, "positive_replies": 0})
        self.assertEqual(exp.check(card(**empty))["suggested_call"], "no call yet")
        rs = reasons(card(conclusion="variant wins", **empty))
        self.assertTrue(any(r.startswith("too few positive replies") for r in rs))
        self.assertEqual(reasons(card(conclusion="no call yet", **empty)), [])

    def test_a_close_powered_read_is_no_call_yet(self):
        self.assertEqual(exp.check(card(**NO_CALL))["suggested_call"], "no call yet")

    def test_a_rate_already_near_one_cannot_clear_a_fifty_percent_lift(self):
        near_all = dict(baseline={"sent": 300, "positive_replies": 296},
                        variant={"sent": 300, "positive_replies": 300})
        result = exp.check(card(baseline_rate=0.2, min_sent_per_arm=300, **near_all))
        self.assertEqual(result["suggested_call"], "drop variant / retain control")
        rs = reasons(card(conclusion="variant wins", baseline_rate=0.2, min_sent_per_arm=300, **near_all))
        self.assertTrue(any(r.startswith("call contradicts the counts") for r in rs))

    def test_no_difference_is_rejected_input(self):
        result = run(["--stdin"], stdin='{"conclusion": "no difference"}')
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)

    def test_big_and_non_finite_numbers_exit_2(self):
        big = "1" + "0" * 400
        cases = ['{"baseline":{"sent":%s,"positive_replies":1},"variant":{"sent":%s,"positive_replies":2}}' % (big, big),
                 '{"min_sent_per_arm":NaN}']
        for stdin in cases:
            result = run(["--stdin"], stdin=stdin)
            self.assertEqual(result.returncode, 2, stdin[:60])
            self.assertNotIn("Traceback", result.stderr)

    def test_lone_surrogate_exits_2(self):
        for extra in ([], ["--json"]):
            result = run(["--stdin", *extra], stdin='{"hypothesis":"x","type":"copy","changes":["copy"],"metric":"\\ud800"}')
            self.assertEqual(result.returncode, 2, extra)
            self.assertNotIn("Traceback", result.stderr)

    def test_bad_arguments_are_not_echoed(self):
        result = run(["--super-secret-canary"])
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("canary", result.stdout + result.stderr)


class ReviewRound4(unittest.TestCase):
    """Codex reviews G and H on PR #45: never extend a test after looking."""

    def test_refusals_never_advise_running_longer_after_a_look(self):
        for name, fix in exp.FIXES:
            self.assertNotIn("keep running", fix, name)
            self.assertNotIn("higher floor", fix, name)
        doc = (ROOT / "skills" / "cold-email" / "modes" / "test.md").read_text(encoding="utf-8")
        self.assertNotIn("keep running", doc)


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
            {"changes": self.CANARY},
            {"baseline": {"sent": self.CANARY, "positive_replies": 0}},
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
