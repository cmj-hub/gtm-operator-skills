"""A rejected path is operator input: no scorer echoes it, and exit 2 still ends with Next:."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANARY = "private-input-canary-948"

# (script, flag that takes a file or folder)
CLIS = [
    ("skills/cold-email/scripts/score_list.py", "--file"),
    ("skills/cold-email/scripts/score_reply.py", "--batch"),
    ("skills/founder-brand/scripts/check_setup.py", "--dir"),
    ("skills/founder-brand/scripts/score_post.py", "--file"),
    ("skills/gtm-guardrails/skills/gtm-guardrails/scripts/score_guardrails.py", "--file"),
    ("skills/gtm-leak-check/skills/gtm-leak-check/scripts/check.py", "--html-file"),
    ("skills/offer-stack/skills/offer-stack/scripts/score_stack.py", "--file"),
    ("skills/pricing/scripts/decoy_validator.py", "--file"),
    ("skills/pricing/scripts/pocket_price_waterfall.py", "--file"),
    ("skills/pricing/scripts/score_anchor.py", "--file"),
    ("skills/pricing/scripts/wtp_distribution.py", "--file"),
    ("skills/proof-assets/skills/proof-assets/scripts/score_proof.py", "--file"),
    ("skills/psp/scripts/score_psp.py", "--file"),
]


def run(script, args):
    extra = ["--domain", "example.com"] if script.endswith("gtm-leak-check/scripts/check.py") else []
    return subprocess.run([sys.executable, str(ROOT / script), *extra, *args],
                          capture_output=True, text=True, timeout=60)


class NoPathEcho(unittest.TestCase):
    def test_rejected_paths_are_not_echoed(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / (CANARY + "-folder")
            folder.mkdir()
            bad_text = Path(tmp) / (CANARY + "-latin1.json")
            bad_text.write_bytes(b"\xff\xfe\xfa not utf-8")
            missing = Path(tmp) / (CANARY + "-missing.json")
            for script, flag in CLIS:
                paths = [missing] if flag == "--dir" else [missing, folder, bad_text]
                if flag == "--html-file":
                    paths.remove(bad_text)  # a saved page need not be UTF-8; the leak check reads it leniently
                for path in paths:
                    with self.subTest(script=script, path=path.name):
                        result = run(script, [flag, str(path)])
                        self.assertEqual(result.returncode, 2, result.stderr)
                        self.assertNotIn(CANARY, result.stdout + result.stderr)
                        self.assertNotIn("Traceback", result.stderr)
                        self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next:"), result.stderr)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can read any file")
    def test_unreadable_files_are_bad_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            locked = Path(tmp) / (CANARY + "-locked.json")
            locked.write_text("{}")
            locked.chmod(0)
            try:
                for script, flag in CLIS:
                    if flag == "--dir":
                        continue
                    with self.subTest(script=script):
                        result = run(script, [flag, str(locked)])
                        self.assertEqual(result.returncode, 2, result.stderr)
                        self.assertNotIn(CANARY, result.stdout + result.stderr)
                        self.assertNotIn("Traceback", result.stderr)
                        self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next:"), result.stderr)
            finally:
                locked.chmod(0o600)

    def test_leak_check_does_not_echo_a_bad_domain(self):
        script = ROOT / "skills/gtm-leak-check/skills/gtm-leak-check/scripts/check.py"
        result = subprocess.run([sys.executable, str(script), "--domain", CANARY + ".invalid:bad"],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertNotIn(CANARY, result.stdout + result.stderr)
        self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next:"), result.stderr)

    def test_leak_check_rejects_a_malformed_page_url(self):
        script = ROOT / "skills/gtm-leak-check/skills/gtm-leak-check/scripts/check.py"
        page = ROOT / "skills/gtm-leak-check/skills/gtm-leak-check/examples/healthy-home.html"
        for url in ("https://[" + CANARY + ".com", "https://" + CANARY + ".com:bad/"):
            with self.subTest(url=url):
                result = subprocess.run([sys.executable, str(script), "--html-file", str(page), "--page-url", url],
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn(CANARY, result.stdout + result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next:"), result.stderr)

    def test_malformed_urls_are_refused_without_a_traceback(self):
        import json
        cases = [
            ("skills/landing-page/scripts/score.py", "skills/landing-page/examples/page-good.json", ["url"]),
            ("skills/signal-with-a-link/skills/signal-with-a-link/scripts/score.py",
             "skills/signal-with-a-link/skills/signal-with-a-link/examples/signal-good.json", ["url"]),
            ("skills/geo/scripts/score.py", "skills/geo/examples/findability-good.json", ["indexability_pass", "url"]),
        ]
        for script, example, keys in cases:
            for url in ("https://" + CANARY + ".example\uff1a443/", "https://[" + CANARY + ".example/"):
                with self.subTest(script=script, url=url):
                    data = json.loads((ROOT / example).read_text())
                    target = data
                    for key in keys[:-1]:
                        target = target[key]
                    target[keys[-1]] = url
                    result = subprocess.run([sys.executable, str(ROOT / script), "--stdin"], input=json.dumps(data),
                                            capture_output=True, text=True, timeout=60, cwd=str(ROOT / example).rsplit("/examples/", 1)[0])
                    self.assertIn(result.returncode, (1, 2), result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertNotIn(CANARY, result.stdout + result.stderr)
                    self.assertTrue((result.stderr or result.stdout).strip().splitlines()[-1].startswith("Next:"),
                                    result.stdout + result.stderr)

    def test_malformed_reply_batch_lines_are_bad_input(self):
        script = ROOT / "skills/cold-email/scripts/score_reply.py"
        with tempfile.TemporaryDirectory() as tmp:
            for body in ('{"' + CANARY + '":\n', '["' + CANARY + '"]\n', '{"' + CANARY + '":\n[]\n'):
                with self.subTest(body=body):
                    batch = Path(tmp) / "replies.jsonl"
                    batch.write_text(body)
                    result = run(str(script.relative_to(ROOT)), ["--batch", str(batch)])
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertNotIn(CANARY, result.stdout + result.stderr)
                    self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next:"), result.stderr)

    def test_reply_batch_with_some_bad_lines_scores_the_rest(self):
        script = "skills/cold-email/scripts/score_reply.py"
        with tempfile.TemporaryDirectory() as tmp:
            batch = Path(tmp) / "replies.jsonl"
            batch.write_text('{"body": "sounds good"}\n{"' + CANARY + '":\n')
            result = run(script, ["--batch", str(batch)])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("1 replies", result.stdout)
            self.assertNotIn(CANARY, result.stdout + result.stderr)
            self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next:"), result.stderr)

    def test_file_and_stdin_together_are_bad_input(self):
        for script in ("skills/evp/scripts/score_evp.py", "skills/psp/scripts/score_psp.py"):
            with self.subTest(script=script):
                result = subprocess.run([sys.executable, str(ROOT / script), "--stdin", "--file", CANARY + "-missing.json"],
                                        input="{}", capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertNotIn(CANARY, result.stdout + result.stderr)
                self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next:"), result.stderr)

    def test_guardrails_does_not_echo_a_rejected_server_name(self):
        script = ROOT / "skills/gtm-guardrails/skills/gtm-guardrails/scripts/score_guardrails.py"
        for payload in ('{"crm_servers": ["' + CANARY + '!"]}', '{"crm_servers": [{"x": "' + CANARY + '"}]}'):
            with self.subTest(payload=payload):
                result = subprocess.run([sys.executable, str(script), "--stdin"], input=payload,
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn(CANARY, result.stdout + result.stderr)
                self.assertTrue(result.stderr.strip().splitlines()[-1].startswith("Next:"), result.stderr)


if __name__ == "__main__":
    unittest.main()
