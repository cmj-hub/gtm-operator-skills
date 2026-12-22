"""Real CLI bad-input errors end with a safe next step."""

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANARY = "private-input-canary-948"


class BadInputNext(unittest.TestCase):
    def check_cases(self, script, cases):
        for args, stdin in cases:
            with self.subTest(script=script, args=args, stdin=stdin):
                result = subprocess.run(
                    [sys.executable, str(ROOT / script), *args],
                    input=stdin, capture_output=True, text=True, timeout=5,
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("Traceback", result.stderr)
                self.assertNotIn(CANARY, result.stderr + result.stdout)
                self.assertTrue(result.stderr.splitlines()[-1].startswith("Next:"), result.stderr)

    def test_decoy_validator_bad_input_next(self):
        self.check_cases('scripts/decoy_validator.py', [
            (["--unknown-" + CANARY], None),
            (["--format", CANARY], None),
            ([], None),
            (['--file', str(ROOT / "no-such-next-input")], None),
            (['--file'], None),
            (["--stdin"], '{"private": "' + CANARY),
            (["--stdin"], '["' + CANARY + '"]'),
        ])

    def test_pocket_price_waterfall_bad_input_next(self):
        self.check_cases('scripts/pocket_price_waterfall.py', [
            (["--unknown-" + CANARY], None),
            (["--format", CANARY], None),
            ([], None),
            (['--file', str(ROOT / "no-such-next-input")], None),
            (['--file'], None),
        ])

    def test_score_anchor_bad_input_next(self):
        self.check_cases('scripts/score_anchor.py', [
            (["--unknown-" + CANARY], None),
            (["--format", CANARY], None),
            ([], None),
            (['--file', str(ROOT / "no-such-next-input")], None),
            (['--file'], None),
            (["--stdin"], '{"private": "' + CANARY),
            (["--stdin"], '["' + CANARY + '"]'),
        ])

    def test_score_price_bad_input_next(self):
        self.check_cases('scripts/score_price.py', [
            (["--unknown-" + CANARY], None),
            (["--format", CANARY], None),
            ([], None),
            (['--file', str(ROOT / "no-such-next-input")], None),
            (['--file'], None),
            (["--stdin"], '{"private": "' + CANARY),
            (["--stdin"], '["' + CANARY + '"]'),
        ])

    def test_wtp_distribution_bad_input_next(self):
        self.check_cases('scripts/wtp_distribution.py', [
            (["--unknown-" + CANARY], None),
            (["--format", CANARY], None),
            ([], None),
            (['--file', str(ROOT / "no-such-next-input")], None),
            (['--file'], None),
        ])

if __name__ == "__main__":
    unittest.main()
