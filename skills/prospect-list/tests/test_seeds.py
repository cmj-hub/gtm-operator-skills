#!/usr/bin/env python3
"""score_seeds.py checks a seeds-to-companies sweep: seeds, a held-out recall
check, lanes that run dry, and evidence on every kept company."""

import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "who-to-contact"
EXAMPLES = SKILL / "examples"
CANARY = "super-secret-canary"
NEXT_FIX = "Next: fix the lines above and run this again."


def run(args, stdin=None):
    return subprocess.run(
        [sys.executable, str(SKILL / "scripts" / "score_seeds.py"), *args],
        input=stdin, capture_output=True, text=True, timeout=20,
    )


def score(obj, *extra):
    return run(["--stdin", *extra], stdin=json.dumps(obj))


def result(obj):
    return json.loads(score(obj, "--json").stdout)


def yes(domain, lanes):
    return {
        "domain": domain, "lanes": lanes, "fit": "yes",
        "evidence": {"url": f"https://{domain}/about",
                     "quote": "We run outbound for small software teams"},
    }


def good():
    names = ["alpha", "beta", "gamma", "delta", "epsilon"]
    seeds = [{"domain": f"{n}-co.example", "why": f"{n} runs outbound with a small team"} for n in names]
    candidates = [yes(f"{n}-co.example", ["lane-title"]) for n in ("alpha", "beta", "gamma")]
    candidates += [yes("holdout-one.example", ["lane-tools"]), yes("holdout-two.example", ["lane-jobs"])]
    candidates += [yes(f"extra{i}.example", ["lane-tools"]) for i in range(8)]
    candidates += [{"domain": "nope.example", "lanes": ["lane-jobs"], "fit": "no"},
                   {"domain": "maybe.example", "lanes": ["lane-jobs"], "fit": "unsure"}]
    seeds += [{"domain": "holdout-one.example", "why": "sells to the same buyer with the same motion"},
              {"domain": "holdout-two.example", "why": "same stage and same sales motion"}]
    return {
        "seeds": seeds,
        "holdout": ["holdout-one.example", "holdout-two.example"],
        "exclude": ["customer.example", "rival.example"],
        "lanes": [
            {"name": "lane-title", "searched": "companies describing themselves like the seeds",
             "inputs": ["alpha-co.example", "beta-co.example"], "rows": 40, "new_rows": 40},
            {"name": "lane-tools", "searched": "companies using the same tool stack",
             "inputs": ["gamma-co.example", "delta-co.example"], "rows": 30, "new_rows": 12},
            {"name": "lane-jobs", "searched": "companies hiring the same role",
             "inputs": ["epsilon-co.example"], "rows": 25, "new_rows": 2},
        ],
        "candidates": candidates,
    }


def reasons(obj):
    return result(obj)["reasons"]


def has(obj, text):
    return any(text in r for r in reasons(obj))


class Pass(unittest.TestCase):
    def test_good_sweep_passes(self):
        r = score(good())
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("a qualified company list", r.stdout)
        self.assertIn("kept: 13 companies", r.stdout)
        self.assertIn("recall: 2/2", r.stdout)
        self.assertIn("dry:", r.stdout)

    def test_pass_next_points_to_qualify_and_who_to_contact(self):
        last = score(good()).stdout.strip().splitlines()[-1]
        self.assertTrue(last.startswith("Next: "))
        self.assertIn("qualify-before-enrich", last)
        self.assertIn("who-to-contact", last)

    def test_json_pass(self):
        p = result(good())
        self.assertTrue(p["ok"])
        self.assertEqual(p["kept"], 13)
        self.assertEqual(p["recall"], {"found": 2, "total": 2, "missed": []})
        self.assertTrue(p["dry"]["ok"])
        self.assertAlmostEqual(p["dry"]["share"], 0.08)
        self.assertEqual(p["reasons"], [])

    def test_unsure_and_no_rows_are_not_kept(self):
        self.assertEqual(result(good())["kept"], 13)


