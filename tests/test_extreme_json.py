"""JSON that breaks the parser itself is bad input: exit 2, a Next: line, no traceback, no echo."""

import ast
import contextlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CANARY = "private-input-canary-948"


def nested(depth):
    return "[" * depth + "0" + "]" * depth


DEEP = '{"' + CANARY + '": ' + nested(160000) + "}"  # RecursionError; Python 3.15 still parses 120,000
SMALL_DEEP = '{"' + CANARY + '": ' + nested(40000) + "}"  # fits the script that stops reading at 100 KB
DIGITS = '{"' + CANARY + '": ' + "1" * 5000 + "}"  # ValueError on Pythons with the int-digit limit

STDIN = [
    "skills/cold-email/scripts/check_deliverability.py",
    "skills/cold-email/scripts/clean_names.py",
    "skills/cold-email/scripts/score_experiment.py",
    "skills/cold-email/scripts/score_fleet.py",
    "skills/cold-email/scripts/score_letter.py",
    "skills/cold-email/scripts/score_list.py",
    "skills/cold-email/scripts/score_reply.py",
    "skills/cold-email/scripts/score_subject_line.py",
    "skills/cold-email/scripts/spam_word_lint.py",
    "skills/email-sequence/scripts/score.py",
    "skills/evp/scripts/score_evp.py",
    "skills/found-vs-deliverable/skills/found-vs-deliverable/scripts/score.py",
    "skills/founder-brand/scripts/score_post.py",
    "skills/geo/scripts/score.py",
    "skills/gtm-guardrails/skills/gtm-guardrails/scripts/score_guardrails.py",
    "skills/inbound-from-domain/skills/inbound-from-domain/scripts/score.py",
    "skills/landing-page/scripts/score.py",
    "skills/offer-stack/skills/offer-stack/scripts/score_stack.py",
    "skills/pricing/scripts/decoy_validator.py",
    "skills/pricing/scripts/score_anchor.py",
    "skills/pricing/scripts/score_price.py",
    "skills/proof-assets/skills/proof-assets/scripts/score_proof.py",
    "skills/prospect-list/skills/who-to-contact/scripts/score.py",
    "skills/prospect-list/skills/who-to-contact/scripts/score_seeds.py",
    "skills/psp/scripts/score_psp.py",
    "skills/qualify-before-enrich/skills/qualify-before-enrich/scripts/score.py",
    "skills/qualify-before-enrich/skills/qualify-before-enrich/scripts/score_tune.py",
    "skills/sales-offer/skills/cold-offer/scripts/score.py",
    "skills/signal-with-a-link/skills/signal-with-a-link/scripts/score.py",
    "skills/waterfall-email/skills/waterfall-email/scripts/score.py",
]
SMALL_LIMIT = {"skills/cold-email/scripts/check_deliverability.py"}
# script -> flags that read the file with a different parser than --stdin
FILES = {
    "skills/cold-email/scripts/score_reply.py": ["--batch"],
    "skills/cold-email/scripts/score_subject_line.py": ["--file"],
    "skills/cold-email/scripts/spam_word_lint.py": ["--file"],
}
WRITES_ONLY = {  # print JSON but never parse it
    "skills/gtm-leak-check/skills/gtm-leak-check/scripts/check.py",
    "skills/pricing/scripts/wtp_distribution.py",
}
OWN_TEST = {
    "skills/founder-brand/scripts/check_setup.py",
    "skills/pricing/scripts/pocket_price_waterfall.py",  # skills/pricing/tests/test_bad_input.py
}


def run(script, args, stdin=None, cwd=None):
    return subprocess.run([sys.executable, str(ROOT / script), *args], input=stdin,
                          capture_output=True, text=True, timeout=60, cwd=cwd)


