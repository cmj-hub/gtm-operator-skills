#!/usr/bin/env python3
"""score_experiment.py: one variable per test, sending setup held fixed,
positive replies per sent as the metric, a sample floor per arm, and a
readout that claims no more than the counts and the test type allow."""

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
                type="copy", changes=["copy"], metric="positive_reply_rate", min_sent_per_arm=300)
    data.update(changes)
    return data


def reasons(data):
    return exp.check(data)["reasons"]


def run(args, stdin=None):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "score_experiment.py"), *args],
                          input=stdin, capture_output=True, text=True, timeout=10)


SIGNIFICANT = dict(baseline={"sent": 800, "positive_replies": 8}, variant={"sent": 800, "positive_replies": 26})
NOT_SIGNIFICANT = dict(baseline={"sent": 600, "positive_replies": 6}, variant={"sent": 580, "positive_replies": 11})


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

    def test_default_floor(self):
        data = card()
        del data["min_sent_per_arm"]
        self.assertEqual(exp.check(data)["min_sent_per_arm"], exp.DEFAULT_FLOOR)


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

    def test_significant_winner_passes(self):
        result = exp.check(card(conclusion="variant wins", **SIGNIFICANT))
        self.assertTrue(result["ok"], result["reasons"])
        self.assertLess(result["readout"]["p_value"], 0.05)

    def test_winner_without_significance_refused(self):
        rs = reasons(card(conclusion="variant wins", **NOT_SIGNIFICANT))
        self.assertTrue(any(r.startswith("not significant") for r in rs))

    def test_no_difference_is_an_allowed_call(self):
        result = exp.check(card(conclusion="no difference", **NOT_SIGNIFICANT))
        self.assertTrue(result["ok"], result["reasons"])

    def test_no_difference_refused_when_the_gap_is_real(self):
        rs = reasons(card(conclusion="no difference", **SIGNIFICANT))
        self.assertTrue(any(r.startswith("call contradicts the counts") for r in rs))

    def test_wrong_direction_refused(self):
        rs = reasons(card(conclusion="baseline wins", **SIGNIFICANT))
        self.assertTrue(any(r.startswith("call contradicts the counts") for r in rs))

    def test_too_few_positives_to_call(self):
        rs = reasons(card(conclusion="variant wins", min_sent_per_arm=300,
                          baseline={"sent": 2000, "positive_replies": 0},
                          variant={"sent": 2000, "positive_replies": 7}))
        self.assertTrue(any(r.startswith("too few positive replies") for r in rs))

    def test_claim_outside_the_test_type(self):
        rs = reasons(card(type="list", changes=["list"], conclusion="variant wins",
                          about=["copy"], **SIGNIFICANT))
        self.assertTrue(any(r.startswith("claim outside the test") for r in rs))

    def test_combined_cannot_name_the_winning_change(self):
        rs = reasons(card(type="combined", changes=["copy", "list"], conclusion="variant wins",
                          about=["copy"], **SIGNIFICANT))
        self.assertTrue(any(r.startswith("claim outside the test") for r in rs))


class Cli(unittest.TestCase):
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

    def test_scope_applies_to_no_difference(self):
        rs = reasons(card(type="list", changes=["list"], conclusion="no difference",
                          about=["copy"], **NOT_SIGNIFICANT))
        self.assertTrue(any(r.startswith("claim outside the test") for r in rs))

    def test_uneven_arms_cannot_call_a_winner(self):
        sparse = dict(baseline={"sent": 200, "positive_replies": 1},
                      variant={"sent": 20000, "positive_replies": 9})
        rs = reasons(card(conclusion="baseline wins", min_sent_per_arm=200, **sparse))
        self.assertTrue(any(r.startswith("arms too uneven") for r in rs))

    def test_huge_integer_exits_2(self):
        result = run(["--stdin"], stdin='{"min_sent_per_arm": 1' + "0" * 5000 + '}')
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)


class ReviewRound2(unittest.TestCase):
    """Codex reviews C and D on PR #45."""

    def test_thin_data_is_inconclusive_not_no_difference(self):
        empty = dict(baseline={"sent": 300, "positive_replies": 0}, variant={"sent": 300, "positive_replies": 0})
        self.assertEqual(exp.check(card(**empty))["suggested_call"], "inconclusive")
        rs = reasons(card(conclusion="no difference", **empty))
        self.assertTrue(any(r.startswith("too little data") for r in rs))
        self.assertEqual(reasons(card(conclusion="inconclusive", **empty)), [])

    def test_enough_data_still_supports_no_difference(self):
        self.assertEqual(exp.check(card(**NOT_SIGNIFICANT))["suggested_call"], "no difference")

    def test_sparse_non_replies_block_a_winner(self):
        near_all = dict(baseline={"sent": 300, "positive_replies": 296},
                        variant={"sent": 300, "positive_replies": 300})
        rs = reasons(card(conclusion="variant wins", **near_all))
        self.assertTrue(any(r.startswith("arms too uneven") for r in rs))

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
