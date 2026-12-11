#!/usr/bin/env python3
"""clean_names.py: first and company names a person would say aloud.

Native dicts and mocked I/O only. Every name here is fictional.
"""

import contextlib
import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
        ("Ms. Priya", "Priya"),
        ("Madison MD", "Madison"),
        # Last, First
        ("Smith, John", "John"),
        ("Jones, Dr. Matthew", "Matthew"),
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
        ("Dr. Matthew Jones", "unaccounted words"),
        ("Mr. John Smith Jr.", "unaccounted words"),
        ("Mrs Jane Doe III", "unaccounted words"),
        ("Prof Ada Quill", "unaccounted words"),
        ("Dr. Ann Smith MBA CPA", "unaccounted words"),
        ("John Smith, PhD", "unaccounted words"),
        ("Mary Ann Smith", "unaccounted words"),
        ("  Anna   Maria ", "unaccounted words"),
        ("Smith, John Q", "unaccounted words"),
        ("mary-ann smith", "unaccounted words"),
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
        self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next: "), result.stderr)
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
        self.assertTrue(result.stderr.strip().splitlines()[-1].startswith(b"Next: "), result.stderr)
        self.assertNotIn(CANARY.encode(), result.stderr + result.stdout)


class ReviewRegressions(unittest.TestCase):
    def test_company_prefix_casing(self):
        for raw, want in (("O'NEIL FOODS LLC", "O'Neil Foods"),
                          ("O’NEIL FOODS LLC", "O’Neil Foods"),
                          ("D'ANGELO FOODS", "D'Angelo Foods"),
                          ("MCDONALD SERVICES", "McDonald Services"),
                          ("O'NEIL'S FOODS", "O'Neil's Foods"),
                          ("MCKINLEY-QUILL FOODS", "McKinley-Quill Foods")):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw), (want, OK, ""))
        self.assertEqual(company("MACKENZIE FOODS")[1], HOLD)
        self.assertEqual(company("MacKenzie Foods"), ("MacKenzie Foods", OK, ""))

    def test_contact_formats_cannot_bypass_company_hold(self):
        for given, surname in (("Dr. Jane", "Quill"), ("Jane", "Quill, PhD"),
                               ("Quill, Jane", "Quill"), ("Jane Quill", "Quill"),
                               ("Dr. Jane Quill, Ph.D.", "Quill"),
                               ("Quill, Dr. Jane, PhD", "Quill, CPA"),
                               ("Jane Ann Quill", "Quill")):
            business = "Jane Ann Quill" if "Ann" in given else "Jane Quill"
            row = dict(email=" Jane@sample.example ", first_name=given,
                       last_name=surname, company=business)
            with self.subTest(given=given, surname=surname):
                result = run(["--stdin", "--json"], stdin=json.dumps(row))
                self.assertEqual(result.returncode, 1, result.stderr)
                item = json.loads(result.stdout)["results"][0]
                self.assertEqual(item["company"]["status"], HOLD)
                self.assertEqual(item["company"]["cleaned"], "")
                self.assertIn("contact's own", item["company"]["reason"])
                self.assertEqual(item["email"], row["email"])
                self.assertEqual(company("Jane Quill Foods", given, surname),
                                 ("Jane Quill Foods", OK, ""))

    def test_interior_credentials_do_not_settle_comma_order(self):
        for raw in ("John, Jr., Smith", "John, PhD, Smith", "John, MBA CPA, Smith"):
            with self.subTest(raw=raw):
                self.assertEqual(first(raw)[1], HOLD)
        for raw in ("Smith, John, PhD", "Smith, John, MBA, CPA"):
            with self.subTest(raw=raw):
                self.assertEqual(first(raw), ("John", OK, ""))

        self.assertEqual(first("John Smith, PhD")[1], HOLD)
        self.assertEqual(first("John Smith, PhD", "Smith"), ("John", OK, ""))

    def test_suffix_removal_cannot_leave_only_function_words(self):
        for raw in ("The Limited", "THE LIMITED", "The LLC", "The and Limited LLC",
                    "The Limited | tagline"):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw)[1], HOLD)
        self.assertEqual(company("The Quill Limited"), ("The Quill", OK, ""))

    def test_comma_order_clues_and_full_field_roles(self):
        for raw in ("Dr. John, Smith", "Sales Team, John", "JOHN LLC, Jane"):
            with self.subTest(raw=raw):
                self.assertEqual(first(raw)[1], HOLD)
        self.assertEqual(first("Dr. John, Smith", "Smith"), ("John", OK, ""))
        self.assertEqual(first("Dr. John, Smith", "John")[1], HOLD)

    def test_uncased_given_names_are_not_initials(self):
        for raw in ("민수", "طه", "李"):
            with self.subTest(raw=raw):
                self.assertEqual(first(raw), (raw, OK, ""))

    def test_explicit_surname_settles_particle_ambiguity(self):
        self.assertEqual(first("Al Smith", "Smith"), ("Al", OK, ""))
        self.assertEqual(first("al Smith")[1], HOLD)

    def test_empty_company_head_and_normalized_placeholders_hold(self):
        for raw in (" | Widgets for everyone", "- | tagline", "N/A | tagline", "unknown LLC"):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw)[1], HOLD)

    def test_json_and_native_reader_preserve_original_whitespace(self):
        row = dict(email=" A@B.Example ", first_name=" Jane ", company=" Acme LLC ")
        loaded, header = names.load_rows(None, json.dumps(row))
        self.assertEqual(loaded, [row])
        result = run_native("clean_names.py", ["--file", "private.csv", "--json"], [row])
        item = json.loads(result.stdout)["results"][0]
        self.assertEqual(item["email"], row["email"])
        self.assertEqual(item["first_name"]["original"], row["first_name"])
        self.assertEqual(names.clean_rows(loaded, header, 3)[0]["email"], row["email"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "list.jsonl"
            path.write_text(json.dumps(row), encoding="utf-8")
            result = run(["--file", str(path), "--write"])
            self.assertEqual(result.returncode, 0, result.stderr)
            written = json.loads(path.with_name("list.names.jsonl").read_text())
            self.assertEqual(written["email"], row["email"])
            self.assertEqual(written["first_name"], row["first_name"])

    def assert_bad(self, result):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next: "), result.stderr)
        self.assertNotIn(CANARY, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")

    def test_parser_and_unicode_errors_are_sanitized(self):
        for args in (["--format", CANARY], ["--" + CANARY], ["--acronym-max", CANARY],
                     ["--file", CANARY + ".jsonl"]):
            with self.subTest(args=args):
                self.assert_bad(run(args))
        for payload in ('{"email":"a@b.example","company":' + '9' * 5000 + '}',
                        json.dumps(dict(email="a@b.example", company="\ud800", note=CANARY))):
            with self.subTest(payload_kind="bad JSON value"):
                self.assert_bad(run(["--stdin"], stdin=payload))

    def test_wrong_field_types_are_bad_input(self):
        for field in ("email", "first_name", "last_name", "company"):
            for value in (True, 42, [CANARY], {"note": CANARY}):
                row = dict(email="a@b.example", first_name="Jane", company="Acme", note=CANARY)
                row[field] = value
                with self.subTest(field=field, value_type=type(value).__name__):
                    self.assert_bad(run(["--stdin"], stdin=json.dumps(row)))
        result = run(["--stdin", "--json"], stdin=json.dumps(dict(email="a@b.example", first_name=None)))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["results"][0]["first_name"]["original"], "")

    def test_csv_parser_failure_is_sanitized(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(names.csv, "DictReader", side_effect=csv.Error(CANARY)), \
             patch.object(names, "read_text", return_value="opaque private input"), \
             patch.object(sys, "argv", ["clean_names.py", "--file", "private.csv"]), \
             contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as error:
                names.main()
        self.assert_bad(subprocess.CompletedProcess([], error.exception.code, stdout.getvalue(), stderr.getvalue()))

    def test_existing_output_directory_and_symlinks_are_untouched(self):
        for kind in ("file", "directory", "symlink", "dangling"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "list.jsonl"
                original = json.dumps(dict(email="a@b.example", first_name="Jane"))
                path.write_text(original, encoding="utf-8")
                out = path.with_name("list.names.jsonl")
                if kind == "file":
                    out.write_text(CANARY)
                elif kind == "directory":
                    out.mkdir()
                else:
                    out.symlink_to(path if kind == "symlink" else path.with_name("absent"))
                self.assert_bad(run(["--file", str(path), "--write"]))
                self.assertEqual(path.read_text(), original)
                if kind == "file":
                    self.assertEqual(out.read_text(), CANARY)
                elif kind in ("symlink", "dangling"):
                    self.assertTrue(out.is_symlink())
                self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()),
                                 ["list.jsonl", "list.names.jsonl"])

    def test_failed_write_leaves_no_partial_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "list.jsonl"
            path.write_text(json.dumps(dict(email="a@b.example", first_name="Jane")))
            actual_dumps = names.json.dumps
            calls = []

            def fail_during_write(*args, **kwargs):
                calls.append(None)
                # Fail after the formatted report and one successfully written row.
                if len(calls) == 3:
                    raise OSError(CANARY)
                return actual_dumps(*args, **kwargs)

            with patch.object(names.json, "dumps", side_effect=fail_during_write):
                result = run_native("clean_names.py", ["--file", str(path), "--write", "--json"], rows())
            self.assert_bad(result)
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["list.jsonl"])



class ThirdReviewRegressions(unittest.TestCase):
    def test_hyphenated_roles_hold_but_given_names_survive(self):
        for raw in ("Co-Founder", "CO-FOUNDER", "co-founder", "Sales-Team", "Vice-President"):
            with self.subTest(raw=raw):
                self.assertEqual(first(raw)[1], HOLD)
                result = run(["--stdin", "--json"], stdin=json.dumps(
                    dict(email="a@b.example", first_name=raw)))
                self.assertEqual(result.returncode, 1, result.stderr)
        for raw in ("Jean-Luc", "JEAN-LUC", "jean-luc"):
            self.assertEqual(first(raw), ("Jean-Luc", OK, ""))

    def test_combining_marks_in_letter_sequences(self):
        self.assertEqual(first("JOSE\u0301"), ("José", OK, ""))
        self.assertEqual(first("JOSE\u0301"), first("JOSÉ"))
        self.assertEqual(first("दीपक"), ("दीपक", OK, ""))
        self.assertEqual(first("Jose\u0301-Luc"), ("José-Luc", OK, ""))
        for raw in ("\u0301Jose", "Jean-\u0301Luc", "Jane \u0301Quill", "J.", "Jane★", "Jane2", "Jean--Luc", "O''Neil"):
            with self.subTest(raw=raw):
                self.assertEqual(first(raw)[1], HOLD)

    def test_suffixes_across_punctuation_boundaries(self):
        for raw in ("Acme,Inc.", "Acme,Ltd.", "Acme S. A.", "Acme S.A.",
                    "Acme,L.L.C.", "Acme,Inc.,Ltd.", "Acme B. V."):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw), ("Acme", OK, ""))
        for raw in ("AcmeInc", "AcmeLtd", "Rosa", "Smith & Co", "Smith and Co", "Acme,Widgets"):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw), (raw, OK, ""))

        self.assertEqual(company("The,Limited")[1], HOLD)

    def test_colliding_json_keys_are_sanitized_before_writing(self):
        for other in (" EMAIL ", "email"):
            # Hand-built JSON object keeps an exact duplicate key for decoder coverage.
            payload = ('{"email":"' + CANARY + '","' + other +
                       '":"replacement@b.example","first_name":"Jane"}')
            with self.subTest(other=other), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "list.jsonl"
                path.write_text(payload, encoding="utf-8")
                self.assert_bad(run(["--file", str(path), "--write"]))
                self.assertFalse(path.with_name("list.names.jsonl").exists())
                self.assert_bad(run(["--stdin"], stdin=payload))

    def test_colliding_native_headers_are_sanitized_before_rows(self):
        row = {"email": CANARY, " EMAIL ": "replacement@b.example", "first_name": "Jane"}
        for header in (list(row), ["email", "email", "first_name"]):
            with self.subTest(header=header):
                self.assert_bad(run_native("clean_names.py", ["--file", "private.csv"], [row], header))
        # All columns must be checked, even ones the cleaner does not use.
        row = dict(email="a@b.example", first_name="Jane", note=CANARY, **{" NOTE ": CANARY})
        self.assert_bad(run_native("clean_names.py", ["--file", "private.csv"], [row]))
        self.assert_bad(run(["--stdin"], stdin=json.dumps(row)))

    def test_person_markers_after_suffix_removal(self):
        for raw in ("Dr. Jane Quill, Inc.", "Jane Quill PhD LLC", "Dr. Jane Quill,Inc.",
                    "Jane Quill PhD,Ltd."):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw)[1], HOLD)
        self.assertEqual(company("Jane Quill Foods LLC"), ("Jane Quill Foods", OK, ""))

    def test_each_apostrophe_component_gets_casing_and_uncertainty(self):
        for raw in ("D'MACDONALD", "D’MACDONALD", "O’D'MACKENZIE"):
            with self.subTest(raw=raw):
                self.assertEqual(first(raw)[1], HOLD)
                self.assertEqual(company(raw + " FOODS")[1], HOLD)
        self.assertEqual(company("O’NEIL'S FOODS"), ("O’Neil's Foods", OK, ""))
        self.assertEqual(company("O'NEIL’S FOODS"), ("O'Neil’s Foods", OK, ""))
        self.assertEqual(first("O’D'ANGELO"), ("O’D'Angelo", OK, ""))
        self.assertEqual(first("D'MacDonald"), ("D'MacDonald", OK, ""))

    def assert_bad(self, result):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next: "), result.stderr)
        self.assertNotIn(CANARY, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")


class FourthReviewRegressions(unittest.TestCase):
    def test_spaced_dotted_acronyms_are_preserved(self):
        for raw in ("Acme R. O. S. A.", "Acme A. B. C. O."):
            with self.subTest(raw=raw):
                self.assertEqual(names.strip_legal_suffixes(raw.split()), raw.split())
                self.assertEqual(company(raw)[0:2], ("", HOLD))
        self.assertEqual(company("Acme S. A."), ("Acme", OK, ""))

    def test_all_supported_company_suffixes_hold_in_given_field(self):
        for suffix in sorted(names.LEGAL_SUFFIXES):
            for spelling in (suffix.upper(), ". ".join(suffix.upper()) + "."):
                with self.subTest(spelling=spelling):
                    self.assertEqual(first("Acme " + spelling)[1], HOLD)
        for raw in ("Acme,Incorporated", "Acme LLP, Jane", "Acme L. L. P., Jane"):
            with self.subTest(raw=raw):
                self.assertEqual(first(raw)[1], HOLD)

    def test_reserved_output_columns_refuse_before_any_write_or_report(self):
        for column in ("first_name_clean", "company_clean", "name_status", "name_hold_reason", " NAME_STATUS "):
            with self.subTest(column=column), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "list.jsonl"
                rows = [dict(email="a@b.example", first_name="Jane"),
                        dict(email="b@b.example", first_name="Mary Ann Smith", **{column: CANARY})]
                original = "\n".join(json.dumps(row) for row in rows)
                path.write_text(original, encoding="utf-8")
                result = run(["--file", str(path), "--write"])
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next: "), result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertNotIn(CANARY, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(path.read_text(), original)
                self.assertEqual([p.name for p in Path(tmp).iterdir()], ["list.jsonl"])
                self.assertEqual(run(["--file", str(path), "--json"]).returncode, 1)

    def test_unicode_company_words_use_letter_counts_and_normal_case(self):
        for raw, want in (("МОСКВА", "Москва"), ("ΑΘΗΝΑ", "Αθηνα"),
                          ("ÉLAN FOODS", "Élan Foods"), ("БЕРЕГ ГРУПП", "Берег Групп")):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw), (want, OK, ""))
        self.assertEqual(company("ÉLAN FOODS", acronym_max=4), ("ÉLAN Foods", OK, ""))
        self.assertTrue(names.is_acronym("BCDF", 3))
        self.assertFalse(names.is_acronym("BCDF", 1))

    def test_separated_initials_hold_and_real_names_survive(self):
        for raw in ("J-P", "A-J", "Dr. J-P Smith", "J'P", "J’P", "J-P-Q"):
            with self.subTest(raw=raw):
                self.assertEqual(first(raw)[1], HOLD)
        for raw in ("Jean-Luc", "O'Neil", "O’Neil"):
            self.assertEqual(first(raw), (raw, OK, ""))

    def test_titled_people_with_middle_names_hold_as_companies(self):
        for raw in ("Dr. Jane Ann Quill", "Dr. Jane Ann Quill LLC",
                    "Dr. Jane Ann Marie Quill LLC"):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw)[1], HOLD)
        self.assertEqual(company("Jane Ann Quill Foods LLC"), ("Jane Ann Quill Foods", OK, ""))

    def test_punctuation_wrapped_words_keep_casing_and_uncertainty(self):
        for raw, want in (("ACME (EUROPE) FOODS LLC", "Acme (Europe) Foods"),
                          ("ACME [EUROPE] FOODS LLC", "Acme [Europe] Foods"),
                          ("ACME (MCDONALD) FOODS LLC", "Acme (McDonald) Foods")):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw), (want, OK, ""))
        self.assertEqual(company("ACME (MACDONALD) LLC")[1], HOLD)


