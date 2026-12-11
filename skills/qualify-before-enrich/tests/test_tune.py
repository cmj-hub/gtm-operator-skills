#!/usr/bin/env python3
"""score_tune.py: a fit question is scaled only after two clean rounds in a row."""

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "qualify-before-enrich"
EXAMPLES = SKILL / "examples"
SCRIPT = SKILL / "scripts" / "score_tune.py"
CANARY = "canary-secret-xyz"
NEXT_FIX = "Next: fix the lines above, run the question on a fresh batch, and run this again."

spec = importlib.util.spec_from_file_location("score_tune", SCRIPT)
tune = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tune)

QUESTION = {
    "text": "Is this company a deposit-taking bank?",
    "yes": "It holds customer deposits and is licensed as a bank.",
    "no": "A lender, a vendor to banks, a broker or anything else.",
    "version": "v2",
}


def make_rows(prefix, yes=5, no=5, wrong=()):
    """Ten labelled rows. Indexes in `wrong` get the opposite answer."""
    rows = []
    for i in range(yes + no):
        label = "yes" if i < yes else "no"
        answer = label
        if i in wrong:
            answer = "no" if label == "yes" else "yes"
        rows.append({"domain": f"{prefix}{i}.example", "answer": answer, "label": label})
    return rows


def rnd(prefix, version="v2", **kw):
    return {"question_version": version, "rows": make_rows(prefix, **kw)}


def draft(**changes):
    data = {"question": dict(QUESTION), "rounds": [rnd("a"), rnd("b")]}
    data.update(changes)
    return data


def reasons(data):
    return tune.check(data)["reasons"]


def has(data, prefix):
    return any(r.startswith(prefix) for r in reasons(data))


def run(args, stdin=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin,
                          capture_output=True, text=True, timeout=10)


def score(obj, *extra):
    return run(["--stdin", *extra], stdin=json.dumps(obj))


