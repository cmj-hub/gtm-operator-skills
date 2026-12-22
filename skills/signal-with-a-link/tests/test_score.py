#!/usr/bin/env python3
"""score.py accepts a dated linkable signal or refuses undated / unlinkable claims."""

import json
import subprocess
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "signal-with-a-link"
EXAMPLES = SKILL / "examples"
CELL = "super-secret-cell"
AS_OF = ["--as-of", "2026-10-08"]


def run(args, stdin=None):
    return subprocess.run(
        [sys.executable, str(SKILL / "scripts" / "score.py"), *args],
        input=stdin,
        capture_output=True,
        text=True,
    )


def score(obj, *extra):
    return run(["--stdin", *AS_OF, *extra], stdin=json.dumps(obj))


GOOD = {
    "company": "Northwind",
    "event": "Posted a Demand Gen Lead role on LinkedIn",
    "url": "https://www.linkedin.com/jobs/view/4019283741",
    "date": "2026-10-04",
}


class ScoreSignal(unittest.TestCase):
    def test_good_draft_prints_signal(self):
        result = run(["--file", str(EXAMPLES / "signal-good.json"), *AS_OF])
        self.assertEqual(result.returncode, 0)
        self.assertIn("a dated, linkable signal", result.stdout)
        self.assertIn("url: https://www.linkedin.com/jobs/view/4019283741", result.stdout)
        self.assertIn("date: 2026-10-04", result.stdout)
        self.assertIn("Next: /psp:psp", result.stdout)

    def test_intent_allowed_with_url_and_date(self):
        result = run(["--file", str(EXAMPLES / "signal-with-intent.json"), *AS_OF])
        self.assertEqual(result.returncode, 0)
        self.assertIn("a dated, linkable signal", result.stdout)

    def test_no_url_exits_1(self):
        result = run(["--file", str(EXAMPLES / "signal-no-url.json"), *AS_OF])
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing url", result.stdout)
        self.assertIn("\u2192", result.stdout)

    def test_no_date_exits_1(self):
        result = run(["--file", str(EXAMPLES / "signal-no-date.json"), *AS_OF])
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing date", result.stdout)

    def test_intent_only_is_banned(self):
        result = run(["--file", str(EXAMPLES / "signal-intent-only.json"), *AS_OF])
        self.assertEqual(result.returncode, 1)
        self.assertIn("intent score without a URL and a date", result.stdout)
        self.assertIn("intent without a link and a date", result.stdout)

    def test_firmographic_is_refused(self):
        result = run(["--file", str(EXAMPLES / "signal-firmographic.json"), *AS_OF])
        self.assertEqual(result.returncode, 1)
        self.assertIn("firmographic state", result.stdout)

    def test_stale_date_is_refused(self):
        result = score({**GOOD, "date": "2026-01-01"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("older than 90 days", result.stdout)

    def test_future_date_is_refused(self):
        result = score({**GOOD, "date": "2026-12-01"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("future", result.stdout)

    def test_bad_url_is_refused(self):
        result = score({**GOOD, "url": "linkedin.com/jobs/view/1"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("not a public http", result.stdout)

    def test_short_event_is_refused(self):
        result = score({**GOOD, "event": "hiring"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("under 3 words", result.stdout)

    def test_json_output(self):
        result = score(GOOD, "--json")
        self.assertEqual(result.returncode, 0)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["date"], "2026-10-04")
        self.assertEqual(payload["age_days"], 4)
        refused = json.loads(score({"event": GOOD["event"], "intent_score": 90}, "--json").stdout)
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["verdict"], "intent without a link and a date")
        self.assertIsNone(refused["url"])

    def test_bad_json_hides_input(self):
        bad = run(["--stdin"], stdin='{"event": "' + CELL)
        self.assertEqual(bad.returncode, 2)
        self.assertNotIn(CELL, bad.stdout + bad.stderr)
        self.assertIn("invalid JSON", bad.stderr)
        array = run(["--stdin"], stdin='["' + CELL + '"]')
        self.assertEqual(array.returncode, 2)
        self.assertNotIn(CELL, array.stdout + array.stderr)
        self.assertIn("JSON must be an object", array.stderr)

    def test_missing_file_exits_2(self):
        result = run(["--file", str(EXAMPLES / "nope.json")])
        self.assertEqual(result.returncode, 2)
        self.assertIn("file not found", result.stderr)


TYPED = {
    "job_posting": {
        "company": "Northwind",
        "type": "job_posting",
        "event": "Posted a Demand Gen Lead role asking for outbound experiments",
        "url": "https://careers.northwind.example/jobs/demand-gen-lead",
        "date": "2026-10-01",
        "role": "Demand Gen Lead",
        "quote": "own our outbound experiments from idea to readout",
    },
    "funding": {
        "type": "funding",
        "event": "Announced a seed round on its own news page",
        "url": "https://news.northwind.example/seed-round",
        "date": "2026-09-20",
        "round": "seed",
    },
    "new_in_role": {
        "type": "new_in_role",
        "event": "Announced Sam Rivera as the new Head of Revenue",
        "url": "https://news.northwind.example/sam-rivera",
        "date": "2026-09-25",
        "person": "Sam Rivera",
        "role": "Head of Revenue",
        "start_date": "2026-09-22",
    },
    "hiring_surge": {
        "type": "hiring_surge",
        "event": "Opened four sales roles in one week",
        "url": "https://careers.northwind.example/sales",
        "date": "2026-10-06",
        "department": "Sales",
        "count": 4,
        "window_days": 14,
        "postings": [
            {"url": "https://careers.northwind.example/sales/1", "date": "2026-09-28"},
            {"url": "https://careers.northwind.example/sales/2", "date": "2026-09-30"},
            {"url": "https://careers.northwind.example/sales/3", "date": "2026-10-02"},
            {"url": "https://careers.northwind.example/sales/4", "date": "2026-10-06"},
        ],
    },
    "pricing_change": {
        "type": "pricing_change",
        "event": "Changed its public pricing page to list a new Team plan",
        "url": "https://northwind.example/pricing",
        "date": "2026-09-30",
        "change": "changed",
        "compared_with": "https://archive.example/northwind.example/pricing/2026-08-30",
    },
    "technology": {
        "type": "technology",
        "event": "Loads a chat widget on its own pricing page",
        "url": "https://northwind.example/pricing",
        "date": "2026-10-03",
        "technology": "chat widget",
        "evidence": "script tag on the pricing page loads the widget from its own subdomain",
    },
    "customer_mention": {
        "type": "customer_mention",
        "event": "Published a case study naming Contoso as a customer",
        "url": "https://northwind.example/customers/contoso",
        "date": "2026-09-15",
        "customer": "Contoso",
    },
    "post": {
        "type": "post",
        "event": "Its CEO wrote about moving off manual lead routing",
        "url": "https://social.example/posts/9912",
        "date": "2026-10-05",
        "author": "Avery Chen, CEO",
        "quote": "we finally stopped routing leads by hand",
    },
}


class TypedSignals(unittest.TestCase):
    def test_every_type_passes_with_its_fields(self):
        for name, obj in TYPED.items():
            with self.subTest(type=name):
                result = score(obj)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn("a dated, linkable signal", result.stdout)
                self.assertIn(f"type: {name}", result.stdout)
                self.assertIn("Next: /psp:psp", result.stdout)

    def test_typed_examples_pass_and_fail_as_documented(self):
        good = run(["--file", str(EXAMPLES / "signal-typed-new-in-role.json"), *AS_OF])
        self.assertEqual(good.returncode, 0, good.stdout)
        surge = run(["--file", str(EXAMPLES / "signal-typed-hiring-surge.json"), *AS_OF])
        self.assertEqual(surge.returncode, 0, surge.stdout)
        bad = run(["--file", str(EXAMPLES / "signal-typed-missing-field.json"), *AS_OF])
        self.assertEqual(bad.returncode, 1)
        self.assertIn("missing start_date", bad.stdout)

    def test_missing_each_required_field_is_refused(self):
        required = {
            "job_posting": ["role", "quote"],
            "funding": ["round"],
            "new_in_role": ["person", "role", "start_date"],
            "hiring_surge": ["department", "count", "window_days", "postings"],
            "pricing_change": ["change"],
            "technology": ["technology", "evidence"],
            "customer_mention": ["customer"],
            "post": ["author", "quote"],
        }
        for name, fields in required.items():
            for field in fields:
                with self.subTest(type=name, field=field):
                    obj = {k: v for k, v in TYPED[name].items() if k != field}
                    result = score(obj)
                    self.assertEqual(result.returncode, 1, result.stdout)
                    self.assertIn(f"missing {field}", result.stdout)
                    self.assertIn("\u2192", result.stdout)

    def test_blank_field_counts_as_missing(self):
        result = score({**TYPED["funding"], "round": "   "})
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing round", result.stdout)

    def test_unknown_type_is_refused_and_lists_types(self):
        result = score({**GOOD, "type": "vibes"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("type is not one of", result.stdout)
        self.assertIn("hiring_surge", result.stdout)
        self.assertNotIn("vibes", result.stdout)

    def test_non_string_and_blank_type_are_refused(self):
        for bad in (7, "", "  ", ["post"]):
            with self.subTest(bad=bad):
                result = score({**GOOD, "type": bad})
                self.assertEqual(result.returncode, 1)
                self.assertIn("type is not one of", result.stdout)

    def test_null_type_behaves_as_untyped(self):
        result = score({**GOOD, "type": None})
        self.assertEqual(result.returncode, 0)

    def test_untyped_ignores_type_fields_and_max_age(self):
        result = score({**GOOD, "max_age_days": 5})
        self.assertEqual(result.returncode, 0)
        payload = json.loads(score(GOOD, "--json").stdout)
        self.assertNotIn("type", payload)
        self.assertNotIn("max_age_days", payload)
        self.assertNotIn("fields", payload)

    def test_typed_staleness_default_is_stricter_for_a_post(self):
        # 2026-09-20 is 18 days before AS_OF; a post defaults to 14 days.
        result = score({**TYPED["post"], "date": "2026-09-20"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("older than 14 days", result.stdout)
        self.assertIn("post signal", result.stdout)

    def test_staleness_default_is_settable(self):
        result = score({**TYPED["post"], "date": "2026-09-20", "max_age_days": 30})
        self.assertEqual(result.returncode, 0, result.stdout)
        tighter = score({**TYPED["funding"], "max_age_days": 10})
        self.assertEqual(tighter.returncode, 1)
        self.assertIn("older than 10 days", tighter.stdout)

    def test_invalid_max_age_days_is_refused(self):
        for bad in (0, -3, 400, "30", True, 2.5):
            with self.subTest(bad=bad):
                result = score({**TYPED["funding"], "max_age_days": bad})
                self.assertEqual(result.returncode, 1)
                self.assertIn("max_age_days", result.stdout)

    def test_json_output_for_typed_pass(self):
        payload = json.loads(score(TYPED["new_in_role"], "--json").stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["type"], "new_in_role")
        self.assertEqual(payload["max_age_days"], 60)
        self.assertEqual(payload["fields"]["person"], "Sam Rivera")

    def test_base_rules_still_apply_to_typed(self):
        result = score({k: v for k, v in TYPED["funding"].items() if k != "url"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing url", result.stdout)

    def test_new_in_role_start_date_must_be_iso_and_fresh(self):
        bad = score({**TYPED["new_in_role"], "start_date": "last month"})
        self.assertEqual(bad.returncode, 1)
        self.assertIn("start_date is not YYYY-MM-DD", bad.stdout)
        old = score({**TYPED["new_in_role"], "start_date": "2026-05-01"})
        self.assertEqual(old.returncode, 1)
        self.assertIn("start_date is older than 60 days", old.stdout)
        future = score({**TYPED["new_in_role"], "start_date": "2026-10-20"})
        self.assertEqual(future.returncode, 0, future.stdout)

    def test_hiring_surge_count_must_come_from_dated_postings(self):
        obj = TYPED["hiring_surge"]
        over = score({**obj, "count": 6})
        self.assertEqual(over.returncode, 1)
        self.assertIn("count is 6 but only 4 of the listed postings", over.stdout)
        small = score({**obj, "count": 2, "postings": obj["postings"][:2]})
        self.assertEqual(small.returncode, 1)
        self.assertIn("count is under 3", small.stdout)
        lowered = score({**obj, "count": 2, "postings": obj["postings"][:2], "min_count": 2, "date": "2026-09-30"})
        self.assertEqual(lowered.returncode, 0, lowered.stdout)

    def test_hiring_surge_postings_outside_window_do_not_count(self):
        obj = TYPED["hiring_surge"]
        postings = [dict(p) for p in obj["postings"]]
        postings[0]["date"] = "2026-08-01"
        result = score({**obj, "postings": postings})
        self.assertEqual(result.returncode, 1)
        self.assertIn("but only 3 of the listed postings", result.stdout)

    def test_hiring_surge_duplicate_urls_count_once(self):
        obj = TYPED["hiring_surge"]
        postings = [dict(obj["postings"][0]) for _ in range(4)]
        result = score({**obj, "postings": postings})
        self.assertEqual(result.returncode, 1)
        self.assertIn("but only 1 of the listed postings", result.stdout)

    def test_hiring_surge_bad_postings_are_refused(self):
        obj = TYPED["hiring_surge"]
        for bad in ("four", [], ["x"], [{"url": "nope", "date": "2026-10-01"}], [{"url": "https://a.example/1"}]):
            with self.subTest(bad=bad):
                result = score({**obj, "postings": bad})
                self.assertEqual(result.returncode, 1)
                self.assertIn("postings", result.stdout)

    def test_hiring_surge_count_and_window_must_be_whole_numbers(self):
        obj = TYPED["hiring_surge"]
        for field, bad in (("count", "4"), ("count", True), ("count", 0), ("window_days", 0), ("window_days", 1.5), ("window_days", 200)):
            with self.subTest(field=field, bad=bad):
                result = score({**obj, field: bad})
                self.assertEqual(result.returncode, 1)
                self.assertIn(field, result.stdout)

    def test_pricing_change_needs_comparison_and_known_change(self):
        obj = TYPED["pricing_change"]
        no_cmp = score({k: v for k, v in obj.items() if k != "compared_with"})
        self.assertEqual(no_cmp.returncode, 1)
        self.assertIn("missing compared_with", no_cmp.stdout)
        no_cmp_obj = {k: v for k, v in obj.items() if k != "compared_with"}
        published = score({**no_cmp_obj, "change": "published"})
        self.assertEqual(published.returncode, 0, published.stdout)
        odd = score({**obj, "change": "looks different"})
        self.assertEqual(odd.returncode, 1)
        self.assertIn("change is not one of", odd.stdout)

    def test_customer_must_not_be_the_prospect_itself(self):
        result = score({**TYPED["customer_mention"], "company": "Contoso"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("customer is the company itself", result.stdout)

    def test_short_quote_is_refused(self):
        for name in ("job_posting", "post"):
            with self.subTest(type=name):
                result = score({**TYPED[name], "quote": "hiring now"})
                self.assertEqual(result.returncode, 1)
                self.assertIn("quote is under 4 words", result.stdout)

    def test_typed_refusal_does_not_echo_values(self):
        result = score({**TYPED["post"], "quote": CELL, "author": ""})
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(CELL, result.stdout + result.stderr)
        result = score({**TYPED["funding"], "round": CELL, "type": CELL})
        self.assertNotIn(CELL, result.stdout + result.stderr)

    def test_typed_bad_json_still_hides_input(self):
        bad = run(["--stdin"], stdin='{"type": "post", "quote": "' + CELL)
        self.assertEqual(bad.returncode, 2)
        self.assertNotIn(CELL, bad.stdout + bad.stderr)

    def test_recipes_cover_every_type(self):
        text = (SKILL / "references" / "recipes.md").read_text(encoding="utf-8")
        for name in TYPED:
            self.assertIn(f"\n## {name}\n", text)
        self.assertLessEqual(text.count("\n"), 400)
        for banned in ("probability", "% of", "percent"):
            self.assertNotIn(banned, text.lower())
        self.assertNotIn("\u2014", text)

    def test_recipe_staleness_defaults_match_the_scorer(self):
        text = (SKILL / "references" / "recipes.md").read_text(encoding="utf-8")
        for name, obj in TYPED.items():
            section = text.split(f"\n## {name}\n", 1)[1].split("\n## ", 1)[0]
            line = [l for l in section.splitlines() if l.startswith("- **Staleness default:**")][0]
            days = int(line.split(":**", 1)[1].split()[0])
            with self.subTest(type=name):
                edge = (date(2026, 10, 8) - timedelta(days=days)).isoformat()
                over = (date(2026, 10, 8) - timedelta(days=days + 1)).isoformat()
                extra = {"start_date": edge} if name == "new_in_role" else {}
                if name == "hiring_surge":
                    extra = {"window_days": 90,
                             "postings": [dict(p, date=edge) for p in obj["postings"]]}
                self.assertEqual(score({**obj, "date": edge, **extra}).returncode, 0)
                extra = {"start_date": over} if name == "new_in_role" else {}
                if name == "hiring_surge":
                    extra = {"window_days": 90,
                             "postings": [dict(p, date=over) for p in obj["postings"]]}
                self.assertEqual(score({**obj, "date": over, **extra}).returncode, 1)

    def test_skill_links_recipes_one_level_deep(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("references/recipes.md", text)


class PluginLayout(unittest.TestCase):
    def test_skill_name_matches_directory(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\n"))
        front = text.split("---\n")[1]
        fields = dict(line.split(": ", 1) for line in front.strip().splitlines() if ": " in line)
        self.assertEqual(fields["name"].strip().strip('"'), "signal-with-a-link")
        self.assertEqual(SKILL.name, "signal-with-a-link")

    def test_banned_line_is_public(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("no intent score without a url and a date", text.lower())
        self.assertNotIn("treg", text.lower())

    def test_readme_never_names_treg(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8").lower()
        self.assertNotIn("treg", readme)

    def test_license_is_mit(self):
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", text)


if __name__ == "__main__":
    unittest.main()