class FifthReviewRegressions(unittest.TestCase):
    def test_confirmed_surnames_are_not_roles(self):
        for given, surname in (("John", "Sales"), ("James", "Head"), ("Steve", "Jobs")):
            for raw in (given + " " + surname, surname + ", " + given,
                        given + ", " + surname, "Dr. " + given + " " + surname + ", PhD"):
                with self.subTest(raw=raw):
                    self.assertEqual(first(raw, surname), (given, OK, ""))
                    result = run(["--stdin", "--json"], stdin=json.dumps(
                        dict(email="a@b.example", first_name=raw, last_name=surname)))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout)["results"][0]["first_name"]["cleaned"], given)
            self.assertEqual(first(given + " " + surname)[1], HOLD)
        for raw, surname in (("Sales", "Sales"), ("Sales John", "Sales"),
                             ("John Sales Team", "Sales"), ("Sales Team, John", "Team"),
                             ("John Sales CEO", "Sales"), ("John LLC", "LLC"),
                             ("Co-Founder", "Founder"), ("Sales, John Head", "Head")):
            with self.subTest(raw=raw, surname=surname):
                self.assertEqual(first(raw, surname)[1], HOLD)

    def test_suffix_removal_holds_unbalanced_parentheses(self):
        for raw in ("Acme (India Pvt. Ltd.)", "ACME (INDIA PVT. LTD.)",
                    "Acme (Europe Ltd.)", "Acme ((India Pvt. Ltd.))"):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw)[1], HOLD)
                self.assertEqual(company(raw)[0], "")
                result = run(["--stdin", "--json"], stdin=json.dumps(
                    dict(email="a@b.example", company=raw)))
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(json.loads(result.stdout)["results"][0]["company"]["status"], HOLD)
        for raw, want in (("Acme (LLC)", "Acme"), ("Acme (Pvt. Ltd.)", "Acme")):
            self.assertEqual(company(raw), (want, OK, ""))