class Question(unittest.TestCase):
    def test_good_question_passes(self):
        self.assertTrue(tune.check(draft())["ok"], reasons(draft()))

    def test_missing_question(self):
        data = draft()
        del data["question"]
        self.assertTrue(has(data, "missing question"))

    def test_missing_descriptions(self):
        for key in ("yes", "no"):
            q = dict(QUESTION)
            q[key] = ""
            self.assertTrue(has(draft(question=q), f"missing {key} description"), key)

    def test_open_question_refused(self):
        for text in ("Which industry is this company in?", "What does this company sell?",
                     "Describe the company", "How many staff does it have?"):
            q = dict(QUESTION, text=text)
            self.assertTrue(has(draft(question=q), "not a yes or no question"), text)

    def test_two_things_at_once_refused(self):
        for text in ("Is this company a bank and does it hold deposits?",
                     "Is this company a bank or is it a credit union?",
                     "Is this a bank? Does it hold deposits?",
                     "Is this company both a bank and licensed in Canada?",
                     "Is this company a bank, not a lender? Does it hold deposits?"):
            q = dict(QUESTION, text=text)
            self.assertTrue(has(draft(question=q), "asks about two things"), text)

    def test_one_thing_with_or_in_the_description_is_fine(self):
        q = dict(QUESTION, text="Is this company a deposit-taking bank, not a lender or a vendor?")
        self.assertFalse(has(draft(question=q), "asks about two things"))

    def test_conditions_after_exclusions_are_refused(self):
        for text in (
            "Is this company a bank, not a lender, and based in Canada?",
            "Is this company a bank, not a lender, and does it employ over 100 people?",
            "Is this company a bank, not a lender and based in Canada?",
        ):
            with self.subTest(text=text):
                result = score(draft(question=dict(QUESTION, text=text)))
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("asks about two things", result.stdout)

    def test_semicolon_clauses_are_refused(self):
        for text in (
            "Does this company hold deposits; does it sell software?",
            "Is this company a bank; does it employ over 100 people?",
        ):
            with self.subTest(text=text):
                self.assertEqual(score(draft(question=dict(QUESTION, text=text))).returncode, 1)

    def test_single_service_and_product_noun_phrases_pass(self):
        for text in (
            "Does this company provide mergers and acquisitions advisory services?",
            "Does this company sell research and development software?",
            "Does this company provide research and development services?",
            "Does this company offer training and certification services?",
        ):
            with self.subTest(text=text):
                result = score(draft(question=dict(QUESTION, text=text)))
                self.assertEqual(result.returncode, 0, result.stdout)

    def test_numeric_grouping_commas_preserve_one_condition(self):
        for number in ("1000", "1,000", "1,000,000"):
            with self.subTest(number=number):
                text = f"Does this company have more than {number} employees?"
                self.assertEqual(score(draft(question=dict(QUESTION, text=text))).returncode, 0)
        self.assert_question_refused(
            "Does this company have more than 1,000 employees, sell software?",
            "asks about two things")

    def test_shared_category_head_without_a_phrase_whitelist(self):
        for verb, category in (("provide", "health and safety services"),
                               ("sell", "food and beverage software"),
                               ("offer", "travel and tourism products")):
            with self.subTest(category=category):
                text = f"Does this company {verb} {category}?"
                self.assertEqual(score(draft(question=dict(QUESTION, text=text))).returncode, 0)
                for suffix in (" and employ people?", " while employing people?",
                               " but also sell hardware?"):
                    self.assert_question_refused(text[:-1] + suffix, "asks about two things")
        self.assert_question_refused(
            "Does this company hold deposits and sell software?", "asks about two things")

    def test_explicit_coordinators_add_a_condition(self):
        for text in (
            "Is this company a bank but also a software vendor?",
            "Does this company sell software while employing more than 100 people?",
            "Is this company a bank yet also a software vendor?",
            "Is this company a bank as well as a software vendor?",
        ):
            with self.subTest(text=text):
                self.assert_question_refused(text, "asks about two things")

    def test_category_relative_clause_adds_a_condition(self):
        for text in (
            "Is this company a bank that employs more than 100 people?",
            "Is this company a bank which employs more than 100 people?",
        ):
            with self.subTest(text=text):
                self.assert_question_refused(text, "asks about two things")
        self.assertEqual(score(draft(question=dict(QUESTION, text="Is this company a bank?"))).returncode, 0)

    def test_conjunction_inside_location_name_passes(self):
        text = "Is this company headquartered in Trinidad and Tobago?"
        self.assertEqual(score(draft(question=dict(QUESTION, text=text))).returncode, 0)

    def test_noun_phrases_do_not_hide_added_predicates(self):
        for text in (
            "Does this company provide research and development services and employ people?",
            "Does this company provide research and sell software?",
            "Is this company headquartered in Trinidad and Tobago and profitable?",
        ):
            with self.subTest(text=text):
                self.assertEqual(score(draft(question=dict(QUESTION, text=text))).returncode, 1)

    def test_shared_auxiliary_compounds_and_alternatives_refused(self):
        for text in (
            "Does this company sell software and employ more than 100 people?",
            "Is this company based in Canada and profitable?",
            "Does this company hold deposits and sell software?",
            "Is this company a bank or a lender?",
        ):
            with self.subTest(text=text):
                self.assertTrue(has(draft(question=dict(QUESTION, text=text)), "asks about two things"))

    def test_both_in_names_and_single_customer_segments_passes(self):
        for text in (
            "Is this company incorporated as Both Ltd?",
            "Does this company serve both sides of a marketplace?",
            "Is this company a vendor to both banks and lenders?",
        ):
            with self.subTest(text=text):
                self.assertTrue(tune.check(draft(question=dict(QUESTION, text=text)))["ok"])

    def test_contracted_auxiliary_passes(self):
        for text in ("Isn't this company a deposit-taking bank?",
                     "Doesn't this company hold deposits?",
                     "Can't this company accept deposits?",
                     "Won't this company accept deposits?",
                     "Isn’t this company a deposit-taking bank?"):
            with self.subTest(text=text):
                self.assertTrue(tune.check(draft(question=dict(QUESTION, text=text)))["ok"])

    def assert_question_refused(self, text, reason):
        data = draft(question=dict(QUESTION, text=text))
        result = score(data)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(reason, result.stdout)
        self.assertTrue(any(line.startswith("- ") and " → " in line
                            for line in result.stdout.splitlines()))
        self.assertEqual(result.stdout.strip().splitlines()[-1], NEXT_FIX)
        self.assertEqual(result.stderr, "")
        result = score(data, "--json")
        self.assertEqual(result.returncode, 1, result.stdout)
        out = json.loads(result.stdout)
        self.assertFalse(out["ok"])
        self.assertIn(reason, " ".join(out["reasons"]))

    def test_capitalized_predicates_are_not_location_names(self):
        for text in (
            "Is this company headquartered in Canada and GDPR-compliant?",
            "Is this company based in Canada and ISO-certified?",
            "Is this company based in Canada and Profitable?",
            "Is this company based in Trinidad and Tobago and ISO-certified?",
        ):
            with self.subTest(text=text):
                self.assert_question_refused(text, "asks about two things")

    def test_known_compound_locations_still_pass(self):
        for name in ("Trinidad and Tobago", "Bosnia and Herzegovina",
                     "Antigua and Barbuda", "Saint Vincent and the Grenadines"):
            with self.subTest(name=name):
                data = draft(question=dict(QUESTION, text=f"Is this company based in {name}?"))
                self.assertEqual(score(data).returncode, 0)

    def test_punctuation_cannot_join_fit_predicates(self):
        for text in (
            "Is this company a bank, does it hold deposits?",
            "Does this company hold deposits, sell software?",
            "Is this company a bank? Does it hold deposits",
            "Does this company sell software, employ more than 100 people?",
            "Is this company a bank, does it sell software?",
            "Is this company a bank, not a lender, sell software?",
        ):
            with self.subTest(text=text):
                self.assert_question_refused(text, "asks about two things")

    def test_supported_noun_phrases_with_exclusions_still_pass(self):
        for text in (
            "Does this company provide research and development services, not a product?",
            "Is this company a vendor to both banks and lenders, not a bank?",
            "Is this company based in Trinidad and Tobago, not a lender or a vendor?",
        ):
            with self.subTest(text=text):
                self.assertEqual(score(draft(question=dict(QUESTION, text=text))).returncode, 0)

    def test_auxiliary_led_requests_are_not_company_fit_questions(self):
        for text in (
            "Can you describe what this company sells?",
            "Could you explain what this company does?",
            "Would you list this company's products?",
            "Can we summarize this company's services?",
        ):
            with self.subTest(text=text):
                self.assert_question_refused(text, "not a yes or no question")
                self.assertIn("ask directly about the company, not the reader",
                              score(draft(question=dict(QUESTION, text=text))).stdout)

    def test_company_capability_questions_still_pass(self):
        for text in ("Can this company accept deposits?",
                     "Does this company describe its products online?",
                     "Can this company describe its products online?"):
            with self.subTest(text=text):
                self.assertEqual(score(draft(question=dict(QUESTION, text=text))).returncode, 0)

    def test_period_and_colon_cannot_join_question_clauses(self):
        for text in (
            "Is this company a bank. What does it sell?",
            "Is this company a bank: does it accept deposits?",
            "Is this company a bank.Does it sell software?",
        ):
            with self.subTest(text=text):
                self.assert_question_refused(text, "asks about two things")

    def test_punctuation_inside_company_names_still_passes(self):
        for text in ("Is this company Acme Inc.?",
                     "Is this company Example: Holdings?",
                     "Is this company A.B. Holdings?"):
            with self.subTest(text=text):
                self.assertEqual(score(draft(question=dict(QUESTION, text=text))).returncode, 0)

    def test_exclusion_cannot_mask_predicate_adjectives(self):
        for text in ("Is this company a bank, not a lender or ISO-certified?",
                     "Is this company a bank, not a lender or profitable?"):
            with self.subTest(text=text):
                self.assert_question_refused(text, "asks about two things")

    def test_terminal_or_not_is_one_binary_condition(self):
        for text in ("Is this company a bank or not?",
                     "Does this company hold deposits or not?",
                     "Does this company hold deposits or not"):
            with self.subTest(text=text):
                self.assertEqual(score(draft(question=dict(QUESTION, text=text))).returncode, 0)
        for text in ("Is this company a bank or a lender?",
                     "Is this company a bank or not profitable?",
                     "Is this company a bank and profitable or not?",
                     "Is this company a bank or not: does it accept deposits?"):
            with self.subTest(text=text):
                self.assert_question_refused(text, "asks about two things")

    def test_symbolic_coordination_refused(self):
        self.assert_question_refused(
            "Does this company sell software & employ more than 100 people?",
            "asks about two things")

    def test_indirect_description_requests_refused(self):
        for subject in ("someone", "anyone", "somebody", "they", "the operator"):
            with self.subTest(subject=subject):
                self.assert_question_refused(
                    f"Can {subject} describe what this company sells?",
                    "not a yes or no question")

    def test_same_yes_and_no_description_refused(self):
        q = dict(QUESTION, no=QUESTION["yes"])
        self.assertTrue(has(draft(question=q), "yes and no descriptions are the same"))


