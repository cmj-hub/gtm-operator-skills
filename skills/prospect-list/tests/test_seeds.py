#!/usr/bin/env python3
"""score_seeds.py checks a seeds-to-companies sweep: seeds, a held-out recall
check, lanes that run dry, and evidence on every kept company."""

import copy
import json
import time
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


def yes(domain, lanes=None):
    return {
        "domain": domain, "fit": "yes",
        "evidence": {"url": f"https://{domain}/about",
                     "quote": "We run outbound for small software teams"},
    }


EXTRAS = [f"extra{i}.example" for i in range(8)]


def good():
    names = ["alpha", "beta", "gamma", "delta", "epsilon"]
    seeds = [{"domain": f"{n}-co.example", "why": f"{n} runs outbound with a small team"} for n in names]
    seeds += [{"domain": "holdout-one.example", "name": "Holdout One", "why": "sells to the same buyer with the same motion"},
              {"domain": "holdout-two.example", "name": "Second Holdout", "why": "same stage and same sales motion"}]
    candidates = [yes(f"{n}-co.example") for n in ("alpha", "beta", "gamma")]
    candidates += [yes("holdout-one.example"), yes("holdout-two.example")]
    candidates += [yes(e) for e in EXTRAS]
    candidates += [{"domain": "nope.example", "fit": "no"}, {"domain": "late.example", "fit": "no"},
                   {"domain": "maybe.example", "fit": "unsure"}]
    return {
        "seeds": seeds,
        "holdout": ["holdout-one.example", "holdout-two.example"],
        "exclude": ["customer.example", "rival.example"],
        "lanes": [
            {"name": "lane-title", "searched": "companies describing themselves like the seeds",
             "inputs": ["alpha-co.example", "beta-co.example"],
             "found": ["alpha-co.example", "beta-co.example", "holdout-one.example", *EXTRAS[:6], "nope.example"]},
            {"name": "lane-tools", "searched": "companies using the same tool stack",
             "inputs": ["gamma-co.example", "delta-co.example"],
             "found": ["gamma-co.example", "holdout-two.example", "extra6.example", "extra7.example",
                       "maybe.example", *EXTRAS[:5]]},
            {"name": "lane-jobs", "searched": "companies hiring the same role",
             "inputs": ["epsilon-co.example"],
             "found": [*EXTRAS, "alpha-co.example", "beta-co.example", "gamma-co.example",
                       "holdout-one.example", "late.example"]},
        ],
        "candidates": candidates,
    }


def drop(d, domain):
    """Remove a company from every lane and from the candidates."""
    for lane in d["lanes"]:
        lane["found"] = [f for f in lane["found"] if f != domain]
    d["candidates"] = [c for c in d["candidates"] if c["domain"] != domain]


def reasons(obj):
    return result(obj)["reasons"]


def has(obj, text):
    return any(text in r for r in reasons(obj))