class SixthReviewRegressions(unittest.TestCase):
    def test_dotted_supported_credentials_match_undotted_forms(self):
        credentials = ("Ph.D.", "M.D.", "M.B.A.", "C.P.A.", "E.S.Q.", "D.D.S.",
                       "D.V.M.", "R.N.", "P.M.P.", "C.F.A.", "P.E.", "M.Sc.",
                       "B.Sc.", "M.P.H.", "P.H.D.", "M.S.C.", "B.S.C.")
        for credential in credentials:
            raw = "Jane Quill, " + credential
            with self.subTest(credential=credential):
                self.assertEqual(first(raw, "Quill"), ("Jane", OK, ""))
                self.assertEqual(company(raw, "Alex", "Lane")[1], HOLD)
                self.assertEqual(company(raw + " LLC", "Alex", "Lane")[1], HOLD)
                for field, want_status, want_cleaned, exit_code in (
                        ("first_name", OK, "Jane", 0), ("company", HOLD, "", 1)):
                    row = dict(email="a@b.example", **{field: raw})
                    if field == "first_name":
                        row["last_name"] = "Quill"
                    if field == "company":
                        row.update(first_name="Alex", last_name="Lane")
                    result = run(["--stdin", "--json"], stdin=json.dumps(row))
                    self.assertEqual(result.returncode, exit_code, result.stderr)
                    cleaned = json.loads(result.stdout)["results"][0][field]
                    self.assertEqual(cleaned["status"], want_status)
                    self.assertEqual(cleaned["cleaned"], want_cleaned)
        self.assertEqual(first("Jane Quill, Jr.", "Quill"), ("Jane", OK, ""))
        for raw in ("J.R.", "Jane Quill, J.R.", "Jane Quill, S.R."):
            with self.subTest(raw=raw):
                self.assertEqual(first(raw)[1], HOLD)

    def test_company_ordinals_with_business_evidence(self):
        for ordinal in ("II", "III", "IV"):
            for raw, want in (("Acme Capital " + ordinal, "Acme Capital " + ordinal),
                              ("Acme Capital " + ordinal + " LLC", "Acme Capital " + ordinal),
                              ("Acme " + ordinal + " LLC", "Acme " + ordinal),
                              ("Acme " + ordinal + ",L.L.C.", "Acme " + ordinal),
                              ("ACME CAPITAL " + ordinal, "Acme Capital " + ordinal)):
                with self.subTest(raw=raw):
                    self.assertEqual(company(raw, "Alex", "Lane"), (want, OK, ""))
        for raw in ("Jane Quill II", "Jane Quill III", "Jane Quill II,", "Jane Quill II;",
                    "Jane Quill PhD LLC",
                    "Jane Quill M.Sc. LLC", "Acme Capital M.Sc."):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw, "Alex", "Lane")[1], HOLD)
        self.assertEqual(company("Jane Quill II LLC", "Jane", "Quill")[1], HOLD)

    def test_leading_honorific_companies_stay_on_hold(self):
        for raw in ("Dr Pepper", "Dr. Martens"):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw)[1], HOLD)