class Rounds(unittest.TestCase):
    def test_no_rounds(self):
        self.assertTrue(has(draft(rounds=[]), "no rounds"))

    def test_one_round_is_not_enough(self):
        self.assertTrue(has(draft(rounds=[rnd("a")]), "only 1 round"))

    def test_too_few_labelled_rows(self):
        data = draft(rounds=[rnd("a"), rnd("b", yes=3, no=3)])
        self.assertTrue(has(data, "round 2 has 6 labelled rows"))

    def test_unlabelled_rows_do_not_count(self):
        second = rnd("b")
        for row in second["rows"][:3]:
            row["label"] = None
        self.assertTrue(has(draft(rounds=[rnd("a"), second]), "round 2 has 7 labelled rows"))

    def test_agreement_floor_default_is_100(self):
        data = draft(rounds=[rnd("a"), rnd("b", wrong=(0,))])
        self.assertTrue(has(data, "round 2 agreement 90%"))

    def test_agreement_floor_is_settable(self):
        data = draft(rounds=[rnd("a"), rnd("b", wrong=(0,))], agreement_floor=0.9)
        self.assertTrue(tune.check(data)["ok"], reasons(data))

    def test_min_rows_is_settable(self):
        data = draft(rounds=[rnd("a", yes=3, no=3), rnd("b", yes=3, no=3)], min_rows=6)
        self.assertTrue(tune.check(data)["ok"], reasons(data))

    def test_unsure_counts_as_disagreement(self):
        second = rnd("b")
        second["rows"][0]["answer"] = "unsure"
        result = tune.check(draft(rounds=[rnd("a"), second]))
        self.assertFalse(result["ok"])
        self.assertEqual(result["rounds"][1]["disagreements"],
                         [{"domain": "b0.example", "answered": "unsure", "labelled": "yes"}])

    def test_earlier_disagreement_does_not_block(self):
        data = draft(rounds=[rnd("x", version="v1", wrong=(0, 1)), rnd("a"), rnd("b")])
        self.assertTrue(tune.check(data)["ok"], reasons(data))

    def test_clean_rounds_must_be_the_last_two_in_a_row(self):
        data = draft(rounds=[rnd("a"), rnd("b"), rnd("c", wrong=(0,))])
        self.assertTrue(has(data, "round 3 agreement"))

    def test_different_versions_refused(self):
        data = draft(rounds=[rnd("a", version="v1"), rnd("b", version="v2")])
        self.assertTrue(has(data, "last two rounds used different question versions"))

    def test_question_text_stands_in_for_a_version(self):
        a = {"question": "Is it a bank?", "rows": make_rows("a")}
        b = {"question": "Is it a deposit-taking bank?", "rows": make_rows("b")}
        data = draft(rounds=[a, b])
        data["question"].pop("version")
        self.assertTrue(has(data, "last two rounds used different question versions"))
        same = draft(rounds=[a, {"question": "Is it a bank?", "rows": make_rows("b")}])
        same["question"].pop("version")
        same["question"]["text"] = "Is it a bank?"
        self.assertTrue(tune.check(same)["ok"], reasons(same))

    def test_current_text_and_version_references_can_mix_in_either_order(self):
        for index in (0, 1):
            with self.subTest(text_round=index):
                data = draft()
                item = data["rounds"][index]
                del item["question_version"]
                item["question"] = QUESTION["text"]
                result = score(data, "--json")
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertTrue(json.loads(result.stdout)["ok"])
                item["question"] = "Does this company sell software?"
                result = score(data)
                self.assertEqual(result.returncode, 1)
                self.assertIn("tested different question text", result.stdout)
                item["question"] = QUESTION["text"]
                data["rounds"][1 - index]["question_version"] = "v1"
                self.assertEqual(score(data).returncode, 1)

    def test_round_without_a_version_refused(self):
        second = rnd("b")
        del second["question_version"]
        self.assertTrue(has(draft(rounds=[rnd("a"), second]), "round 2 names no question version"))

    def test_tested_version_must_be_the_current_question(self):
        data = draft(rounds=[rnd("a", version="v1"), rnd("b", version="v1")])
        self.assertTrue(has(data, "the question is v2 but the last two rounds tested v1"))

    def test_version_cannot_hide_mismatched_tested_text(self):
        for indexes in ((0,), (1,), (0, 1)):
            with self.subTest(indexes=indexes):
                data = draft()
                for index in indexes:
                    data["rounds"][index]["question"] = "Does this company sell payroll software?"
                result = score(data)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("tested different question text", result.stdout)
                self.assertTrue(result.stdout.strip().splitlines()[-1].startswith("Next:"))

    def test_version_and_matching_tested_text_pass(self):
        data = draft()
        for item in data["rounds"]:
            item["question"] = QUESTION["text"]
        self.assertEqual(score(data).returncode, 0)

    def test_earlier_tested_text_does_not_block_current_rounds(self):
        earlier = rnd("x", version="v1")
        earlier["question"] = "Does this company sell payroll software?"
        self.assertTrue(tune.check(draft(rounds=[earlier, rnd("a"), rnd("b")]))["ok"])

    def test_missing_current_version_cannot_approve_changed_wording(self):
        data = draft()
        data["question"].pop("version")
        data["question"]["text"] = "Does this company sell payroll software?"
        result = tune.check(data)
        self.assertFalse(result["ok"])
        self.assertIn("set question.version", " ".join(result["fixes"]))

    def test_root_dot_domains_cannot_be_reused(self):
        data = draft(rounds=[rnd("a"), rnd("a")])
        for row in data["rounds"][1]["rows"]:
            row["domain"] = row["domain"].upper() + "."
        self.assertTrue(has(data, "round 2 repeats 10 domains"))

    def test_root_dot_domains_cannot_be_duplicated(self):
        data = draft()
        rows = data["rounds"][1]["rows"]
        rows[1]["domain"] = rows[0]["domain"] + "."
        self.assertTrue(has(data, "round 2 lists a domain twice"))

    def test_label_balance_is_settable_in_both_directions(self):
        data = draft(min_per_label=1, rounds=[rnd("a", yes=10, no=0), rnd("b", yes=9, no=1)])
        self.assertTrue(tune.check(data)["ok"], reasons(data))
        self.assertEqual(tune.check(data)["min_per_label"], 1)
        data = draft(min_per_label=11)
        self.assertTrue(has(data, "only 10 no labels"))
        self.assertTrue(has(data, "only 10 yes labels"))

    def test_repeated_domains_refused(self):
        data = draft(rounds=[rnd("a"), rnd("a")])
        self.assertTrue(has(data, "round 2 repeats"))

    def test_duplicate_domain_in_a_round_refused(self):
        second = rnd("b")
        second["rows"][1]["domain"] = second["rows"][0]["domain"]
        self.assertTrue(has(draft(rounds=[rnd("a"), second]), "round 2 lists"))

    def test_only_yeses_cannot_show_false_positives(self):
        data = draft(rounds=[rnd("a", yes=10, no=0), rnd("b", yes=10, no=0)])
        self.assertTrue(has(data, "only 0 no labels"))

    def test_only_nos_refused(self):
        data = draft(rounds=[rnd("a", yes=0, no=10), rnd("b", yes=1, no=9)])
        self.assertTrue(has(data, "only 1 yes label"))

    def test_balance_counts_both_rounds_together(self):
        data = draft(rounds=[rnd("a", yes=9, no=1), rnd("b", yes=9, no=1)])
        self.assertTrue(tune.check(data)["ok"], reasons(data))

    def test_every_reason_has_a_fix(self):
        result = tune.check(draft(rounds=[rnd("a", yes=10, no=0, wrong=(0,))]))
        self.assertTrue(result["reasons"])
        self.assertEqual(len(result["reasons"]), len(result["fixes"]))
        self.assertNotIn("rewrite that line", result["fixes"])


