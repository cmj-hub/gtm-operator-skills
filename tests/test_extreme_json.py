"""JSON that breaks the parser itself is bad input: exit 2, a Next: line, no traceback, no echo."""

import importlib.util
import re
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANARY = "private-input-canary-948"
DEEP = '{"' + CANARY + '": ' + "[" * 20000 + "]" * 20000 + "}"  # RecursionError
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
# script -> flags that read the file with a different parser than --stdin
FILES = {
    "skills/cold-email/scripts/score_reply.py": ["--batch"],
    "skills/cold-email/scripts/score_subject_line.py": ["--file"],
    "skills/cold-email/scripts/spam_word_lint.py": ["--file"],
}
OWN_TEST = {
    "skills/founder-brand/scripts/check_setup.py",
    "skills/pricing/scripts/pocket_price_waterfall.py",  # skills/pricing/tests/test_bad_input.py
}


def run(script, args, stdin=None):
    return subprocess.run([sys.executable, str(ROOT / script), *args], input=stdin,
                          capture_output=True, text=True, timeout=60)


class ExtremeJson(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)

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
            jobs += [(script, name, ["--stdin"], text) for script in STDIN]
            jobs += [(script, name, [flag, str(path)], None) for script, flags in FILES.items() for flag in flags]
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda job: run(job[0], job[2], job[3]), jobs))
        for (script, name, _, _), result in zip(jobs, results):
            with self.subTest(script=script, payload=name):
                self.assert_bad_input(result)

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

    def test_tools_that_read_other_files_treat_it_as_unreadable(self):
        def load(script, name):
            spec = importlib.util.spec_from_file_location(name, ROOT / script)
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module  # dataclasses look their module up by name
            self.addCleanup(sys.modules.pop, name, None)
            spec.loader.exec_module(module)
            return module

        audit = load("skill-audit/skills/skill-audit/scripts/audit.py", "audit_extreme_json")
        checker = load("build-pack/scripts/check_pack.py", "check_pack_extreme_json")
        for name, text in self.payloads():
            path = self.tmp / (name + "-card.json")
            path.write_text(text)
            with self.subTest(payload=name):
                self.assertIsNone(audit.read_json(path))
                self.assertEqual(checker.load_card(path), (None, ["card is not a JSON object"]))

    def test_no_scorer_is_left_out(self):
        reads_json = {str(p.relative_to(ROOT)) for p in (ROOT / "skills").rglob("scripts/*.py")
                      if re.search(r"\bloads?\s*\(", p.read_text(encoding="utf-8"))}
        self.assertEqual(reads_json, set(STDIN) | set(FILES) | OWN_TEST)


if __name__ == "__main__":
    unittest.main()
