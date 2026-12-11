#!/usr/bin/env python3
"""clean_names.py: first and company names a person would say aloud.

Native dicts and mocked I/O only. Every name here is fictional.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from native_test_support import module, run_native

ROOT = Path(__file__).resolve().parents[1]
CANARY = "super-secret-token"
names = module("clean_names.py")

OK, HOLD = "ok", "hold"


def first(raw, last=""):
    return names.clean_first_name(raw, last)


def company(raw, first_name="", last_name="", acronym_max=3):
    return names.clean_company(raw, first_name, last_name, acronym_max)


def run(args, stdin=None):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "clean_names.py"), *args],
                          input=stdin, capture_output=True, text=True, timeout=10)


class FirstNameCleaned(unittest.TestCase):
    CASES = [
        # honorifics and post-nominals
        ("DR MATTHEW", "Matthew"),
        ("Dr. Matthew Jones", "Matthew"),
        ("Mr. John Smith Jr.", "John"),
        ("Mrs Jane Doe III", "Jane"),
        ("Ms. Priya", "Priya"),
        ("Prof Ada Quill", "Ada"),
        ("Dr. Ann Smith MBA CPA", "Ann"),
        ("John Smith, PhD", "John"),
        ("Madison MD", "Madison"),
        # a full name: first given name
        ("Mary Ann Smith", "Mary"),
        ("  Anna   Maria ", "Anna"),
        # Last, First
        ("Smith, John", "John"),
        ("Jones, Dr. Matthew", "Matthew"),
        ("Smith, John Q", "John"),
        # case
        ("MATTHEW", "Matthew"),
        ("matthew", "Matthew"),
        ("JOSÉ", "José"),
        ("MCKENZIE", "McKenzie"),
        ("mckinley", "McKinley"),
        ("O'BRIAN", "O'Brian"),
        ("o'neil", "O'Neil"),
        ("D'ANGELO", "D'Angelo"),
        ("JEAN-LUC", "Jean-Luc"),
        ("mary-ann smith", "Mary-Ann"),
        ("MACY", "Macy"),
        ("Jean-luc", "Jean-Luc"),
    ]
    LEFT_ALONE = ["Matthew", "McDonald", "MacKenzie", "DeShawn", "O'Brian", "Jean-Luc",
                  "Anne-Marie", "Zoë", "Van", "Ed", "Al"]

    def test_table(self):
        for raw, want in self.CASES:
            with self.subTest(raw=raw):
                self.assertEqual(first(raw), (want, OK, ""))

    def test_names_that_must_be_left_alone(self):
        for raw in self.LEFT_ALONE:
            with self.subTest(raw=raw):
                self.assertEqual(first(raw), (raw, OK, ""))

    def test_last_name_column_settles_the_order(self):
        self.assertEqual(first("Smith, John", "Smith")[0], "John")
        self.assertEqual(first("John, Smith", "Smith")[0], "John")


class FirstNameHeld(unittest.TestCase):
    CASES = [
        ("", "empty"),
        ("   ", "empty"),
        ("Dr", "only a title"),
        ("Dr.", "only a title"),
        ("J", "initial"),
        ("J.", "initial"),
        ("J. Michael Smith", "initial"),
        ("J.R.", "initial"),
        ("Sales Team", "role or company"),
        ("CEO", "role or company"),
        ("info", "role or company"),
        ("Acme Inc", "role or company"),
        ("N/A", "placeholder"),
        ("unknown", "placeholder"),
        ("John3", "digits or symbols"),
        ("john@acme.example", "digits or symbols"),
        ("J&J", "digits or symbols"),
        ("Jane (Janie)", "digits or symbols"),
        ("AJ", "could be initials"),
        ("MD", "only a title"),
        ("III", "only a title"),
        ("MACKENZIE", "not sure of the casing"),
        ("mATTHEW", "not sure of the casing"),
        ("de la Cruz", "starts with a name particle"),
        ("Smith, John, Jane", "more than one comma"),
    ]

    def test_table(self):
        for raw, why in self.CASES:
            with self.subTest(raw=raw):
                cleaned, status, reason = first(raw)
                self.assertEqual((cleaned, status), ("", HOLD))
                self.assertIn(why, reason)

    def test_first_token_matching_last_name_is_held(self):
        cleaned, status, reason = first("Smith John", "Smith")
        self.assertEqual((cleaned, status), ("", HOLD))
        self.assertIn("last name", reason)


class CompanyCleaned(unittest.TestCase):
    CASES = [
        # legal suffixes and their punctuation
        ("Acme Inc.", "Acme"),
        ("Acme, Inc.", "Acme"),
        ("Acme LLC", "Acme"),
        ("Acme L.L.C.", "Acme"),
        ("Acme Ltd", "Acme"),
        ("Acme Limited", "Acme"),
        ("Acme Corp.", "Acme"),
        ("Acme Corporation", "Acme"),
        ("Acme Co.", "Acme"),
        ("Acme GmbH", "Acme"),
        ("Acme AG", "Acme"),
        ("Acme S.A.", "Acme"),
        ("Acme SAS", "Acme"),
        ("Acme B.V.", "Acme"),
        ("Acme N.V.", "Acme"),
        ("Acme Pty Ltd", "Acme"),
        ("Acme (Pty) Ltd", "Acme"),
        ("Acme PLC", "Acme"),
        ("Acme Corp, Inc.", "Acme"),
        ("Acme Holdings, LLC", "Acme Holdings"),
        # taglines
        ("Acme | The Best Widgets", "Acme"),
        ("Acme - Widgets for everyone", "Acme"),
        ("Acme: widgets, done right", "Acme"),
        ("Acme Widgets Inc. | Since 1990", "Acme Widgets"),
        # all caps
        ("ACME HOLDINGS, LLC", "Acme Holdings"),
        ("ACME", "Acme"),
        ("COCA-COLA", "Coca-Cola"),
        ("THE ACME GROUP", "The Acme Group"),
        ("ACME OF THE NORTH INC", "Acme of the North"),
        # acronyms kept
        ("IBM", "IBM"),
        ("IBM CORP", "IBM"),
        ("ABC TRADING", "ABC Trading"),
        ("HSBC", "HSBC"),
        ("AT&T", "AT&T"),
        ("3M COMPANY", "3M Company"),
    ]
    LEFT_ALONE = ["Acme", "HubSpot", "eBay", "Acme & Co", "Smith and Co", "Zeta-Quill", "lemonade",
                  "Acme Holdings", "O'Neil Foods", "St. Louis Bakery"]

    def test_table(self):
        for raw, want in self.CASES:
            with self.subTest(raw=raw):
                self.assertEqual(company(raw), (want, OK, ""))

    def test_names_that_must_be_left_alone(self):
        for raw in self.LEFT_ALONE:
            with self.subTest(raw=raw):
                self.assertEqual(company(raw), (raw, OK, ""))

    def test_acronym_length_is_settable(self):
        self.assertEqual(company("NASA TRADING", acronym_max=4)[0], "NASA Trading")
        self.assertEqual(company("NASA TRADING", acronym_max=3)[0], "Nasa Trading")
        self.assertEqual(company("ABC TRADING", acronym_max=2)[0], "Abc Trading")


class CompanyHeld(unittest.TestCase):
    CASES = [
        ("", "empty"),
        ("   ", "empty"),
        ("Inc", "empty"),
        ("LLC.", "empty"),
        ("Limited", "empty"),
        ("acme.example", "bare domain"),
        ("www.acme.example", "bare domain"),
        ("https://acme.example/about", "bare domain"),
        ("Acme.example, Inc.", "bare domain"),
        ("N/A", "placeholder"),
        ("self-employed", "placeholder"),
        ("Dr. Jane Quill", "person"),
        ("Jane Quill, PhD", "person"),
    ]

    def test_table(self):
        for raw, why in self.CASES:
            with self.subTest(raw=raw):
                cleaned, status, reason = company(raw)
                self.assertEqual((cleaned, status), ("", HOLD))
                self.assertIn(why, reason)

    def test_company_equal_to_the_contact_is_a_person(self):
        for raw in ("Jane Quill", "QUILL, JANE", "Quill Jane", "Jane Quill Jr."):
            with self.subTest(raw=raw):
                cleaned, status, reason = company(raw, "Jane", "Quill")
                self.assertEqual((cleaned, status), ("", HOLD))
                self.assertIn("person", reason)

    def test_a_business_that_shares_a_surname_is_kept(self):
        self.assertEqual(company("Quill Consulting", "Jane", "Quill"), ("Quill Consulting", OK, ""))


def rows():
    return [
        dict(email="a@acme.example", first_name="DR MATTHEW", last_name="Quill", company="ACME HOLDINGS, LLC"),
        dict(email="B@Beta.Example", first_name="Priya", last_name="Shah", company="Beta Ltd"),
        dict(email="c@gamma.example", first_name="J.", last_name="Doe", company="gamma.example"),
        dict(email="d@delta.example", first_name="", last_name="Lee", company="Delta"),
    ]


class Cli(unittest.TestCase):
    def test_json_original_cleaned_status_and_email_untouched(self):
        result = run_native("clean_names.py", ["--file", "gtm/send-list.csv", "--json"], rows())
        self.assertEqual(result.returncode, 1, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["rows"], 4)
        first_row = data["results"][0]
        self.assertEqual(first_row["email"], "a@acme.example")
        self.assertEqual(first_row["first_name"], dict(original="DR MATTHEW", cleaned="Matthew", status="ok", reason=""))
        self.assertEqual(first_row["company"]["cleaned"], "Acme Holdings")
        self.assertEqual(data["results"][1]["email"], "B@Beta.Example")
        self.assertEqual(data["results"][1]["company"]["cleaned"], "Beta")
        self.assertEqual(data["results"][2]["first_name"]["status"], HOLD)
        self.assertEqual(data["results"][2]["first_name"]["cleaned"], "")
        self.assertEqual(data["results"][2]["company"]["status"], HOLD)
        self.assertEqual(data["ok_rows"], 2)
        self.assertEqual(data["hold_rows"], 2)

    def test_holds_read_what_and_what_to_change_and_next_is_last(self):
        result = run_native("clean_names.py", ["--file", "gtm/send-list.csv"], rows())
        self.assertEqual(result.returncode, 1)
        holds = [l for l in result.stdout.splitlines() if "→ fix by hand" in l]
        self.assertEqual(len(holds), 3)
        self.assertTrue(all(l.endswith("→ fix by hand or drop the merge field") for l in holds), holds)
        self.assertTrue(holds[0].startswith('- row 3 (first_name "J."): '))
        self.assertEqual(result.stdout.strip().splitlines()[-1],
                         "Next: fix the held rows by hand, or drop the merge field for them, then run this again.")

    def test_clean_list_exits_zero_with_next_step(self):
        clean = [dict(email="a@acme.example", first_name="MATTHEW", company="ACME INC")]
        result = run_native("clean_names.py", ["--file", "gtm/send-list.csv"], clean)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(result.stdout.strip().splitlines()[-1].startswith("Next: "))
        self.assertIn('"MATTHEW" → "Matthew"', result.stdout)

    def test_only_columns_present_are_cleaned(self):
        only_first = [dict(email="a@acme.example", first_name="MATTHEW")]
        data = json.loads(run_native("clean_names.py", ["--file", "x.csv", "--json"], only_first).stdout)
        self.assertNotIn("company", data["results"][0])

    def test_acronym_max_flag(self):
        data = [dict(email="a@acme.example", company="NASA TRADING")]
        out = run_native("clean_names.py", ["--file", "x.csv", "--json", "--acronym-max", "4"], data).stdout
        self.assertEqual(json.loads(out)["results"][0]["company"]["cleaned"], "NASA Trading")

    def test_stdin_jsonl(self):
        line = json.dumps(dict(email="a@acme.example", first_name="MATTHEW", company="ACME LLC"))
        result = run(["--stdin", "--json"], stdin=line + "\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        res = json.loads(result.stdout)["results"][0]
        self.assertEqual((res["first_name"]["cleaned"], res["company"]["cleaned"]), ("Matthew", "Acme"))

    def test_write_adds_jsonl_next_to_input_and_keeps_email(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "list.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in rows()) + "\n", encoding="utf-8")
            result = run(["--file", str(path), "--write"])
            self.assertEqual(result.returncode, 1, result.stderr)
            out = Path(tmp) / "list.names.jsonl"
            written = [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([r["email"] for r in written], [r["email"] for r in rows()])
            self.assertEqual(written[0]["first_name_clean"], "Matthew")
            self.assertEqual(written[0]["company_clean"], "Acme Holdings")
            self.assertEqual(written[0]["name_status"], OK)
            self.assertEqual(written[2]["name_status"], HOLD)
            self.assertEqual(written[2]["first_name_clean"], "")
            self.assertTrue(written[2]["name_hold_reason"])
            self.assertEqual(written[0]["first_name"], "DR MATTHEW")  # original kept


class BadInput(unittest.TestCase):
    def assert_refused(self, result):
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn(CANARY, result.stderr + result.stdout)

    def test_bad_json_line_hides_bytes(self):
        self.assert_refused(run(["--stdin"], stdin='{"email": "' + CANARY))

    def test_json_line_must_be_an_object(self):
        self.assert_refused(run(["--stdin"], stdin='{"email": "a@b.example"}\n["' + CANARY + '"]\n'))

    def test_missing_file(self):
        self.assert_refused(run(["--file", str(ROOT / "no-such.jsonl")]))

    def test_no_email_column(self):
        result = run(["--stdin"], stdin=json.dumps(dict(first_name=CANARY)) + "\n")
        self.assert_refused(result)
        self.assertIn("email", result.stderr)

    def test_no_name_column(self):
        result = run(["--stdin"], stdin=json.dumps(dict(email="a@b.example", note=CANARY)) + "\n")
        self.assert_refused(result)
        self.assertIn("first_name", result.stderr)

    def test_no_rows(self):
        self.assert_refused(run(["--stdin"], stdin=""))

    def test_needs_an_input(self):
        self.assert_refused(run([]))

    def test_file_and_stdin_together(self):
        self.assert_refused(run(["--file", "x.jsonl", "--stdin"]))

    def test_write_needs_file(self):
        self.assert_refused(run(["--stdin", "--write"], stdin='{"email": "a@b.example", "first_name": "A"}\n'))

    def test_bad_acronym_max(self):
        for value in ("0", "-1", "x", "50"):
            with self.subTest(value=value):
                self.assert_refused(run(["--stdin", "--acronym-max", value], stdin='{"email": "a@b.example", "first_name": "A"}\n'))

    def test_not_utf8(self):
        result = subprocess.run([sys.executable, str(ROOT / "scripts" / "clean_names.py"), "--stdin"],
                                input=b"\xff\xfe" + CANARY.encode(), capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(CANARY.encode(), result.stderr + result.stdout)


if __name__ == "__main__":
    unittest.main()