class Cli(unittest.TestCase):
    def test_ready_example_passes(self):
        result = run(["--file", str(EXAMPLES / "fit-tune-ready.json")])
        self.assertEqual(result.returncode, 0, result.stdout)
        lines = result.stdout.strip().splitlines()
        self.assertIn("deposit-taking bank", result.stdout)
        self.assertIn("round 1", result.stdout)
        self.assertIn("round 3", result.stdout)
        self.assertTrue(lines[-1].startswith("Next: run this question over the full list"), lines[-1])
        self.assertIn("ICP field check", lines[-1])
        self.assertIn("before any paid lookup", lines[-1])

    def test_not_ready_example_refuses(self):
        result = run(["--file", str(EXAMPLES / "fit-tune-not-ready.json")])
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("→ tighten the yes/no description for this case", result.stdout)
        self.assertIn("refused:", result.stdout)
        self.assertEqual(result.stdout.strip().splitlines()[-1], NEXT_FIX)

    def test_disagreement_line_shape(self):
        second = rnd("b")
        second["rows"][0]["answer"] = "no"
        result = score(draft(rounds=[rnd("a"), second]))
        self.assertEqual(result.returncode, 1)
        self.assertIn("- b0.example: answered no, labelled yes → tighten the yes/no description for this case",
                      result.stdout)
        self.assertIn("round 2 (v2): 10 labelled, 9 agree (90%)", result.stdout)

    def test_refusal_lines_read_what_and_change(self):
        result = score(draft(rounds=[rnd("a")]))
        reason_lines = [ln for ln in result.stdout.splitlines() if ln.startswith("- ") and " → " in ln]
        self.assertTrue(reason_lines)

    def test_json_output(self):
        result = score(draft(), "--json")
        self.assertEqual(result.returncode, 0)
        out = json.loads(result.stdout)
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["rounds"]), 2)
        self.assertEqual(out["rounds"][0]["agreement"], 1.0)
        self.assertTrue(out["next"].startswith("Next: run this question over the full list"))

    def test_json_refusal(self):
        out = json.loads(score(draft(rounds=[rnd("a")]), "--json").stdout)
        self.assertFalse(out["ok"])
        self.assertEqual(len(out["reasons"]), len(out["fixes"]))