class Seeds(unittest.TestCase):
    def test_too_few_seeds(self):
        d = good()
        d["seeds"] = d["seeds"][:4]
        d["holdout"] = ["alpha-co.example", "beta-co.example"]
        self.assertTrue(has(d, "only 4 seeds"))

    def test_seed_floor_is_settable(self):
        d = good()
        d["seeds"] = d["seeds"][:4]
        d["holdout"] = ["alpha-co.example", "beta-co.example"]
        d["min_seeds"] = 4
        self.assertFalse(has(d, "seeds"))

    def test_seed_needs_a_reason(self):
        d = good()
        d["seeds"][0]["why"] = ""
        self.assertTrue(has(d, "alpha-co.example has no reason"))

    def test_duplicate_seed(self):
        d = good()
        d["seeds"].append(dict(d["seeds"][0]))
        self.assertTrue(has(d, "duplicate seed"))

    def test_bad_seed_domain(self):
        d = good()
        d["seeds"][0]["domain"] = "not a domain"
        self.assertTrue(has(d, "is not a domain"))


class Holdout(unittest.TestCase):
    def test_no_holdout_refused(self):
        d = good()
        d["holdout"] = []
        self.assertTrue(has(d, "no holdout"))
        del d["holdout"]
        self.assertTrue(has(d, "no holdout"))

    def test_one_holdout_refused(self):
        d = good()
        d["holdout"] = ["holdout-one.example"]
        self.assertTrue(has(d, "only 1 holdout"))

    def test_holdout_must_be_a_seed(self):
        d = good()
        d["holdout"] = ["holdout-one.example", "stranger.example"]
        self.assertTrue(has(d, "stranger.example is held out but is not a seed"))

    def test_holdout_as_lane_input_refused(self):
        d = good()
        d["lanes"][0]["inputs"].append("https://www.Holdout-One.example/")
        self.assertTrue(has(d, "holdout-one.example is a search input in lane lane-title"))

    def test_holdout_named_inside_an_input_phrase(self):
        d = good()
        d["lanes"][1]["inputs"] = ["lookalikes of holdout-two.example"]
        self.assertTrue(has(d, "holdout-two.example is a search input in lane lane-tools"))

    def test_every_seed_held_out(self):
        d = good()
        d["holdout"] = [s["domain"] for s in d["seeds"]]
        self.assertTrue(has(d, "no seed is left as a search input"))