def uses_json(path):
    """True for any way of importing json, so an aliased loader still counts."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import) and any(name.name.split(".")[0] == "json" for name in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "json":
            return True
    return False


class ExtremeJson(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)

    def load(self, script, name):
        spec = importlib.util.spec_from_file_location(name, ROOT / script)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # dataclasses look their module up by name
        self.addCleanup(sys.modules.pop, name, None)
        spec.loader.exec_module(module)
        return module

    def assert_bad_input(self, result):
        self.assertEqual(result.returncode, 2, result.stderr[-400:])
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn(CANARY, result.stdout + result.stderr)
        self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next:"), result.stderr[-400:])

    def payloads(self):
        # Pythons before the int-digit limit parse DIGITS, so it is not bad JSON there.
        return [("deep", DEEP)] + ([("digits", DIGITS)] if hasattr(sys, "get_int_max_str_digits") else [])

    def test_every_scorer(self):
        jobs = []
        for name, text in self.payloads():
            path = self.tmp / (name + ".json")
            path.write_text(text)
            jobs += [(script, name, ["--stdin"], SMALL_DEEP if text == DEEP and script in SMALL_LIMIT else text)
                     for script in STDIN]
            jobs += [(script, name, [flag, str(path)], None) for script, flags in FILES.items() for flag in flags]
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda job: run(job[0], job[2], job[3]), jobs))
        for (script, name, _, _), result in zip(jobs, results):
            with self.subTest(script=script, payload=name):
                self.assert_bad_input(result)
                self.assertNotIn("too large", result.stderr)  # the size limit would hide the parser

    def test_configs_read_beside_the_draft(self):
        rows = self.tmp / "rows.jsonl"
        rows.write_text('{"email": "a@example.com"}\n')
        for name, text in self.payloads():
            folder = self.tmp / name
            folder.mkdir()
            config = folder / "brand-config.json"
            config.write_text(text)
            with self.subTest(script="score_list.py --brand-config", payload=name):
                self.assert_bad_input(run("skills/cold-email/scripts/score_list.py",
                                          ["--file", str(rows), "--brand-config", str(config)]))
            with self.subTest(script="check_setup.py --dir", payload=name):
                self.assert_bad_input(run("skills/founder-brand/scripts/check_setup.py", ["--dir", str(folder)]))

    def test_one_bad_line_does_not_stop_a_reply_batch(self):
        batch = self.tmp / "replies.jsonl"
        batch.write_text('{"body": "sounds good"}\n' + DEEP + "\n")
        result = run("skills/cold-email/scripts/score_reply.py", ["--batch", str(batch)])
        self.assertEqual(result.returncode, 0, result.stderr[-400:])
        self.assertIn("1 replies", result.stdout)

    def test_a_reply_batch_with_no_replies_is_bad_input(self):
        batch = self.tmp / "blank.jsonl"
        batch.write_text("\n  \n")
        self.assert_bad_input(run("skills/cold-email/scripts/score_reply.py", ["--batch", str(batch)]))

    def test_nesting_that_parses_but_breaks_later(self):
        # json.loads accepts these depths; walking or printing the value is what used to crash.
        for depth in (600, 990):
            with self.subTest(script="geo", depth=depth):
                draft = '{"' + CANARY + '": 1, "brief": ' + nested(depth) + "}"
                self.assert_bad_input(run("skills/geo/scripts/score.py", ["--stdin"], draft))
        # The last few depths before the parser's own limit differ by Python, so try each one.
        examples = ROOT / "skills/geo/examples"
        good = json.loads((examples / "findability-good.json").read_text(encoding="utf-8"))
        good["brief"]["extra"] = "@@"
        for depth in range(985, 1000):
            with self.subTest(script="geo prints a passing draft back", depth=depth):
                draft = json.dumps(good).replace('"@@"', nested(depth))
                result = run("skills/geo/scripts/score.py", ["--stdin", "--json"], draft, cwd=examples)
                if result.returncode != 0:
                    self.assert_bad_input(result)
        batch = self.tmp / "nested-id.jsonl"
        batch.write_text('{"body": "sounds good", "id": "r1"}\n{"body": "sounds good", "id": ' + nested(990) + "}\n")
        result = run("skills/cold-email/scripts/score_reply.py", ["--batch", str(batch), "--json"])
        self.assertEqual(result.returncode, 0, result.stderr[-400:])
        self.assertIn(json.loads(result.stdout)[-1]["id"], ("r1", "2"))  # "r1" if this Python refused line 2

    def test_geo_refuses_a_draft_it_cannot_print(self):
        # Force the failure: the depth that parses but will not print differs by Python.
        geo = self.load("skills/geo/scripts/score.py", "geo_extreme_json")
        draft = str(ROOT / "skills/geo/examples/findability-good.json")
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["score.py", "--file", draft, "--json"]), \
                patch.object(geo.json, "dumps", side_effect=RecursionError), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as stopped:
            geo.main()
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertTrue(err.getvalue().splitlines()[-1].startswith("Next:"), err.getvalue())

    def test_a_price_too_large_to_divide_is_bad_input(self):
        path = ROOT / "skills/pricing/examples/tiers-healthy.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["tiers"][-1]["price"] = 10 ** 3999
        self.assert_bad_input(run("skills/pricing/scripts/decoy_validator.py", ["--stdin"], json.dumps(data)))

    def test_the_amount_limit(self):
        stack = self.load("skills/offer-stack/skills/offer-stack/scripts/score_stack.py", "stack_extreme_json")
        anchor = self.load("skills/pricing/scripts/score_anchor.py", "anchor_extreme_json")
        for value, kept in ((1e100, 1e100), (1.01e100, None)):
            with self.subTest(value=value):
                self.assertEqual(stack.number(value), kept)
                self.assertEqual(anchor.yearly({"amount": value, "period": "year"}), kept)

    def test_a_huge_but_finite_amount_still_scores(self):
        draft = (ROOT / "skills/pricing/examples/anchor-good.json").read_text(encoding="utf-8")
        draft = re.sub(r'"amount": [\d.]+', '"amount": 1000000000000001', draft, count=1)
        self.assertEqual(run("skills/pricing/scripts/score_anchor.py", ["--stdin"], draft).returncode, 0)

    def test_an_impossible_amount_is_not_a_number(self):
        cases = [
            ("skills/offer-stack/skills/offer-stack/scripts/score_stack.py",
             "skills/offer-stack/skills/offer-stack/examples/stack-good.json", '"amount": '),
            ("skills/offer-stack/skills/offer-stack/scripts/score_stack.py",
             "skills/offer-stack/skills/offer-stack/examples/stack-good.json", '"cost_each": '),
            ("skills/pricing/scripts/score_anchor.py", "skills/pricing/examples/anchor-good.json", '"amount": '),
        ]
        for script, example, key in cases:
            draft = (ROOT / example).read_text(encoding="utf-8")
            self.assertRegex(draft, key + r"\d")
            for value in ("1" + "0" * 4000, "1e999", "NaN"):
                with self.subTest(script=script, key=key, value=value[:5]):
                    result = run(script, ["--stdin"], re.sub(key + r"[\d.]+", key + value, draft, count=1))
                    self.assertEqual(result.returncode, 1, result.stderr[-300:])
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertTrue((result.stdout + result.stderr).strip().splitlines()[-1].startswith("Next:"))

    def test_a_broken_unicode_escape_still_prints(self):
        # JSON accepts a lone surrogate, but printing one as UTF-8 raises UnicodeEncodeError.
        stack, proof = "skills/offer-stack/skills/offer-stack/", "skills/proof-assets/skills/proof-assets/"
        guard, price, cold = "skills/gtm-guardrails/skills/gtm-guardrails/", "skills/pricing/", "skills/cold-email/"
        cases = [
            (stack + "scripts/score_stack.py", stack + "examples/stack-good.json",
             [("currency",), ("pains", 0, "id"), ("pains", 0, "unit"), ("components", 0, "removes", 0)]),
            (price + "scripts/score_anchor.py", price + "examples/anchor-good.json", [("frame",)]),
            (price + "scripts/score_price.py", price + "examples/price-good.json",
             [("value_metric",), ("contrast_set", 0), ("tribunal",)]),
            (proof + "scripts/score_proof.py", proof + "examples/proof-vague.json",
             [("assets", 0, "id"), ("assets", 0, "type")]),
            (guard + "scripts/score_guardrails.py", guard + "examples/guardrails-open-crm.json",
             [("settings", "permissions", "allow", 0)]),
            (cold + "scripts/score_letter.py", cold + "examples/letter-good.json", [("letter",)]),
            ("skills/psp/scripts/score_psp.py", "skills/psp/examples/good.json", [("pain",)]),
        ]
        jobs = [
            (cold + "scripts/score_subject_line.py", ["--stdin"], json.dumps({"subject": "\ud800"})),
            (cold + "scripts/spam_word_lint.py", ["--stdin"], json.dumps({"subject": "HELLO\ud800", "body": "hi"})),
            ("skills/evp/scripts/score_evp.py", ["--stdin"], json.dumps({"evp": "\ud800"})),
        ]
        for script, example, spots in cases:
            for keys in spots:
                data = json.loads((ROOT / example).read_text(encoding="utf-8"))
                spot = data
                for key in keys[:-1]:
                    spot = spot[key]
                spot[keys[-1]] = str(spot[keys[-1]]) + " \ud800"
                jobs.append((script, ["--stdin"], json.dumps(data)))
        for name, script, flag, rows in (
            ("list", "score_list.py", "--file", [{"email": "a\ud800@example.com", "company": "C"}]),
            ("replies", "score_reply.py", "--batch", [{"body": "sounds good", "id": "r\ud800"}]),
        ):
            path = self.tmp / (name + ".jsonl")
            path.write_text("\n".join(json.dumps(row) for row in rows) + "\n")
            jobs.append((cold + "scripts/" + script, [flag, str(path)], None))
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda job: run(*job), jobs))
        for (script, _, _), result in zip(jobs, results):
            with self.subTest(script=script):
                self.assertIn(result.returncode, (0, 1), result.stderr[-300:])
                self.assertNotIn("Traceback", result.stderr)
                self.assertIn("Next:", result.stdout)

    def test_every_pack_script_that_takes_input_can_print_any_text(self):
        # The cases above only reach the drafts they name. This catches a new script that forgets.
        missing = []
        for path in sorted(ROOT.glob("**/scripts/*.py")):
            name = path.relative_to(ROOT)
            # skill_link_scan.py is bundled unchanged from its source, and prints only what it read as UTF-8.
            if name.parts[0] in ("scripts", ".github") or name.name == "skill_link_scan.py":
                continue
            source = path.read_text(encoding="utf-8")
            if "parse_args(" in source and 'sys.stdout.reconfigure(errors="replace")' not in source:
                missing.append(str(name))
        self.assertEqual(missing, [])

    def test_tools_that_read_other_files_treat_it_as_unreadable(self):
        audit = self.load("skill-audit/skills/skill-audit/scripts/audit.py", "audit_extreme_json")
        checker = self.load("build-pack/scripts/check_pack.py", "check_pack_extreme_json")
        for name, text in self.payloads():
            path = self.tmp / (name + "-card.json")
            path.write_text(text)
            with self.subTest(payload=name):
                self.assertIsNone(audit.read_json(path))
                self.assertEqual(checker.load_card(path), (None, ["card is not a JSON object"]))

    def test_no_scorer_is_left_out(self):
        found = {str(p.relative_to(ROOT)) for p in (ROOT / "skills").rglob("scripts/*.py") if uses_json(p)}
        self.assertEqual(found, set(STDIN) | set(FILES) | OWN_TEST | WRITES_ONLY)
        for script in WRITES_ONLY:
            self.assertNotRegex((ROOT / script).read_text(encoding="utf-8"), r"\bloads?\b|JSONDecoder")


if __name__ == "__main__":
    unittest.main()