class BadInput(unittest.TestCase):
    def assert_bad(self, result):
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertNotIn(CANARY, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next:"))
        self.assertEqual(result.stdout, "")

    def test_url_domains_cannot_hide_duplicates_or_reuse(self):
        reused = draft(rounds=[rnd("a"), rnd("a")])
        for row in reused["rounds"][1]["rows"]:
            row["domain"] = "https://" + row["domain"]
        duplicate = draft()
        rows = duplicate["rounds"][1]["rows"]
        rows[1]["domain"] = "https://" + rows[0]["domain"]
        for data in (reused, duplicate):
            data["canary"] = CANARY
            with self.subTest(data=data):
                self.assert_bad(score(data))

    def test_invalid_hostnames_are_sanitized_bad_input(self):
        for domain in (f"https://{CANARY}.example", f"{CANARY}.example/path",
                       f"{CANARY}.example:443", f"user@{CANARY}.example",
                       f"{CANARY} .example", f"-{CANARY}.example",
                       f"{CANARY}..example"):
            with self.subTest(domain=domain):
                data = draft()
                data["rounds"][1]["rows"][0]["domain"] = domain
                self.assert_bad(score(data))

    def test_large_integer_has_sanitized_decode_failure(self):
        raw = '{"canary":"' + CANARY + '","min_rows":' + '9' * 5000 + '}'
        self.assert_bad(run(["--stdin"], stdin=raw))

    def test_cli_errors_never_echo_arguments(self):
        for args in (["--" + CANARY], ["--stdin", CANARY], ["--file", "--" + CANARY]):
            with self.subTest(args=args):
                self.assert_bad(run(args))

    def test_invalid_label_minimum_is_bad_input(self):
        for value in (CANARY, 0, -1, True, 1.5, None):
            with self.subTest(value=value):
                self.assert_bad(score(draft(min_per_label=value)))

    def test_json_bad_input_still_has_sanitized_next_on_stderr(self):
        self.assert_bad(run(["--stdin", "--json"], stdin=f"{{ {CANARY}"))
        self.assert_bad(score(draft(min_rows=CANARY), "--json"))

    def test_missing_file(self):
        self.assert_bad(run(["--file", f"/nonexistent/{CANARY}.json"]))

    def test_broken_json(self):
        self.assert_bad(run(["--stdin"], stdin=f"{{ {CANARY}"))

    def test_not_an_object(self):
        self.assert_bad(run(["--stdin"], stdin=json.dumps([CANARY])))

    def test_no_input_flag(self):
        self.assert_bad(run([]))

    def test_both_flags(self):
        self.assert_bad(run(["--stdin", "--file", "x.json"], stdin="{}"))

    def test_not_utf8(self):
        result = subprocess.run([sys.executable, str(SCRIPT), "--stdin"], input=b"\xff\xfe" + CANARY.encode(),
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(CANARY.encode(), result.stdout + result.stderr)
        self.assertNotIn(b"Traceback", result.stdout + result.stderr)
        self.assertTrue(result.stderr.strip().splitlines()[-1].startswith(b"Next:"))

    def test_wrong_types_never_echo_the_value(self):
        bad = [
            draft(question=CANARY),
            draft(question=dict(QUESTION, text=[CANARY])),
            draft(rounds=CANARY),
            draft(rounds=[CANARY]),
            draft(rounds=[{"question_version": "v2", "rows": CANARY}]),
            draft(rounds=[{"question_version": "v2", "rows": [CANARY]}]),
            draft(rounds=[{"question_version": ["v2", CANARY], "rows": []}]),
            draft(rounds=[{"question_version": "v2", "rows": [{"domain": CANARY, "answer": CANARY, "label": "yes"}]}]),
            draft(rounds=[{"question_version": "v2", "rows": [{"domain": "a.example", "answer": "yes", "label": CANARY}]}]),
            draft(rounds=[{"question_version": "v2", "rows": [{"domain": 7, "answer": "yes", "label": "yes"}]}]),
            draft(rounds=[{"question_version": "v2", "rows": [{"domain": "a.example", "label": "yes"}]}]),
            draft(rounds=[{"question_version": "v2", "rows": [{"domain": "a.example", "answer": "yes", "label": "yes",
                                                              "probability": CANARY}]}]),
            draft(rounds=[{"question_version": "v2", "rows": [{"domain": "a.example", "answer": "yes", "label": "yes",
                                                              "probability": 1.5}]}]),
            draft(rounds=[{"question_version": "v2", "rows": [{"domain": f"a\n{CANARY}", "answer": "yes",
                                                              "label": "yes"}]}]),
            draft(min_rows=CANARY),
            draft(min_rows=0),
            draft(min_rows=True),
            draft(agreement_floor=CANARY),
            draft(agreement_floor=0),
            draft(agreement_floor=1.5),
        ]
        for obj in bad:
            self.assert_bad(score(obj))

    def test_file_content_never_echoed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.json"
            path.write_text(json.dumps({"question": CANARY}), encoding="utf-8")
            self.assert_bad(run(["--file", str(path)]))


class Examples(unittest.TestCase):
    def test_examples_use_reserved_domains_only(self):
        for name in ("fit-tune-ready.json", "fit-tune-not-ready.json"):
            data = json.loads((EXAMPLES / name).read_text(encoding="utf-8"))
            for rnd_ in data["rounds"]:
                for row in rnd_["rows"]:
                    self.assertTrue(row["domain"].endswith(".example"), row["domain"])


if __name__ == "__main__":
    unittest.main()