class Pass(unittest.TestCase):
    def test_good_sweep_passes(self):
        r = score(good())
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("a qualified company list", r.stdout)
        self.assertIn("kept: 8 companies (5 seeds or excluded companies found again, not kept)", r.stdout)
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
        self.assertEqual(p["kept"], 8)
        self.assertEqual(p["known"], 5)
        self.assertEqual(p["recall"], {"found": 2, "total": 2, "missed": []})
        self.assertTrue(p["dry"]["ok"])
        self.assertAlmostEqual(p["dry"]["share"], 0.0769)
        self.assertEqual([(l["rows"], l["new_rows"]) for l in p["lanes"]], [(10, 10), (10, 5), (13, 1)])
        self.assertEqual(p["reasons"], [])

    def test_unsure_and_no_rows_are_not_kept(self):
        self.assertEqual(result(good())["kept"], 8)

    def test_pass_says_what_it_cannot_show(self):
        self.assertIn("cannot show no market segment was missed", score(good()).stdout)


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
        self.assertTrue(has(d, "held-out seed holdout-one.example is in the search of lane lane-title"))

    def test_holdout_named_inside_an_input_phrase(self):
        d = good()
        d["lanes"][1]["inputs"] = ["lookalikes of holdout-two.example"]
        self.assertTrue(has(d, "held-out seed holdout-two.example is in the search of lane lane-tools"))

    def test_holdout_in_searched_text(self):
        d = good()
        d["lanes"][0]["searched"] = "companies like https://holdout-two.example and its peers"
        self.assertTrue(has(d, "held-out seed holdout-two.example is in the search of lane lane-title"))

    def test_holdout_parent_or_subdomain_in_search(self):
        d = good()
        d["lanes"][1]["inputs"] = ["app.holdout-one.example"]
        self.assertTrue(has(d, "held-out seed holdout-one.example is in the search"))
        d = good()
        for seed in d["seeds"]:
            if seed["domain"] == "holdout-two.example":
                seed["domain"] = "app.holdout-two.example"
        d["holdout"][1] = "app.holdout-two.example"
        d["lanes"][1]["inputs"] = ["holdout-two.example"]
        self.assertTrue(has(d, "held-out seed app.holdout-two.example is in the search"))

    def test_holdout_name_in_search(self):
        d = good()
        d["lanes"][2]["inputs"] = ["companies like Holdout-One"]
        self.assertTrue(has(d, "held-out seed holdout-one.example is in the search of lane lane-jobs"))

    def test_two_holdouts_of_one_company_refused(self):
        d = good()
        d["seeds"] += [{"domain": "a.holdco.example", "why": "same buyer and same motion"},
                       {"domain": "b.holdco.example", "why": "same buyer and same motion"}]
        d["holdout"] = ["a.holdco.example", "b.holdco.example"]
        self.assertTrue(has(d, "b.holdco.example is the same company as another holdout"))

    def test_sibling_host_of_a_holdout_leaks(self):
        d = good()
        for seed in d["seeds"]:
            if seed["domain"] == "holdout-two.example":
                seed["domain"] = "app.holdout-two.example"
        d["holdout"][1] = "app.holdout-two.example"
        d["lanes"][1]["inputs"] = ["sales.holdout-two.example"]
        self.assertTrue(has(d, "held-out seed app.holdout-two.example is in the search"))

    def test_joined_and_short_names_leak(self):
        d = good()
        d["lanes"][0]["inputs"] = ["companies like HoldoutOne"]
        self.assertTrue(has(d, "held-out seed holdout-one.example is in the search"))
        d = good()
        d["seeds"][-1]["name"] = "AX"
        d["lanes"][2]["inputs"] = ["companies like AX"]
        self.assertTrue(has(d, "held-out seed holdout-two.example is in the search"))
        d["lanes"][2]["inputs"] = ["companies like Axiom"]
        self.assertFalse(has(d, "is in the search"))

    def test_name_without_its_legal_suffix_leaks(self):
        d = good()
        d["seeds"][-2]["name"] = "Northwind Billing Inc."
        d["lanes"][0]["inputs"].append("companies like Northwind Billing")
        self.assertTrue(has(d, "held-out seed holdout-one.example is in the search"))
        d = good()
        d["seeds"][-2]["name"] = "Northwind Incorporated"
        d["lanes"][0]["inputs"].append("companies like Northwind Inc.")
        self.assertTrue(has(d, "held-out seed holdout-one.example is in the search"))
        d = good()
        d["seeds"][-2]["name"] = "Northwind Billing Inc."
        d["lanes"][0]["inputs"].append("companies like Northwind Billingworks")
        self.assertFalse(has(d, "is in the search"))

    def test_aliases_are_checked(self):
        d = good()
        d["seeds"][-1]["aliases"] = ["Tidal Clinics"]
        d["lanes"][2]["inputs"] = ["tidal-clinics lookalikes"]
        self.assertTrue(has(d, "held-out seed holdout-two.example is in the search"))

    def test_unicode_equivalent_holdout_names_and_aliases_leak(self):
        spellings = (
            ("Caf\u00e9 Noir", "Cafe\u0301 Noir"),
            ("Cafe\u0301 Noir", "Caf\u00e9 Noir"),
            ("Cafe Noir", "\uff23\uff41\uff46\uff45 \uff2e\uff4f\uff49\uff52"),
            ("\uff23\uff41\uff46\uff45 \uff2e\uff4f\uff49\uff52", "Cafe Noir"),
            ("Stra\u00dfe Noir", "STRASSE NOIR"),
            ("STRASSE NOIR", "Stra\u00dfe Noir"),
        )
        for held_name, searched_name in spellings:
            for seed_field in ("name", "aliases"):
                for lane_field in ("searched", "inputs"):
                    with self.subTest(held_name=held_name, searched_name=searched_name,
                                      seed_field=seed_field, lane_field=lane_field):
                        d = good()
                        d["seeds"][-1][seed_field] = [held_name] if seed_field == "aliases" else held_name
                        query = f"companies like {searched_name}"
                        d["lanes"][0][lane_field] = [query] if lane_field == "inputs" else query
                        r = score(d)
                        self.assertEqual(r.returncode, 1, r.stdout)
                        self.assertIn("held-out seed holdout-two.example is in the search of lane lane-title", r.stdout)

    def test_unicode_holdout_name_does_not_flag_unrelated_text(self):
        for name in ("Caf\u00e9 Noir", "Cafe\u0301 Noir", "\uff23\uff41\uff46\uff45 \uff2e\uff4f\uff49\uff52", "Stra\u00dfe Noir"):
            for seed_field in ("name", "aliases"):
                with self.subTest(name=name, seed_field=seed_field):
                    d = good()
                    d["seeds"][-1][seed_field] = [name] if seed_field == "aliases" else name
                    r = score(d)
                    self.assertEqual(r.returncode, 0, r.stdout)
                    self.assertNotIn("is in the search", r.stdout)

    def test_holdout_needs_a_name(self):
        for blank in (None, "", "  "):
            d = good()
            if blank is None:
                del d["seeds"][-1]["name"]
            else:
                d["seeds"][-1]["name"] = blank
            self.assertTrue(has(d, "held-out seed holdout-two.example has no name"), repr(blank))

    def test_url_encoded_holdout_leaks(self):
        d = good()
        d["lanes"][0]["searched"] = "https://search.example/search?q=holdout-two%2Eexample"
        self.assertTrue(has(d, "held-out seed holdout-two.example is in the search"))
        d = good()
        d["lanes"][1]["inputs"] = ["https://holdout%2Dtwo.example/about"]
        self.assertTrue(has(d, "held-out seed holdout-two.example is in the search"))
        d = good()
        d["lanes"][1]["inputs"] = ["q=Second%20Holdout"]
        self.assertTrue(has(d, "held-out seed holdout-two.example is in the search"))

    def test_name_match_needs_whole_words(self):
        d = good()
        d["seeds"][-1]["name"] = "Acme Health"
        d["lanes"][0]["inputs"].append("companies like Acme Healthcare")
        self.assertFalse(has(d, "is in the search"))
        d["lanes"][0]["inputs"].append("companies like AcmeHealth")
        self.assertTrue(has(d, "held-out seed holdout-two.example is in the search"))

    def test_underscore_name_is_caught(self):
        d = good()
        d["seeds"][-1]["name"] = "Acme_Health"
        d["lanes"][0]["inputs"].append("companies like Acme_Health")
        self.assertTrue(has(d, "held-out seed holdout-two.example is in the search"))
        d = good()
        d["seeds"][-1]["name"] = "Acme Health"
        d["lanes"][0]["inputs"].append("acme_health lookalikes")
        self.assertTrue(has(d, "held-out seed holdout-two.example is in the search"))

    def test_spaced_short_name_caught_joined(self):
        d = good()
        d["seeds"][-1]["name"] = "A X"
        d["lanes"][2]["inputs"] = ["companies like AX"]
        self.assertTrue(has(d, "held-out seed holdout-two.example is in the search"))

    def test_bad_domains_are_named_by_position_not_echoed(self):
        d = good()
        d["seeds"].append({"domain": "secret canary text", "why": "same buyer and same motion"})
        d["candidates"].append({"domain": "other canary text", "fit": "no"})
        d["holdout"].append("third canary text")
        out = json.dumps(result(d))
        self.assertNotIn("canary", out)
        self.assertIn("seed number 8 domain is not a domain", out)

    def test_search_operators_around_a_host_leak(self):
        for query in ("site:*.holdout-one.example", "-holdout-one.example", "https://holdout-one\u3002example",
                      "holdout-one\uff0eexample"):
            for field in ("inputs", "searched"):
                d = good()
                d["seeds"][-2]["name"] = "Northwind Billing"
                if field == "inputs":
                    d["lanes"][0]["inputs"].append(query)
                else:
                    d["lanes"][0]["searched"] += " " + query
                self.assertTrue(has(d, "held-out seed holdout-one.example is in the search"), (query, field))

    def test_unicode_spelling_of_a_holdout_leaks(self):
        d = json.loads(json.dumps(good()).replace("holdout-one.example", "xn--bcher-kva.de"))
        for seed in d["seeds"]:
            if seed["domain"] == "xn--bcher-kva.de":
                seed["name"] = "Northwind Books"
        self.assertEqual(result(d)["recall"]["missed"], [])
        d["lanes"][0]["inputs"].append("companies like https://b\u00fccher.de/about")
        self.assertTrue(has(d, "held-out seed xn--bcher-kva.de is in the search"))

    def test_unicode_domain_field_is_the_same_company(self):
        d = good()
        d["exclude"].append("b\u00fccher.de")
        d["candidates"].append(yes("xn--bcher-kva.de"))
        d["lanes"][0]["found"].append("xn--bcher-kva.de")
        self.assertEqual(result(d)["kept"], 8)

    def test_sharp_s_keeps_its_own_spelling(self):
        # browsers read fa\u00df.example as xn--fa-hia.example, a different company from fass.example
        d = json.loads(json.dumps(good()).replace("extra0.example", "xn--fa-hia.example"))
        d["exclude"].append("fa\u00df.example")
        self.assertEqual(result(d)["kept"], 7)

        d = json.loads(json.dumps(good()).replace("holdout-one.example", "fa\u00df.example"))
        d["seeds"][-2]["name"] = "Northwind Books"
        self.assertEqual(result(d)["recall"]["missed"], [])
        d["lanes"][0]["inputs"].append("companies like https://xn--fa-hia.example/about")
        self.assertTrue(has(d, "held-out seed xn--fa-hia.example is in the search"))

        d = good()
        d["candidates"] += [yes("fa\u00df.example"), yes("fass.example")]
        d["lanes"][0]["found"] += ["fa\u00df.example", "fass.example"]
        self.assertFalse(has(d, "duplicate company"))

    def test_wildcard_country_suffix_is_not_merged(self):
        d = good()
        d["candidates"] += [yes("oak.hants.sch.uk"), yes("elm.hants.sch.uk")]
        d["lanes"][0]["found"] += ["oak.hants.sch.uk", "elm.hants.sch.uk"]
        self.assertFalse(has(d, "duplicate company"))
        self.assertTrue(has(d, "cannot tell which company"))

    def test_declaration_cannot_split_a_company_from_its_parent(self):
        d = good()
        d["company_domains"] = ["app.holdout-one.example"]
        d["seeds"][-2]["name"] = "Northwind Ledger"
        d["lanes"][0]["inputs"].append("https://app.holdout-one.example/about")
        self.assertTrue(has(d, "company_domains entry number 1 sits under holdout-one.example"))
        self.assertTrue(has(d, "held-out seed holdout-one.example is in the search"))

        d = good()
        d["company_domains"] = ["app.existing-customer.example"]
        d["lanes"][0]["found"].append("app.existing-customer.example")
        d["candidates"].append(yes("app.existing-customer.example"))
        self.assertTrue(has(d, "company_domains entry number 1 is already part of existing-customer.example"))

    def test_declaration_under_a_named_host_is_refused(self):
        d = good()
        d["company_domains"] = ["app.customer.de"]
        d["exclude"].append("customer.de")
        d["lanes"][0]["found"].append("app.customer.de")
        d["candidates"].append(yes("app.customer.de"))
        self.assertTrue(has(d, "company_domains entry number 1 sits under customer.de"))

        d = json.loads(json.dumps(good()).replace("holdout-two.example", "held.de"))
        d["company_domains"] = ["app.held.de"]
        d["lanes"][0]["inputs"].append("https://app.held.de/about")
        self.assertTrue(has(d, "company_domains entry number 1 sits under held.de"))
        self.assertFalse(result(d)["ok"])  # app.held.de stays unreadable, so the run is refused

    def test_common_word_name_can_opt_out_of_name_matching(self):
        d = good()
        d["seeds"][-1]["name"] = "Remote"
        d["lanes"][0]["searched"] = "companies hiring remote software engineers"
        self.assertTrue(has(d, "held-out seed holdout-two.example is in the search"))
        d["seeds"][-1]["generic_name"] = True
        p = result(d)
        self.assertTrue(p["ok"], p["reasons"])
        self.assertEqual(p["name_check_off"], ["holdout-two.example"])
        r = score(d)
        self.assertIn("name check off by choice", r.stdout)
        d["lanes"][0]["inputs"].append("https://holdout-two.example/about")
        self.assertTrue(has(d, "held-out seed holdout-two.example is in the search"))  # hosts still checked

    def test_overlapping_company_domains_refused(self):
        d = good()
        d["company_domains"] = ["holdout-one.example", "app.holdout-one.example"]
        self.assertTrue(has(d, "company_domains entry number 2 sits under another entry"))

    def test_long_name_is_bad_input_and_fast(self):
        d = good()
        d["seeds"][-1]["name"] = "a" * 40000
        d["lanes"][0]["inputs"].append(" ".join("a" * 16000))
        start = time.monotonic()
        r = run(["--stdin"], stdin=json.dumps(d))
        self.assertEqual(r.returncode, 2)
        self.assertLess(time.monotonic() - start, 3)
        self.assertNotIn("aaaa", r.stdout + r.stderr)

    def test_search_source_hosts_do_not_need_a_declared_company(self):
        for source in ("site:boards.greenhouse.io software sales", "site:jobs.lever.co software sales"):
            d = good()
            d["lanes"][0]["inputs"].append(source)
            p = result(d)
            self.assertTrue(p["ok"], (source, p["reasons"]))

    def test_any_subdomain_of_a_holdout_in_search_text_leaks(self):
        d = json.loads(json.dumps(good()).replace("holdout-two.example", "held.de"))
        d["lanes"][0]["inputs"].append("site:app.held.de pricing")
        self.assertTrue(has(d, "held-out seed held.de is in the search"))
        self.assertFalse(has(d, "cannot tell which company"))

    def test_parent_or_sibling_of_a_declared_holdout_leaks(self):
        for source in ("companies like https://exampleco.de/", "sales.exampleco.de", "EXAMPLECO.DE",
                       "https://www.exampleco.de/about"):
            d = json.loads(json.dumps(good()).replace("holdout-two.example", "app.exampleco.de"))
            d["company_domains"] = ["app.exampleco.de"]
            d["lanes"][0]["inputs"].append(source)
            self.assertTrue(has(d, "may be the company of held-out seed app.exampleco.de"), source)
            self.assertFalse(result(d)["ok"])

    def test_deep_declared_holdout_leaks_through_its_company_domain(self):
        for source in ("https://www.NWB.de/about", "sales.nwb.de", "api.eu.nwb.de"):
            d = json.loads(json.dumps(good()).replace("holdout-two.example", "app.eu.nwb.de"))
            d["company_domains"] = ["app.eu.nwb.de"]
            d["lanes"][0]["inputs"].append(source)
            self.assertTrue(has(d, "may be the company of held-out seed app.eu.nwb.de"), source)

    def test_undeclared_neighbour_of_a_declared_holdout_asks_which_company(self):
        d = json.loads(json.dumps(good()).replace("holdout-two.example", "oak.hants.sch.uk"))
        d["company_domains"] = ["oak.hants.sch.uk"]
        d["lanes"][0]["inputs"].append("companies like https://elm.hants.sch.uk/")
        self.assertTrue(has(d, "may be the company of held-out seed oak.hants.sch.uk"))
        self.assertTrue(has(d, "if elm.hants.sch.uk is a separate company, add it to company_domains"))
        self.assertFalse(has(d, "is in the search"))

    def test_declared_siblings_are_separate_companies_in_the_leak_check(self):
        d = json.loads(json.dumps(good()).replace("holdout-two.example", "oak.hants.sch.uk"))
        d["company_domains"] = ["oak.hants.sch.uk", "elm.hants.sch.uk"]
        d["lanes"][0]["inputs"].append("elm.hants.sch.uk")
        self.assertFalse(has(d, "is in the search"))

    def test_declared_holdout_on_a_shared_platform_does_not_leak_its_neighbours(self):
        d = json.loads(json.dumps(good()).replace("holdout-two.example", "acme.platform.de"))
        d["shared_hosts"] = ["platform.de"]
        d["lanes"][0]["inputs"].append("other.platform.de")
        self.assertFalse(has(d, "is in the search"))

    def test_unrelated_host_with_same_start_is_not_a_leak(self):
        d = good()
        d["lanes"][0]["inputs"].append("holdout-two.example.org")  # holdout-two is named Second Holdout
        self.assertFalse(has(d, "is in the search"))

    def test_every_seed_held_out(self):
        d = good()
        d["holdout"] = [s["domain"] for s in d["seeds"]]
        self.assertTrue(has(d, "no seed is left as a search input"))