class SeventhReviewRegressions(unittest.TestCase):
    def test_department_phrases_hold_before_given_name_selection(self):
        for phrase in ("Customer Success", "Human Resources", "Business Development"):
            for raw in (phrase, phrase.upper(), phrase.lower(), "Dr. " + phrase,
                        "Quill, " + phrase, phrase.replace(" ", "-")):
                with self.subTest(raw=raw):
                    self.assertEqual(first(raw)[1], HOLD)
                    result = run(["--stdin", "--json"], stdin=json.dumps(
                        dict(email="person@organization.example", first_name=raw)))
                    self.assertEqual(result.returncode, 1, result.stderr)
                    value = json.loads(result.stdout)["results"][0]["first_name"]
                    self.assertEqual((value["cleaned"], value["status"]), ("", HOLD))
        for raw in ("Human Quill", "Customer Quill", "Business Quill"):
            self.assertEqual(first(raw)[1], HOLD)
            if raw == "Customer Quill":
                self.assertEqual(first(raw, "Quill")[1], HOLD)
            else:
                self.assertEqual(first(raw, "Quill"), (raw.split()[0], OK, ""))

    def test_company_hyphen_components_keep_acronyms(self):
        for raw, want in (("ABC-TECH LLC", "ABC-Tech"),
                          ("ACME-USA LLC", "Acme-USA"),
                          ("XYZ-CONSULTING LLC", "XYZ-Consulting"),
                          ("ACME (ABC-TECH) FOODS LLC", "Acme (ABC-Tech) Foods"),
                          ("ACME-AND-FOODS LLC", "Acme-and-Foods")):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw), (want, OK, ""))
                result = run(["--stdin", "--json"], stdin=json.dumps(
                    dict(email="person@organization.example", company=raw)))
                self.assertEqual(result.returncode, 0, result.stderr)
                value = json.loads(result.stdout)["results"][0]["company"]
                self.assertEqual((value["cleaned"], value["status"]), (want, OK))
        self.assertEqual(company("ACME-USA LLC", acronym_max=4), ("ACME-USA", OK, ""))
        self.assertEqual(company("ABC-MACDONALD LLC")[1], HOLD)

    def test_own_name_companies_hold_with_middle_names_in_either_field(self):
        for given, surname, raw in (
                ("Jane", "Quill", "Jane A. Quill"),
                ("Jane Ann Quill", "Quill", "Jane Quill"),
                ("Jane A.", "Quill", "Jane Quill LLC"),
                ("Quill, Jane Ann", "Quill", "Jane A. Quill LLC"),
                ("Jane", "de Quill", "Jane Ann de Quill LLC"),
                ("Jane Ann", "Quill", "Jane Marie Quill")):
            with self.subTest(given=given, raw=raw):
                self.assertEqual(company(raw, given, surname)[1], HOLD)
                result = run(["--stdin", "--json"], stdin=json.dumps(dict(
                    email="person@organization.example", first_name=given,
                    last_name=surname, company=raw)))
                self.assertEqual(result.returncode, 1, result.stderr)
                value = json.loads(result.stdout)["results"][0]["company"]
                self.assertEqual((value["cleaned"], value["status"]), ("", HOLD))
        for raw in ("Jane Quill Foods", "Jane Ann Quill Foods LLC", "Jane Other Foods"):
            self.assertEqual(company(raw, "Jane Ann", "Quill")[1], OK)