class Recall(unittest.TestCase):
    def test_missed_holdout_is_refused_and_named(self):
        d = good()
        d["candidates"] = [c for c in d["candidates"] if c["domain"] != "holdout-two.example"]
        r = score(d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("holdout-two.example was not found", r.stdout)
        self.assertIn("widen the lanes or loosen the filter", r.stdout)
        p = result(d)
        self.assertEqual(p["recall"]["missed"], ["holdout-two.example"])
        self.assertEqual(p["recall"]["found"], 1)
        self.assertEqual(p["verdict"], "a sweep that is too narrow")

    def test_holdout_judged_no_counts_as_missed(self):
        d = good()
        for c in d["candidates"]:
            if c["domain"] == "holdout-one.example":
                c.update(fit="no")
                c.pop("evidence")
        self.assertTrue(has(d, "holdout-one.example was judged no"))

    def test_holdout_judged_unsure_counts_as_missed(self):
        d = good()
        for c in d["candidates"]:
            if c["domain"] == "holdout-one.example":
                c.update(fit="unsure")
                c.pop("evidence")
        self.assertTrue(has(d, "holdout-one.example was judged unsure"))


class Candidates(unittest.TestCase):
    def test_kept_row_needs_evidence(self):
        d = good()
        d["candidates"][5].pop("evidence")
        self.assertTrue(has(d, "has no evidence"))

    def test_evidence_needs_url_and_words(self):
        d = good()
        d["candidates"][5]["evidence"] = {"url": "extra0.example/about", "quote": "We run outbound for teams"}
        self.assertTrue(has(d, "evidence url is not a web address"))
        d = good()
        d["candidates"][5]["evidence"] = {"url": "https://extra0.example", "quote": "outbound"}
        self.assertTrue(has(d, "evidence has no quote"))
        d = good()
        d["candidates"][5]["evidence"] = {"quote": "We run outbound for teams"}
        self.assertTrue(has(d, "evidence url is not a web address"))

    def test_unsure_counted_as_kept(self):
        d = good()
        d["candidates"][-1]["kept"] = True
        self.assertTrue(has(d, "maybe.example is unsure but counted as kept"))

    def test_yes_marked_not_kept(self):
        d = good()
        d["candidates"][5]["kept"] = False
        self.assertTrue(has(d, "is a yes but not counted as kept"))

    def test_duplicate_domains(self):
        d = good()
        dup = copy.deepcopy(d["candidates"][6])
        dup["domain"] = "https://WWW." + dup["domain"]
        d["candidates"].append(dup)
        self.assertTrue(has(d, "duplicate domain extra1.example"))

    def test_kept_domain_on_exclude(self):
        d = good()
        d["exclude"].append("extra2.example")
        self.assertTrue(has(d, "extra2.example is on exclude"))

    def test_excluded_row_judged_no_is_fine(self):
        d = good()
        d["exclude"].append("nope.example")
        self.assertFalse(has(d, "nope.example"))

    def test_fit_must_be_a_known_word(self):
        d = good()
        d["candidates"][-1]["fit"] = "probably"
        self.assertTrue(has(d, "fit is not yes, no or unsure"))

    def test_candidate_must_name_a_known_lane(self):
        d = good()
        d["candidates"][5]["lanes"] = ["lane-ghost"]
        self.assertTrue(has(d, "names lane lane-ghost"))
        d["candidates"][5]["lanes"] = []
        self.assertTrue(has(d, "names no lane"))

    def test_no_candidates(self):
        d = good()
        d["candidates"] = []
        self.assertTrue(has(d, "no candidates"))


class Lanes(unittest.TestCase):
    def test_needs_several_lanes(self):
        d = good()
        d["lanes"] = d["lanes"][:2]
        for c in d["candidates"]:
            c["lanes"] = ["lane-title"]
        self.assertTrue(has(d, "only 2 lanes"))

    def test_lane_floor_is_settable(self):
        d = good()
        d["lanes"] = d["lanes"][:2]
        d["lanes"][1]["new_rows"] = 1
        for c in d["candidates"]:
            c["lanes"] = ["lane-title"]
        d["min_lanes"] = 2
        self.assertFalse(has(d, "lanes"))

    def test_lane_with_no_rows_proves_nothing(self):
        d = good()
        d["lanes"][2]["rows"] = 0
        d["lanes"][2]["new_rows"] = 0
        self.assertTrue(has(d, "lane lane-jobs returned no rows"))

    def test_new_rows_cannot_exceed_rows(self):
        d = good()
        d["lanes"][1]["new_rows"] = 31
        self.assertTrue(has(d, "lane lane-tools reports more new rows than rows"))

    def test_lane_needs_inputs_and_description(self):
        d = good()
        d["lanes"][0]["inputs"] = []
        d["lanes"][0]["searched"] = ""
        self.assertTrue(has(d, "lane lane-title has no inputs"))
        self.assertTrue(has(d, "lane lane-title says nothing about what was searched"))

    def test_duplicate_lane_name(self):
        d = good()
        d["lanes"][1]["name"] = "lane-title"
        self.assertTrue(has(d, "duplicate lane name"))


class Dry(unittest.TestCase):
    def wet(self):
        d = good()
        d["lanes"][2]["new_rows"] = 10
        return d

    def test_wet_last_lane_means_keep_sweeping(self):
        r = score(self.wet())
        self.assertEqual(r.returncode, 1)
        self.assertIn("keep sweeping", r.stdout)
        self.assertIn("lane lane-jobs added 40% new rows", r.stdout)
        self.assertNotIn("a qualified company list", r.stdout)
        p = result(self.wet())
        self.assertEqual(p["verdict"], "keep sweeping")
        self.assertFalse(p["dry"]["ok"])
        self.assertIn("another lane", p["next"])

    def test_share_equal_to_the_limit_is_not_dry(self):
        d = good()
        d["lanes"][2].update(rows=20, new_rows=2)
        self.assertTrue(has(d, "keep sweeping"))

    def test_limit_is_settable(self):
        d = self.wet()
        d["dry_share"] = 0.5
        self.assertEqual(score(d).returncode, 0)

    def test_dry_judged_on_the_last_lane_in_order(self):
        d = good()
        d["lanes"][0]["new_rows"] = 40
        d["lanes"][1]["new_rows"] = 29
        self.assertFalse(has(d, "keep sweeping"))

    def test_other_refusals_win_over_keep_sweeping(self):
        d = self.wet()
        d["holdout"] = []
        self.assertEqual(result(d)["verdict"], "a sweep that is not ready")


class BadInput(unittest.TestCase):
    def test_bad_json_hides_input(self):
        r = run(["--stdin"], stdin='{"seeds": "' + CANARY)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn(CANARY, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("invalid JSON", r.stderr)

    def test_array_hides_input(self):
        r = run(["--stdin"], stdin='["' + CANARY + '"]')
        self.assertEqual(r.returncode, 2)
        self.assertNotIn(CANARY, r.stdout + r.stderr)

    def test_wrong_types_hide_input(self):
        cases = [
            {"seeds": CANARY},
            {"seeds": [CANARY]},
            {"holdout": [{"x": CANARY}]},
            {"lanes": [CANARY]},
            {"candidates": {"x": CANARY}},
            {"exclude": CANARY},
            {"lanes": [{"name": "a", "rows": CANARY, "new_rows": 1}]},
            {"min_seeds": CANARY},
            {"dry_share": CANARY},
            {"dry_share": 0},
            {"candidates": [{"domain": "a.example", "kept": CANARY}]},
        ]
        for case in cases:
            with self.subTest(case=str(case)[:30]):
                r = score(case)
                self.assertEqual(r.returncode, 2)
                self.assertNotIn(CANARY, r.stdout + r.stderr)
                self.assertNotIn("Traceback", r.stderr)

    def test_non_utf8_hides_input(self):
        r = subprocess.run(
            [sys.executable, str(SKILL / "scripts" / "score_seeds.py"), "--stdin"],
            input=b"\xff\xfe" + CANARY.encode(), capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn(CANARY.encode(), r.stdout + r.stderr)

    def test_missing_file_and_no_source(self):
        self.assertEqual(run(["--file", str(EXAMPLES / "nope.json")]).returncode, 2)
        self.assertEqual(run([]).returncode, 2)
        both = run(["--stdin", "--file", str(EXAMPLES / "seeds-good.json")], stdin="{}")
        self.assertEqual(both.returncode, 2)


class Convention(unittest.TestCase):
    def test_refusal_lines_say_what_to_change(self):
        d = good()
        d["holdout"] = []
        d["seeds"] = d["seeds"][:2]
        lines = score(d).stdout.strip().splitlines()
        self.assertGreater(len(lines), 3)
        for line in lines[1:-1]:
            self.assertRegex(line, r"^- .+ → .+")
        self.assertEqual(lines[-1], NEXT_FIX)

    def test_json_fixes_parallel_to_reasons(self):
        d = good()
        d["holdout"] = []
        p = result(d)
        self.assertEqual(len(p["fixes"]), len(p["reasons"]))
        self.assertTrue(all(p["fixes"]))

    def test_help_shows_example(self):
        self.assertIn("examples/seeds-good.json", run(["--help"]).stdout)

    def test_no_em_dash_in_output(self):
        self.assertNotIn("—", score(good()).stdout)


class Examples(unittest.TestCase):
    def test_good_example_passes(self):
        r = run(["--file", str(EXAMPLES / "seeds-good.json")])
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("a qualified company list", r.stdout)

    def test_missed_holdout_example_refused(self):
        r = run(["--file", str(EXAMPLES / "seeds-missed.json")])
        self.assertEqual(r.returncode, 1)
        self.assertIn("was not found", r.stdout)

    def test_examples_use_reserved_domains_only(self):
        for name in ("seeds-good.json", "seeds-missed.json"):
            text = (EXAMPLES / name).read_text(encoding="utf-8")
            data = json.loads(text)
            self.assertIsInstance(data, dict)
            import re
            for host in re.findall(r"(?:https?://)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)", text):
                self.assertTrue(host.endswith(".example"), (name, host))


class SkillWiring(unittest.TestCase):
    def test_skill_routes_the_mode(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("modes/seeds.md", text)
        self.assertIn("score_seeds.py", text)
        self.assertIn("seeds", text.split("argument-hint:")[1].splitlines()[0])
        self.assertTrue((SKILL / "modes" / "seeds.md").is_file())


if __name__ == "__main__":
    unittest.main()