class Recall(unittest.TestCase):
    def test_missed_holdout_is_refused_and_named(self):
        d = good()
        drop(d, "holdout-two.example")
        r = score(d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("holdout-two.example was not found", r.stdout)
        self.assertIn("widen the lanes or loosen the filter", r.stdout)
        self.assertIn("hold out two fresh seeds", r.stdout)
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

    def test_holdout_needs_a_lane_that_found_it(self):
        d = good()
        for lane in d["lanes"]:
            lane["found"] = [f for f in lane["found"] if f != "holdout-one.example"]
        self.assertTrue(has(d, "holdout-one.example was not found by any lane"))

    def test_customer_holdouts_on_exclude_still_prove_recall(self):
        d = good()
        d["exclude"] += ["holdout-one.example", "holdout-two.example", "alpha-co.example"]
        p = result(d)
        self.assertTrue(p["ok"], p["reasons"])
        self.assertEqual((p["kept"], p["recall"]["found"]), (8, 2))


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
        for bad in ("https://?.#", "https://[x", "ftp://extra0.example/a", "https://localhost/a"):
            d = good()
            d["candidates"][5]["evidence"]["url"] = bad
            self.assertTrue(has(d, "evidence url is not a web address"), bad)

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
        self.assertTrue(has(d, "duplicate company"))

    def test_subdomain_is_the_same_company(self):
        d = good()
        dup = copy.deepcopy(d["candidates"][6])
        dup["domain"] = "app." + dup["domain"]
        d["candidates"].append(dup)
        d["lanes"][0]["found"].append(dup["domain"])
        self.assertTrue(has(d, "duplicate company app.extra1.example"))

    def test_shared_host_subdomains_are_separate_companies(self):
        d = good()
        for name in ("shop-a.hosted.example", "shop-b.hosted.example"):
            d["candidates"].append(yes(name))
            d["lanes"][0]["found"].append(name)
        d["shared_hosts"] = ["hosted.example"]
        p = result(d)
        self.assertTrue(p["ok"], p["reasons"])
        self.assertEqual(p["kept"], 10)
        del d["shared_hosts"]
        self.assertTrue(has(d, "duplicate company shop-b.hosted.example"))  # siblings are one company

    def test_sibling_subdomains_are_one_company(self):
        d = good()
        d["exclude"].append("sales.extra0.example")
        d["candidates"][5]["domain"] = "app.extra0.example"
        d["lanes"] = [{**l, "found": ["app.extra0.example" if f == "extra0.example" else f for f in l["found"]]}
                      for l in d["lanes"]]
        self.assertEqual(result(d)["kept"], 7)

    def test_unclear_country_domain_is_refused_until_declared(self):
        d = good()
        for seed in d["seeds"]:
            if seed["domain"] == "holdout-two.example":
                seed["domain"] = "held.school-board.nz"
        d["holdout"][1] = "held.school-board.nz"
        for lane in d["lanes"]:
            lane["found"] = ["unrelated.school-board.nz" if f == "holdout-two.example" else f for f in lane["found"]]
        for c in d["candidates"]:
            if c["domain"] == "holdout-two.example":
                c["domain"] = "unrelated.school-board.nz"
                c["evidence"]["url"] = "https://unrelated.school-board.nz/about"
        p = result(d)
        self.assertFalse(p["ok"])
        self.assertTrue(any("cannot tell which company held.school-board.nz" in r for r in p["reasons"]))
        d["company_domains"] = ["held.school-board.nz", "unrelated.school-board.nz"]
        p = result(d)
        self.assertEqual(p["recall"]["missed"], ["held.school-board.nz"])
        self.assertFalse(any("cannot tell" in r for r in p["reasons"]))

    def test_known_country_second_level_is_not_refused(self):
        d = good()
        d["candidates"].append(yes("www.newco.co.uk"))
        d["lanes"][0]["found"].append("www.newco.co.uk")
        d["candidates"].append(yes("held.me.uk"))
        d["lanes"][0]["found"].append("held.me.uk")
        p = result(d)
        self.assertTrue(p["ok"], p["reasons"])
        self.assertEqual(p["kept"], 10)

    def test_country_label_is_not_a_suffix_everywhere(self):
        # me.ai is a company, not a public suffix: app.me.ai cannot be read offline
        d = good()
        d["exclude"].append("me.ai")
        d["candidates"].append(yes("app.me.ai"))
        d["lanes"][0]["found"].append("app.me.ai")
        p = result(d)
        self.assertFalse(p["ok"])
        self.assertTrue(any("cannot tell which company app.me.ai" in r for r in p["reasons"]))
        d["company_domains"] = ["me.ai"]
        p = result(d)
        self.assertFalse(any("cannot tell" in r for r in p["reasons"]))
        self.assertEqual(p["kept"], 8)  # app.me.ai is the excluded me.ai

    def test_invalid_exclude_entry_is_refused(self):
        for bad in ("//extra0.example", "not a domain", ""):
            d = good()
            d["exclude"].append(bad)
            self.assertTrue(has(d, "exclude entry number 3 is not a domain"), bad)

    def test_excluded_yes_is_dropped_not_kept(self):
        d = good()
        d["exclude"].append("extra2.example")
        self.assertEqual(result(d)["kept"], 7)
        d["candidates"][7]["kept"] = True
        self.assertTrue(has(d, "extra2.example is a seed or on exclude but counted as kept"))

    def test_subdomain_of_excluded_company_is_excluded(self):
        d = good()
        d["exclude"].append("extra0.example")
        d["candidates"][5]["domain"] = "app.extra0.example"
        d["lanes"] = [{**l, "found": ["app.extra0.example" if f == "extra0.example" else f for f in l["found"]]}
                      for l in d["lanes"]]
        self.assertEqual(result(d)["kept"], 7)

    def test_excluded_row_judged_no_is_fine(self):
        d = good()
        d["exclude"].append("nope.example")
        self.assertFalse(has(d, "nope.example"))

    def test_fit_must_be_a_known_word(self):
        d = good()
        d["candidates"][-1]["fit"] = "probably"
        self.assertTrue(has(d, "fit is not yes, no or unsure"))

    def test_every_found_company_is_judged(self):
        d = good()
        d["lanes"][0]["found"].append("unjudged.example")
        self.assertTrue(has(d, "unjudged.example was found by lane lane-title but has no judgment"))

    def test_every_judged_company_was_found(self):
        d = good()
        d["candidates"].append(yes("invented.example"))
        self.assertTrue(has(d, "invented.example was judged but no lane found it"))

    def test_no_candidates(self):
        d = good()
        d["candidates"] = []
        self.assertTrue(has(d, "no candidates"))


class Lanes(unittest.TestCase):
    def test_needs_several_lanes(self):
        d = good()
        d["lanes"] = d["lanes"][:2]
        self.assertTrue(has(d, "only 2 lanes"))

    def test_lane_floor_is_settable(self):
        d = good()
        d["lanes"] = d["lanes"][:2]
        d["min_lanes"] = 2
        self.assertFalse(has(d, "only 2 lanes"))

    def test_last_lane_that_found_nothing_cannot_show_dry(self):
        d = good()
        d["lanes"][2]["found"] = []
        self.assertTrue(has(d, "lane lane-jobs found no companies"))

    def test_empty_earlier_lane_is_allowed_but_not_counted(self):
        d = good()
        empty = {"name": "lane-niche", "searched": "a narrow directory query",
                 "inputs": ["niche billing keyword"], "found": []}
        d["lanes"].insert(0, empty)
        p = result(d)
        self.assertTrue(p["ok"], p["reasons"])
        d["lanes"] = [empty, *d["lanes"][2:]]  # one empty lane and two that found companies
        d["lanes"][1]["found"] = sorted(set(d["lanes"][1]["found"]) | set(good()["lanes"][0]["found"]))
        self.assertTrue(has(d, "only 2 lanes found companies"))

    def test_word_floors_are_settable(self):
        d = good()
        d["seeds"][0]["why"] = "Dental SaaS"
        d["candidates"][5]["evidence"]["quote"] = "Dental software"
        self.assertTrue(has(d, "has no reason"))
        self.assertTrue(has(d, "evidence has no quote of 3 or more words"))
        d["min_why_words"] = 2
        d["min_evidence_words"] = 2
        p = result(d)
        self.assertTrue(p["ok"], p["reasons"])

    def test_unicode_evidence_url_is_a_web_address(self):
        d = good()
        d["lanes"][0]["found"].append("b\u00fccher.de")
        d["candidates"].append({"domain": "b\u00fccher.de", "fit": "yes",
                                "evidence": {"url": "https://b\u00fccher.de/about",
                                             "quote": "We serve small software teams"}})
        p = result(d)
        self.assertTrue(p["ok"], p["reasons"])
        self.assertEqual(p["kept"], 9)

    def test_typed_counts_are_ignored(self):
        d = good()
        for lane in d["lanes"]:
            lane.update(rows=1, new_rows=0)
        p = result(d)
        self.assertEqual([(l["rows"], l["new_rows"]) for l in p["lanes"]], [(10, 10), (10, 5), (13, 1)])

    def test_new_counts_follow_lane_order(self):
        d = good()
        d["lanes"].reverse()
        p = result(d)
        self.assertEqual(p["lanes"][0]["new_rows"], 13)
        self.assertEqual(p["verdict"], "keep sweeping")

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
        for i in range(4):
            d["lanes"][2]["found"].append(f"wet{i}.example")
            d["candidates"].append({"domain": f"wet{i}.example", "fit": "no"})
        return d

    def test_wet_last_lane_means_keep_sweeping(self):
        r = score(self.wet())
        self.assertEqual(r.returncode, 1)
        self.assertIn("keep sweeping", r.stdout)
        self.assertIn("lane lane-jobs added 29.4% new companies", r.stdout)
        self.assertNotIn("a qualified company list", r.stdout)
        p = result(self.wet())
        self.assertEqual(p["verdict"], "keep sweeping")
        self.assertFalse(p["dry"]["ok"])
        self.assertIn("another lane", p["next"])

    def test_share_equal_to_the_limit_is_not_dry(self):
        d = good()
        d["lanes"][2]["found"] = [*EXTRAS, "alpha-co.example", "late.example"]  # 1 new of 10
        self.assertTrue(has(d, "keep sweeping"))
        d["lanes"][2]["found"].append("beta-co.example")  # 1 of 11 is under 10%
        self.assertFalse(has(d, "keep sweeping"))

    def test_tiny_limit_with_nothing_new_is_dry(self):
        d = good()
        drop(d, "late.example")
        d["dry_share"] = 1e-10
        self.assertTrue(result(d)["ok"])

    def test_limit_is_settable(self):
        d = self.wet()
        d["dry_share"] = 0.5
        self.assertEqual(score(d).returncode, 0)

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
            {"lanes": [{"name": CANARY, "found": CANARY}]},
            {"lanes": [{"name": CANARY, "found": [1]}]},
            {"lanes": [{"name": CANARY, "inputs": CANARY}]},
            {"lanes": [{"name": CANARY, "searched": [CANARY]}]},
            {"seeds": [{"domain": "a.example", "name": [CANARY]}]},
            {"candidates": [{"domain": "a.example", "fit": "yes", "evidence": CANARY}]},
            {"seeds": [{"domain": [CANARY]}]},
            {"seeds": [{"domain": 7, "why": CANARY}]},
            {"seeds": [{"domain": "a.example", "why": [CANARY]}]},
            {"seeds": [{"domain": "a.example", "generic_name": CANARY}]},
            {"seeds": [{"domain": "a.example", "aliases": CANARY}]},
            {"candidates": [{"domain": "a.example", "fit": [CANARY]}]},
            {"lanes": [{"name": [CANARY]}]},
            {"seeds": [{"domain": CANARY, "why": []}]},
            {"seeds": [{"domain": "a.example", "why": "one two three"}, {"domain": "a.example", "name": [CANARY]}]},
            {"candidates": [{"domain": CANARY, "fit": []}]},
            {"candidates": [{"domain": "a.example", "fit": "no"}, {"domain": "a.example", "evidence": CANARY}]},
            {"candidates": [{"domain": "a.example", "fit": "no", "evidence": {"url": [CANARY]}}]},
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
                self.assertTrue((r.stdout + r.stderr).strip().splitlines()[-1].startswith("Next:"))
                self.assertNotIn("Traceback", r.stderr)

    def test_huge_and_non_finite_numbers_exit_2(self):
        for stdin in ('{"min_seeds":1' + "0" * 5000 + '}', '{"dry_share":NaN}', '{"min_lanes":1' + "0" * 400 + '}'):
            r = run(["--stdin"], stdin=stdin)
            self.assertEqual(r.returncode, 2, stdin[:40])
            self.assertNotIn("Traceback", r.stderr)

    def test_bad_arguments_are_not_echoed(self):
        r = run(["--" + CANARY])
        self.assertEqual(r.returncode, 2)
        self.assertNotIn(CANARY, r.stdout + r.stderr)

    def test_non_utf8_hides_input(self):
        r = subprocess.run(
            [sys.executable, str(SKILL / "scripts" / "score_seeds.py"), "--stdin"],
            input=b"\xff\xfe" + CANARY.encode(), capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn(CANARY.encode(), r.stdout + r.stderr)

    def test_every_bad_input_path_ends_with_next(self):
        runs = [run(["--stdin"], stdin="{"), run(["--stdin"], stdin='{"seeds":"x"}'),
                run(["--file", str(EXAMPLES / "nope.json")]), run([]), run(["--bogus"])]
        for r in runs:
            self.assertEqual(r.returncode, 2)
            self.assertTrue(r.stderr.strip().splitlines()[-1].startswith("Next:"), r.stderr)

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