class EighthReviewRegressions(unittest.TestCase):
    def test_unaccounted_first_name_words_hold_structurally(self):
        for phrase in ("Executive Assistant", "Customer Service", "Talent Acquisition",
                       "Community Relations", "Jane Unknown"):
            for raw in (phrase, phrase.upper(), phrase.lower(), "Dr. " + phrase,
                        "Quill, " + phrase, phrase + " PhD"):
                with self.subTest(raw=raw):
                    self.assertEqual(first(raw)[0:2], ("", HOLD))
                    result = run(["--stdin", "--json"], stdin=json.dumps(dict(
                        email="person@organization.example", first_name=raw)))
                    self.assertEqual(result.returncode, 1, result.stderr)
                    value = json.loads(result.stdout)["results"][0]["first_name"]
                    self.assertEqual((value["cleaned"], value["status"]), ("", HOLD))
        for raw, last in (("Executive", ""), ("Customer Quill", "Quill"), ("Talent", "")):
            self.assertEqual(first(raw, last)[1], HOLD)
        for raw, last, want in (("Dr. Jane de Quill PhD III", "de Quill", "Jane"),
                                ("Quill, Jane PhD", "", "Jane"),
                                ("Jane, Quill", "Quill", "Jane")):
            with self.subTest(raw=raw, last=last):
                self.assertEqual(first(raw, last), (want, OK, ""))
        self.assertEqual(first("Jane Ann Quill", "Quill"), ("Jane Ann", OK, ""))
        self.assertEqual(first("Jane Other", "Quill"), ("Jane Other", OK, ""))
        self.assertEqual(first("Executive Assistant Quill", "Quill")[1], HOLD)
        for raw, surname, want in (("Dr. Matthew Jones", "Jones", "Matthew"),
                                   ("Mr. John Smith Jr.", "Smith", "John"),
                                   ("mary-ann smith", "Smith", "Mary-Ann")):
            self.assertEqual(first(raw, surname), (want, OK, ""))

    def test_long_company_credentials_hold_before_and_after_suffixes(self):
        for person in ("Maria del Carmen Quill", "Jane Ann Marie Quill",
                       "Jane Ann Marie de la Quill"):
            for credential in ("PhD", "M.Sc.", "MBA", "Jr."):
                for suffix in ("", " LLC", ",L.L.C."):
                    raw = person + ", " + credential + suffix
                    with self.subTest(raw=raw):
                        self.assertEqual(company(raw)[0:2], ("", HOLD))
                        result = run(["--stdin", "--json"], stdin=json.dumps(dict(
                            email="person@organization.example", company=raw)))
                        self.assertEqual(result.returncode, 1, result.stderr)
                        value = json.loads(result.stdout)["results"][0]["company"]
                        self.assertEqual((value["cleaned"], value["status"]), ("", HOLD))
        self.assertEqual(company("Jane Ann Marie Quill PhD")[1], HOLD)
        self.assertEqual(company("Jane Ann Marie Quill PhD LLC")[1], HOLD)
        for raw, want in (("Acme North River Capital III", "Acme North River Capital III"),
                          ("Acme North River Quill III LLC", "Acme North River Quill III")):
            self.assertEqual(company(raw), (want, OK, ""))

    def test_machine_company_words_case_without_weakening_personal_mac_hold(self):
        for raw, want in (("ACME MACHINE TOOLS LLC", "Acme Machine Tools"),
                          ("ACME MACHINERY INC", "Acme Machinery"),
                          ("ACME MACHINE-TOOLS LLC", "Acme Machine-Tools")):
            with self.subTest(raw=raw):
                self.assertEqual(company(raw), (want, OK, ""))
                result = run(["--stdin", "--json"], stdin=json.dumps(dict(
                    email="person@organization.example", company=raw)))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["results"][0]["company"]["cleaned"], want)
        for raw in ("MACDONALD", "MACKENZIE", "D'MACDONALD"):
            self.assertEqual(first(raw)[1], HOLD)
            self.assertEqual(company(raw + " FOODS")[1], HOLD)
        self.assertEqual(first("MACHINE")[1], HOLD)


