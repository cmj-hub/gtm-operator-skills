#!/usr/bin/env python3
"""Pricing CLIs fail cleanly and do not echo a bad cell or JSON document."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from native_test_support import run_native, waterfall_rows, wtp_rows

ROOT = Path(__file__).resolve().parents[1]
PROBE = "super-secret-token"


def run(script, args, stdin=None):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *args],
        input=stdin,
        capture_output=True,
        text=True,
    )


class PricingBadInput(unittest.TestCase):
    def test_decoy_missing_and_bad_json(self):
        missing = run("decoy_validator.py", ["--tiers", str(ROOT / "no-such.json")])
        self.assertEqual(missing.returncode, 2)
        self.assertIn("file not found", missing.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tiers.json"
            path.write_text('{"tiers": "' + PROBE, encoding="utf-8")
            bad = run("decoy_validator.py", ["--tiers", str(path)])
        self.assertEqual(bad.returncode, 2)
        self.assertNotIn(PROBE, bad.stderr + bad.stdout)
        array = run("decoy_validator.py", ["--tiers", "-"], stdin="[]")
        self.assertEqual(array.returncode, 2)
        self.assertIn("JSON must be an object", array.stderr)

    def test_decoy_bad_tier_shape(self):
        result = run(
            "decoy_validator.py",
            ["--tiers", "-"],
            stdin='{"tiers":[{"name":"only"}]}',
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("each tier needs", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_wtp_hides_bad_cell(self):
        rows = wtp_rows(1)
        rows[0]["too_cheap"] = PROBE
        result = run_native("wtp_distribution.py", ["--input", "private-input"], rows)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn(PROBE, result.stderr + result.stdout)
        self.assertIn("bad number or missing column", result.stderr)

    def test_wtp_skips_a_cell_that_is_not_a_finite_number(self):
        clean = run_native("wtp_distribution.py", ["--input", "private-input"], wtp_rows())
        for value in ("nan", "inf", "-inf", "1e999", "1e308"):
            for column in ("too_cheap", "bargain", "expensive", "too_expensive"):
                rows = wtp_rows(7)
                rows[6][column] = value
                with self.subTest(value=value, column=column):
                    result = run_native("wtp_distribution.py", ["--input", "private-input"], rows)
                    self.assertEqual(result.returncode, 0)
                    self.assertEqual(result.stderr, "Skipping row 8: bad number or missing column\n")
                    self.assertEqual(result.stdout, clean.stdout)

    def test_wtp_refuses_when_too_few_finite_rows_are_left(self):
        rows = wtp_rows(5)
        rows[0]["bargain"] = "nan"
        result = run_native("wtp_distribution.py", ["--input", "private-input"], rows)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Only 4 responses", result.stdout)

    def test_waterfall_text_prints_a_broken_unicode_escape(self):
        rows = waterfall_rows()
        rows[1]["discount_steps_json"] = '[{"name": "x\\ud800", "pct": 0.1, "reason": "r"}]'
        printed = run_native("pocket_price_waterfall.py", ["--input", "private-input", "--text"], rows)
        self.assertEqual(printed.returncode, 0, printed.stderr)
        self.assertIn("x?", printed.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "waterfall.txt"
            result = run_native("pocket_price_waterfall.py", ["--input", "private-input", "--text", "--output", str(out)], rows)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("x?", out.read_text(encoding="utf-8"))

    def test_wtp_missing_file(self):
        result = run("wtp_distribution.py", ["--input", str(ROOT / "no-such.csv")])
        self.assertEqual(result.returncode, 2)
        self.assertIn("file not found", result.stderr)

    def test_pocket_hides_bad_cell(self):
        rows = waterfall_rows()
        rows[0]["list_price"] = PROBE
        result = run_native("pocket_price_waterfall.py", ["--input", "private-input"], rows)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn(PROBE, result.stderr + result.stdout)
        self.assertIn("bad number or missing column", result.stderr)

    def test_waterfall_skips_a_cell_the_parser_cannot_handle(self):
        cells = {"deep": "[" * 20000 + "]" * 20000, "huge": '[{"name": "x", "pct": ' + "1" * 4000 + "}]",
                 "digits": "[" + "1" * 5000 + "]"}
        for name, cell in cells.items():
            rows = waterfall_rows()
            rows[1]["discount_steps_json"] = cell
            with self.subTest(cell=name, usable_rows=1):
                result = run_native("pocket_price_waterfall.py", ["--input", "private-input"], rows)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("synthetic-one", result.stdout)
                self.assertIn("Skipping row 3", result.stderr)
                self.assertEqual(result.stderr.splitlines()[-1], "Next: fix the 1 skipped row(s) and run this again.")
            with self.subTest(cell=name, usable_rows=0):
                result = run_native("pocket_price_waterfall.py", ["--input", "private-input"], rows[1:])
                self.assertEqual(result.returncode, 1, result.stderr)  # documented: no usable customer row
                self.assertEqual(result.stderr.splitlines()[-1], "Next: fix the 1 skipped row(s) and run this again.")

    def test_waterfall_skips_a_step_that_parses_but_breaks_later(self):
        def step(name='"x"', reason='"r"'):
            return '[{"name": ' + name + ', "pct": 0.1, "reason": ' + reason + "}]"

        cells = {"list name": step(name="[1]"), "object name": step(name='{"a": 1}')}
        # Which of these depths parse and then break on printing differs by Python.
        cells.update({f"reason {n}": step(reason="[" * n + "0" + "]" * n) for n in range(985, 1000)})
        for name, cell in cells.items():
            rows = waterfall_rows()
            rows[1]["discount_steps_json"] = cell
            with self.subTest(cell=name):
                result = run_native("pocket_price_waterfall.py", ["--input", "private-input"], rows)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("synthetic-one", result.stdout)
                if "synthetic-two" not in result.stdout:
                    self.assertEqual(result.stderr.splitlines()[-1], "Next: fix the 1 skipped row(s) and run this again.")

    def test_waterfall_skips_a_row_it_cannot_print(self):
        # Force the failure: the depth that parses but will not print differs by Python.
        real_dumps = json.dumps

        def dumps(value, **options):
            if "unprintable" in str(value):
                raise RecursionError
            return real_dumps(value, **options)

        rows = waterfall_rows()
        rows[1]["discount_steps_json"] = '[{"name": "x", "pct": 0.1, "reason": "unprintable"}]'
        with patch.object(json, "dumps", dumps):
            result = run_native("pocket_price_waterfall.py", ["--input", "private-input"], rows)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("synthetic-one", result.stdout)
        self.assertNotIn("synthetic-two", result.stdout)
        self.assertEqual(result.stderr.splitlines()[-1], "Next: fix the 1 skipped row(s) and run this again.")

    def test_waterfall_keeps_a_short_list_of_reasons(self):
        rows = waterfall_rows()
        rows[1]["discount_steps_json"] = '[{"name": "x", "pct": 0.1, "reason": ["volume", "term"]}]'
        result = run_native("pocket_price_waterfall.py", ["--input", "private-input"], rows)
        self.assertIn("synthetic-two", result.stdout)
        self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
