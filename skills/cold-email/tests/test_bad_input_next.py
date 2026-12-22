"""Real CLI bad-input errors end with a safe next step."""

import os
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

    def test_check_deliverability_bad_input_next(self):
        self.check_cases('scripts/check_deliverability.py', [
            (["--unknown-" + CANARY], None),
            (["--format", CANARY], None),
            ([], None),
            (['--file', str(ROOT / "no-such-next-input")], None),
            (['--file'], None),
            (["--stdin"], '{"private": "' + CANARY),
            (["--stdin"], '["' + CANARY + '"]'),
        ])

    def test_score_letter_bad_input_next(self):
        self.check_cases('scripts/score_letter.py', [
            (["--unknown-" + CANARY], None),
            (["--format", CANARY], None),
            ([], None),
            (['--file', str(ROOT / "no-such-next-input")], None),
            (['--file'], None),
            (["--stdin"], '{"private": "' + CANARY),
            (["--stdin"], '["' + CANARY + '"]'),
        ])

    def test_score_list_bad_input_next(self):
        self.check_cases('scripts/score_list.py', [
            (["--unknown-" + CANARY], None),
            (["--format", CANARY], None),
            ([], None),
            (['--file', str(ROOT / "no-such-next-input")], None),
            (['--file'], None),
            (["--stdin"], '{"private": "' + CANARY),
            (["--stdin"], '["' + CANARY + '"]'),
        ])

    def test_score_reply_bad_input_next(self):
        self.check_cases('scripts/score_reply.py', [
            (["--unknown-" + CANARY], None),
            (["--format", CANARY], None),
            ([], None),
            (['--file', str(ROOT / "no-such-next-input")], None),
            (['--file'], None),
            (["--stdin"], '{"private": "' + CANARY),
            (["--stdin"], '["' + CANARY + '"]'),
            (["--file", CANARY, "--stdin"], "{}"),
        ])

    def test_score_subject_line_bad_input_next(self):
        self.check_cases('scripts/score_subject_line.py', [
            (["--unknown-" + CANARY], None),
            (["--format", CANARY], None),
            ([], None),
            (['--file', str(ROOT / "no-such-next-input")], None),
            (['--file'], None),
            (["--stdin"], '{"private": "' + CANARY),
            (["--stdin"], '["' + CANARY + '"]'),
        ])

    def test_spam_word_lint_bad_input_next(self):
        self.check_cases('scripts/spam_word_lint.py', [
            (["--unknown-" + CANARY], None),
            (["--format", CANARY], None),
            ([], None),
            (['--file', str(ROOT / "no-such-next-input")], None),
            (['--file'], None),
            (["--stdin"], '{"private": "' + CANARY),
            (["--stdin"], '["' + CANARY + '"]'),
        ])

    def test_dig_dns_bad_input_next(self):
        cases = [(["", CANARY], None), ([CANARY], {**os.environ, "PATH": "/nonexistent"})]
        for args, env in cases:
            with self.subTest(args=args):
                result = subprocess.run(
                    ["/bin/bash", str(ROOT / "scripts/dig_dns.sh"), *args],
                    env=env, capture_output=True, text=True, timeout=5,
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("Traceback", result.stderr)
                self.assertNotIn(CANARY, result.stderr + result.stdout)
                self.assertTrue(result.stderr.splitlines()[-1].startswith("Next:"), result.stderr)

if __name__ == "__main__":
    unittest.main()