class NinthReviewRegressions(unittest.TestCase):
    def test_compound_given_names_with_separate_surnames(self):
        for raw, last, want in (("Mary Ann", "Smith", "Mary Ann"),
                                ("Anna Maria", "Rossi", "Anna Maria"),
                                ("Jose Luis", "Garcia", "Jose Luis"),
                                ("Maria del Carmen", "Quill", "Maria del Carmen")):
            for source in (raw, raw.upper(), raw.lower(), "Dr. " + raw + " PhD III"):
                with self.subTest(source=source, last=last):
                    self.assertEqual(first(source, last), (want, OK, ""))
                    result = run(["--stdin", "--json"], stdin=json.dumps(dict(
                        email="person@organization.example", first_name=source, last_name=last)))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    value = json.loads(result.stdout)["results"][0]["first_name"]
                    self.assertEqual((value["cleaned"], value["status"]), (want, OK))

    def test_compound_roles_hold_with_or_without_surnames(self):
        for raw in ("Executive Assistant", "Customer Service", "Talent Acquisition"):
            for last in ("Jones", ""):
                with self.subTest(raw=raw, last=last):
                    result = run(["--stdin", "--json"], stdin=json.dumps(dict(
                        email="person@organization.example", first_name=raw, last_name=last)))
                    self.assertEqual(result.returncode, 1, result.stderr)
                    value = json.loads(result.stdout)["results"][0]["first_name"]
                    self.assertEqual((value["cleaned"], value["status"]), ("", HOLD))

    def test_compound_boundaries(self):
        for last in ("", "   "):
            self.assertEqual(first("Mary Ann", last)[1], HOLD)
        for raw in ("Jane Quill Ann", "de Jane Ann", "Jane Ann del", "Jane A.",
                    "Jane Ann Marie Rose", "Jane--Ann Marie", "Jane mARIE", "Jane MACDONALD"):
            with self.subTest(raw=raw):
                self.assertEqual(first(raw, "Quill")[1], HOLD)
        for particle in ("de", "del", "della", "da", "das", "do", "dos", "di", "la", "le",
                         "van", "von", "der", "den", "bin", "ben", "ibn", "al"):
            self.assertEqual(first("Maria " + particle + " Carmen", "Quill"),
                             ("Maria " + particle + " Carmen", OK, ""))
        self.assertEqual(first("MARY-ANN O'NEIL", "Smith"), ("Mary-Ann O'Neil", OK, ""))

    def test_compound_limit_is_settable_and_bad_arguments_are_sanitized(self):
        row = dict(email="person@organization.example", first_name="Jane Ann Marie Rose", last_name="Quill")
        result = run(["--stdin", "--json", "--compound-max-words", "4"], stdin=json.dumps(row))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["results"][0]["first_name"]["cleaned"],
                         "Jane Ann Marie Rose")
        for argument in (CANARY, "1", "100", "-2"):
            with self.subTest(argument=argument):
                result = run(["--stdin", "--compound-max-words", argument], stdin=json.dumps(row))
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertNotIn(CANARY, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertTrue(result.stderr.splitlines()[-1].startswith("Next:"))

    def test_compound_role_vocabulary(self):
        for word in ("executive assistant customer service services support talent acquisition recruiting "
                     "recruiter sales marketing operations finance accounts accounting billing admin "
                     "administrator office manager director officer team department desk help info contact "
                     "reception partnerships procurement purchasing engineering legal hr people success "
                     "growth partner lead head coordinator specialist owner founder president chief").split():
            for raw in ("Jane " + word, word + " Jane"):
                with self.subTest(raw=raw):
                    self.assertEqual(first(raw, "Quill")[1], HOLD)


class TenthReviewRegressions(unittest.TestCase):
    def cli_value(self, field, raw, last="", status=HOLD, cleaned="", args=()):
        row = dict(email="person@organization.example", **{field: raw})
        if last:
            row["last_name"] = last
        result = run(["--stdin", "--json", *args], stdin=json.dumps(row))
        self.assertEqual(result.returncode, 0 if status == OK else 1, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["results"][0]["email"], row["email"])
        value = data["results"][0][field]
        self.assertEqual(value["original"], raw)
        self.assertEqual((value["status"], value["cleaned"]), (status, cleaned))
        self.assertTrue(data["next"].startswith("Next:"))

    def test_standalone_departments_hold_using_shared_vocabulary(self):
        for word in sorted(names.COMPOUND_ROLE_WORDS - names.ROLE_WORDS):
            for raw in (word.title(), word.upper(), word.lower()):
                for last in ("", "Smith", raw):
                    with self.subTest(raw=raw, last=last):
                        self.assertEqual(first(raw, last)[0:2], ("", HOLD))
                        if word in {"finance", "operations", "recruiting", "procurement"}:
                            self.cli_value("first_name", raw, last)

    def test_department_surnames_remain_exempt(self):
        for last in ("Finance", "Operations", "Recruiting", "Procurement"):
            for raw in ("Jane " + last, last + ", Jane", "Jane, " + last):
                with self.subTest(raw=raw):
                    self.cli_value("first_name", raw, last, OK, "Jane")

    def test_connector_co_names_survive_suffix_removal(self):
        for raw, want in (("Smith&Co", "Smith & Co"), ("Smith & Co", "Smith & Co"),
                          ("Smith+Co", "Smith + Co"), ("Smith + Co", "Smith + Co")):
            for suffix in ("", " Ltd", " LLC"):
                with self.subTest(raw=raw + suffix):
                    self.cli_value("company", raw + suffix, status=OK, cleaned=want)

    def test_dangling_connectors_and_punctuation_hold(self):
        for raw in ("Smith&", "Smith +", "Smith & Inc", "Smith + LLC", "Smith!",
                    "Smith?", "Smith/", "Smith and", "Smith or", "Smith…", "Smith_",
                    "Acme R.O.S.A.", "Smith & C. O.", "Acme (Europe", "Acme Europe)"):
            with self.subTest(raw=raw):
                self.cli_value("company", raw)

    def test_common_company_abbreviations_clean(self):
        for raw, want in (("SMITH & CO", "Smith & Co"), ("SMITH & CO LLC", "Smith & Co"),
                          ("Smith & Co.", "Smith & Co"), ("Quill Bros.", "Quill Bros"),
                          ("QUILL BROS.", "Quill Bros"), ("Quill Bros", "Quill Bros")):
            with self.subTest(raw=raw):
                self.cli_value("company", raw, status=OK, cleaned=want)

    def test_surname_clue_is_normalized_before_compound_rules(self):
        for raw, last in (("John Smith Jr.", "Smith Jr."), ("John Smith III", "Smith III"),
                          ("John Smith", "Smith Jr."), ("Jos\u00e9 Garc\u00eda", "Garci\u0301a")):
            with self.subTest(raw=raw, last=last):
                cleaned = "Jos\u00e9" if raw.startswith("Jos") else "John"
                self.cli_value("first_name", raw, last, OK, cleaned)
        # a compound word that matches any surname word is unresolved
        self.cli_value("first_name", "John Smith", "Smith-Jones")

    def test_balanced_regional_qualifiers_clean(self):
        for raw, want in (("Acme (UK) Ltd", "Acme (UK)"), ("Acme (UK)", "Acme (UK)"),
                          ("Acme (Europe) LLC", "Acme (Europe)"), ("ACME (EUROPE) LLC", "Acme (Europe)"),
                          ("ACME (MCDONALD) LLC", "Acme (McDonald)")):
            with self.subTest(raw=raw):
                self.cli_value("company", raw, status=OK, cleaned=want)

    def test_own_name_company_matches_across_apostrophes_and_accents(self):
        for first_name, last_name, company in (("Jane", "O'Neil", "Jane O\u2019Neil"),
                                               ("Jane", "O\u2019Neil", "Jane O'Neil"),
                                               ("Jos\u00e9", "Garci\u0301a", "Jos\u00e9 Garc\u00eda")):
            with self.subTest(company=company):
                row = dict(email="person@organization.example", first_name=first_name,
                           last_name=last_name, company=company)
                result = run(["--stdin", "--json"], stdin=json.dumps(row))
                self.assertEqual(result.returncode, 1, result.stdout)
                value = json.loads(result.stdout)["results"][0]["company"]
                self.assertEqual(value["status"], HOLD)

    def test_comma_order_compares_the_surname_without_its_suffix(self):
        for raw in ("John, Smith Jr.", "John, Smith III", "John, Smith PhD", "John, Smith"):
            with self.subTest(raw=raw):
                self.cli_value("first_name", raw, "Smith", OK, "John")
        self.cli_value("first_name", "Smith Jr., John", "Smith", OK, "John")

    def test_surname_matches_across_apostrophe_forms(self):
        for raw, last, want in (("Jane, O\u2019Neil", "O'Neil", "Jane"), ("Jane, O'Neil", "O\u2019Neil", "Jane"),
                                ("Jane O\u2019Neil", "O'Neil", "Jane"), ("Jane O'Neil", "O\u2019Neil", "Jane"),
                                ("O\u2019Neil, Jane", "O'Neil", "Jane")):
            with self.subTest(raw=raw, last=last):
                self.cli_value("first_name", raw, last, OK, want)

    def test_comma_before_a_surname_suffix(self):
        for last in ("Smith, Jr.", "Smith, PhD", "Smith,Jr", "Smith , III"):
            with self.subTest(last=last):
                self.cli_value("first_name", "John Smith", last, OK, "John")
                self.cli_value("first_name", "Smith, John", last, OK, "John")

    def test_compound_legal_forms_are_removed_whole(self):
        for raw in ("Acme GmbH & Co. KG", "ACME GMBH & CO. KG", "Acme GmbH & Co KG", "Acme Ltd & Co"):
            with self.subTest(raw=raw):
                self.cli_value("company", raw, status=OK, cleaned="Acme")
        self.cli_value("company", "Smith & Co. KG", status=OK, cleaned="Smith & Co")

    def test_unbalanced_square_brackets_hold(self):
        for raw in ("Acme UK]", "Acme [UK LLC", "Acme ]UK[ Ltd"):
            with self.subTest(raw=raw):
                self.cli_value("company", raw)
        self.cli_value("company", "Acme [UK] Ltd", status=OK, cleaned="Acme [UK]")

    def test_placeholders_hold_after_extraction(self):
        for raw, last in (("Unknown Smith", "Smith"), ("Smith, Unknown", ""), ("Dr. Unknown", ""),
                          ("Unknown, PhD", ""), ("Mr. N/A", "")):
            with self.subTest(raw=raw, last=last):
                self.cli_value("first_name", raw, last)

    def test_three_given_words_need_a_particle_or_a_higher_limit(self):
        self.cli_value("first_name", "Mary Ann Smithson", "Smith")
        self.cli_value("first_name", "Maria del Carmen", "Quill", OK, "Maria del Carmen")
        self.cli_value("first_name", "Anna Maria Luisa", "Rossi", OK, "Anna Maria Luisa",
                       ("--compound-max-words", "3"))

    def test_confirmed_surname_removed_before_compound_rules(self):
        for raw, last, want in (("Mary Ann Smith", "Smith", "Mary Ann"),
                                ("MARY ANN SMITH", "Smith", "Mary Ann"),
                                ("Dr. Mary Ann Smith PhD", "Smith", "Mary Ann"),
                                ("Maria del Carmen de Quill", "de Quill", "Maria del Carmen"),
                                ("Mary Ann Sales", "Sales", "Mary Ann")):
            with self.subTest(raw=raw):
                self.cli_value("first_name", raw, last, OK, want)
        for raw in ("Mary Ann Smith", "Jane A. Smith", "Jane mARIE Smith",
                    "Jane MACDONALD Smith", "Executive Assistant Smith", "Jane Smith Ann",
                    "Mary Ann Smithson",
                    "Jane Ann Marie Rose Smith"):
            last = "" if raw == "Mary Ann Smith" else "Smith"
            with self.subTest(raw=raw, last=last):
                self.cli_value("first_name", raw, last)
        self.cli_value("first_name", "Jane Ann Marie Rose Smith", "Smith", OK,
                       "Jane Ann Marie Rose", ("--compound-max-words", "4"))


if __name__ == "__main__":
    unittest.main()
