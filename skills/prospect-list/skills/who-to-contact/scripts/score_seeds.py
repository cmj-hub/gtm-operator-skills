#!/usr/bin/env python3
"""Check a seeds-to-companies sweep: is this company list evidenced and saturated?

Stdlib only. No network. No LLM. Does not send.

  python3 scripts/score_seeds.py --file gtm/seeds.json
  python3 scripts/score_seeds.py --stdin
  python3 scripts/score_seeds.py --file gtm/seeds.json --json

The draft holds known-good companies (`seeds`), the ones kept out of every
search (`holdout`), the search `lanes` that were run, each with the companies
it returned (`found`), and one judgment per company found (`candidates`).
Lane counts are derived from `found` in lane order, never typed in.

Two hosts are the same company when one equals the other or sits under it
(app.acme.example is acme.example), unless the parent is listed in
`shared_hosts` (a platform whose subdomains are separate companies). That one
rule is used for duplicates, exclusions, seeds, holdouts and recall.

The scorer refuses the sweep when:

  1. there are fewer than 5 seeds (default floor, set `min_seeds`), a seed has
     no reason, or a seed repeats
  2. fewer than 2 seeds are held out, a holdout is not a seed, no seed is left
     as a search input, or a holdout shows up in a lane's `searched` or
     `inputs` (its domain, a parent or subdomain of it, or the seed's `name`)
  3. fewer than 3 lanes were run (default, set `min_lanes`), or a lane has no
     name, no description, no inputs or no companies found
  4. a company a lane found has no judgment, a judged company was found by no
     lane, a company repeats, or a judgment is not yes, no or unsure
  5. a yes has no evidence: a web address and the words on that page that
     show fit
  6. `kept` disagrees with the rule: a yes is kept unless it is a seed or on
     `exclude`; seeds found again count for recall, never for the list
  7. a held-out seed was not found by any lane, or was not judged yes (recall)

It does not pass the list until the last lane is dry: the share of its
companies that no earlier lane found must be under 10% (default, set
`dry_share`). Otherwise the result is "keep sweeping".

What a pass means is limited: the recorded sweep is consistent, evidenced,
re-found the held-out seeds and stopped adding new companies. It cannot show
the searches happened as recorded or that no market segment was missed.

The numbers are defaults you can change in the file, not industry facts.

Exit codes: 0 pass, 1 refused or keep sweeping, 2 unreadable or malformed input
(the input is never echoed).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from fractions import Fraction
from pathlib import Path
from typing import NoReturn
from urllib.parse import urlsplit


MAX_INPUT_BYTES = 2_000_000
DEFAULT_MIN_SEEDS = 5
MIN_HOLDOUT = 2
DEFAULT_MIN_LANES = 3
DEFAULT_DRY_SHARE = 0.10
MIN_EVIDENCE_WORDS = 3
MIN_WHY_WORDS = 3
MIN_NAME_CHARS = 3
FITS = ("yes", "no", "unsure")

LABEL = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
DOMAIN_RE = re.compile(rf"^{LABEL}(?:\.{LABEL})+$")
HOST_IN_TEXT = re.compile(rf"(?<![a-z0-9.-]){LABEL}(?:\.{LABEL})+(?![a-z0-9-]|\.[a-z0-9])")
SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*://")

NEXT_PASS = (
    "run /qualify-before-enrich:qualify-before-enrich on the kept companies for the "
    "row-level ICP check, then /prospect-list:who-to-contact to find people."
)
NEXT_FAIL = "fix the lines above and run this again."
NEXT_SWEEP = "run another lane that searches a different way, add it to lanes, and run this again."
EXAMPLE = (
    "Exit 0 pass, 1 refused or keep sweeping, 2 unreadable input.\n\n"
    "example:\n  python3 scripts/score_seeds.py --file examples/seeds-good.json"
)


def fail_input(message: str) -> NoReturn:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(2)


class QuietParser(argparse.ArgumentParser):
    """argparse errors repeat what was typed; this one never echoes input."""

    def error(self, message):
        fail_input("unknown or malformed arguments; see --help")


def read_text(path: Path) -> str:
    try:
        if not path.exists():
            fail_input("file not found")
        if not path.is_file():
            fail_input("not a file")
        if path.stat().st_size > MAX_INPUT_BYTES:
            fail_input("file is too large")
        raw = path.read_bytes()
    except SystemExit:
        raise
    except (OSError, ValueError):
        fail_input("cannot read file")
    return decode(raw, "file")


def decode(raw: bytes, label: str) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        fail_input(f"{label} is not UTF-8 text")


def reject_constant(name: str) -> None:
    fail_input("invalid JSON")


def load_payload(args: argparse.Namespace) -> dict:
    if args.file and args.stdin:
        fail_input("pass --file or --stdin, not both")
    if args.stdin:
        raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
        if len(raw) > MAX_INPUT_BYTES:
            fail_input("input is too large")
        text = decode(raw, "input")
    elif args.file:
        text = read_text(Path(args.file))
    else:
        fail_input("pass --file or --stdin")
    try:
        data = json.loads(text, parse_constant=reject_constant)
    except (ValueError, RecursionError):  # JSONDecodeError, the int-digit limit, deep nesting
        fail_input("invalid JSON")
    if not isinstance(data, dict):
        fail_input("JSON must be an object")
    return data


# --- reading fields: wrong types exit 2 with a fixed label, missing values become refusals ---


def text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def list_of(data: dict, key: str, kind: type, label: str = "") -> list:
    value = data.get(key)
    if value is None:
        return []
    where = f"{label} {key}".strip()
    if not isinstance(value, list):
        fail_input(f"{where} must be a list")
    if any(not isinstance(item, kind) for item in value):
        fail_input(f"every item in {where} must be {'an object' if kind is dict else 'text'}")
    return value


def setting(data: dict, key: str, default, whole: bool):
    value = data.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int,) if whole else (int, float)):
        fail_input(f"{key} must be a number")
    if whole and not 1 <= value <= 10_000:
        fail_input(f"{key} must be from 1 to 10000")
    if not whole and not 0 < value <= 1:
        fail_input(f"{key} must be over 0 and at most 1")
    return value


def norm(value: str) -> str:
    """Lowercase host: no scheme, path, port, user, www. or trailing dot."""
    host = SCHEME_RE.sub("", value.strip().lower())
    host = re.split(r"[/?#\s]", host, maxsplit=1)[0]
    host = host.rsplit("@", 1)[-1].split(":", 1)[0].rstrip(".")
    return host[4:] if host.startswith("www.") else host


def valid_domain(domain: str) -> bool:
    return bool(DOMAIN_RE.match(domain))


def words(value: str) -> int:
    return len(re.sub(r"[^\w\s-]", " ", value).split())


def plain(value: str) -> str:
    """Lowercase words separated by single spaces, for name matching."""
    return " ".join(re.sub(r"[^\w]+", " ", value.lower()).split())


def percent(share: float) -> str:
    return f"{round(share * 100, 1):g}%"


def valid_url(value: str) -> bool:
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").rstrip(".")
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and valid_domain(host)


class Companies:
    """Hosts as companies: a host is the same company as itself, its parents and its subdomains,
    except across a shared host (a platform whose subdomains are separate companies)."""

    def __init__(self, shared: set) -> None:
        self.shared = shared
        self.exact: dict[str, str] = {}      # host -> the host first added for that company
        self.ancestors: dict[str, str] = {}  # every parent of an added host -> that host

    def parents(self, host: str) -> list[str]:
        labels = host.split(".")
        return [".".join(labels[i:]) for i in range(1, len(labels) - 1)]

    def find(self, host: str):
        """The added host that is the same company as `host`, or None."""
        if host in self.exact:
            return self.exact[host]
        if host not in self.shared and host in self.ancestors:
            return self.ancestors[host]
        for parent in self.parents(host):
            if parent in self.shared:
                break
            if parent in self.exact:
                return self.exact[parent]
        return None

    def add(self, host: str) -> None:
        self.exact.setdefault(host, host)
        for parent in self.parents(host):
            if parent in self.shared:
                break
            self.ancestors.setdefault(parent, host)


class Findings:
    def __init__(self) -> None:
        self.items: list[tuple[str, str, str]] = []

    def add(self, kind: str, wrong: str, fix: str) -> None:
        self.items.append((kind, wrong, fix))

    def kinds(self) -> set:
        return {kind for kind, _, _ in self.items}


def check_seeds(data: dict, shared: set, found: Findings):
    floor = setting(data, "min_seeds", DEFAULT_MIN_SEEDS, True)
    seeds = Companies(shared)
    names: dict[str, str] = {}
    for row in list_of(data, "seeds", dict):
        domain = norm(text(row.get("domain")))
        if not domain or not valid_domain(domain):
            found.add("seeds", f"seed domain {domain or '(blank)'} is not a domain", "give the company's domain, like example.com")
            continue
        if seeds.find(domain):
            found.add("seeds", f"duplicate seed {domain}", "list each company once")
            continue
        seeds.add(domain)
        name = row.get("name")
        if name is not None and not isinstance(name, str):
            fail_input("seed name must be text")
        if name and len(plain(name)) >= MIN_NAME_CHARS:
            names[domain] = plain(name)
        if words(text(row.get("why"))) < MIN_WHY_WORDS:
            found.add("seeds", f"seed {domain} has no reason", f"write one line on why it is a good fit (at least {MIN_WHY_WORDS} words)")
    count = len(seeds.exact)
    if count < floor:
        found.add("seeds", f"only {count} seeds (the floor is {floor}, a default)", f"add known-good companies until you have {floor}")

    holdout: list[str] = []
    for item in list_of(data, "holdout", str):
        domain = norm(item)
        if not domain or not valid_domain(domain):
            found.add("holdout", f"holdout {domain or '(blank)'} is not a domain", "list held-out seeds by domain")
            continue
        seed = seeds.find(domain)
        if not seed:
            found.add("holdout", f"{domain} is held out but is not a seed", "hold out a company listed in seeds, or add it there")
            continue
        if seed not in holdout:
            holdout.append(seed)
    if not holdout:
        found.add("holdout", "no holdout", f"hold back at least {MIN_HOLDOUT} seeds and keep them out of every search")
    elif len(holdout) < MIN_HOLDOUT:
        found.add("holdout", f"only {len(holdout)} holdout (need {MIN_HOLDOUT})", f"hold back at least {MIN_HOLDOUT} seeds")
    if count and holdout and len(holdout) >= count:
        found.add("holdout", "no seed is left as a search input", "hold out some seeds, not all of them")
    return seeds, holdout, names


def leaks(texts: list[str], holdout: list[str], names: dict, shared: set) -> list[str]:
    """Holdouts that appear in a lane's search text: as a host (or a parent or subdomain of one) or by name."""
    held = Companies(shared)
    for domain in holdout:
        held.add(domain)
    out: list[str] = []
    for value in texts:
        lowered = value.lower()
        for host in HOST_IN_TEXT.findall(lowered):
            match = held.find(norm(host))
            if match and match not in out:
                out.append(match)
        words_in = f" {plain(value)} "
        for domain in holdout:
            name = names.get(domain)
            if name and f" {name} " in words_in and domain not in out:
                out.append(domain)
    return out


def check_lanes(data: dict, holdout: list[str], names: dict, shared: set, found: Findings) -> list[dict]:
    floor = setting(data, "min_lanes", DEFAULT_MIN_LANES, True)
    lanes: list[dict] = []
    seen_names: list[str] = []
    earlier = Companies(shared)
    for index, row in enumerate(list_of(data, "lanes", dict), start=1):
        tag = f"lane number {index}"  # fixed label: bad-input messages never quote operator text
        name = text(row.get("name"))
        label = f"lane {name}" if name else tag
        if not name:
            found.add("lanes", f"{label} has no name", "give each lane a short name")
        elif name in seen_names:
            found.add("lanes", f"duplicate lane name {name}", "give each lane its own name")
        seen_names.append(name)
        searched = row.get("searched")
        if searched is not None and not isinstance(searched, str):
            fail_input(f"{tag} searched must be text")
        if not text(searched):
            found.add("lanes", f"{label} says nothing about what was searched", "write what you searched, in a line")
        inputs = [i.strip() for i in list_of(row, "inputs", str, tag) if i.strip()]
        if not inputs:
            found.add("lanes", f"{label} has no inputs", "list what the lane searched with: seed domains, keywords or descriptions")
        for domain in leaks([text(searched)] + inputs, holdout, names, shared):
            found.add("holdout", f"held-out seed {domain} is in the search of {label}",
                      "take it out and rerun the lane, or hold out another seed (and record the swap)")

        hosts: list[str] = []
        lane_companies = Companies(shared)
        for item in list_of(row, "found", str, tag):
            host = norm(item)
            if not host or not valid_domain(host):
                found.add("lanes", f"{label} found a value that is not a domain", "list each company the lane returned by its domain")
                continue
            if lane_companies.find(host):
                continue  # the same company twice in one lane counts once
            lane_companies.add(host)
            hosts.append(host)
        new = [h for h in hosts if not earlier.find(h)]
        if not hosts:
            found.add("lanes", f"{label} found no companies, so it shows nothing",
                      "list the companies it returned in found, or run a lane that returns some")
        for host in hosts:
            earlier.add(host)
        lanes.append({"name": name, "found": hosts, "rows": len(hosts), "new_rows": len(new)})
    if len(lanes) < floor:
        found.add("lanes", f"only {len(lanes)} lanes (the floor is {floor}, a default)", f"run {floor} lanes that search in different ways")
    return lanes


def check_candidates(data: dict, lanes: list[dict], seeds: Companies, exclude: Companies,
                     shared: set, found: Findings) -> dict:
    rows = list_of(data, "candidates", dict)
    if not rows:
        found.add("candidates", "no candidates", "add one row per company the lanes found")
    judged = Companies(shared)
    fit_of: dict[str, str] = {}
    kept = known = 0
    for row in rows:
        domain = norm(text(row.get("domain")))
        if not domain or not valid_domain(domain):
            found.add("candidates", f"candidate domain {domain or '(blank)'} is not a domain", "give the company's domain, like example.com")
            continue
        if judged.find(domain):
            found.add("candidates", f"duplicate company {domain}", "keep one row per company (a subdomain is the same company)")
            continue
        judged.add(domain)
        marked = row.get("kept")
        if marked is not None and not isinstance(marked, bool):
            fail_input("candidate kept must be true or false")
        fit = text(row.get("fit")).lower()
        fit_of[domain] = fit
        if fit not in FITS:
            found.add("candidates", f"{domain} fit is not yes, no or unsure", "judge every row yes, no or unsure")
            continue
        is_known = bool(seeds.find(domain) or exclude.find(domain))
        keep = fit == "yes" and not is_known
        if fit == "yes" and is_known:
            known += 1
        if marked is True and not keep:
            why = "a seed or on exclude" if fit == "yes" else fit
            found.add("candidates", f"{domain} is {why} but counted as kept",
                      "only a yes that is not a seed and not on exclude is kept; set kept to false")
        if marked is False and keep:
            found.add("candidates", f"{domain} is a yes but not counted as kept", "a yes is kept; set kept to true or change the judgment")
        if keep:
            kept += 1
        if fit != "yes":
            continue
        evidence = row.get("evidence")
        if evidence is not None and not isinstance(evidence, dict):
            fail_input("candidate evidence must be an object with url and quote")
        if not evidence:
            found.add("candidates", f"{domain} is a yes but has no evidence", "add evidence: the page url and the words on it that show fit, or judge it unsure")
            continue
        url, quote = evidence.get("url"), evidence.get("quote")
        if any(v is not None and not isinstance(v, str) for v in (url, quote)):
            fail_input("evidence url and quote must be text")
        if not valid_url(text(url)):
            found.add("candidates", f"{domain} evidence url is not a web address", "give the full page address, starting with https://")
        if words(text(quote)) < MIN_EVIDENCE_WORDS:
            found.add("candidates", f"{domain} evidence has no quote of {MIN_EVIDENCE_WORDS} or more words", "copy the words on that page that show fit")

    found_any = Companies(shared)
    for lane in lanes:
        for host in lane["found"]:
            found_any.add(host)
            if not judged.find(host):
                found.add("candidates", f"{host} was found by lane {lane['name'] or '(unnamed)'} but has no judgment",
                          "add a row for every company a lane found, judged yes, no or unsure")
    for domain in fit_of:
        if not found_any.find(domain):
            found.add("candidates", f"{domain} was judged but no lane found it", "add it to the found list of the lane that returned it, or drop the row")
    return {"kept": kept, "known": known, "fit": fit_of, "judged": judged, "found": found_any}


def evaluate(data: dict) -> dict:
    found = Findings()
    shared = {norm(s) for s in list_of(data, "shared_hosts", str) if norm(s)}
    exclude = Companies(shared)
    for item in list_of(data, "exclude", str):
        if norm(item):
            exclude.add(norm(item))
    dry_limit = setting(data, "dry_share", DEFAULT_DRY_SHARE, False)
    seeds, holdout, names = check_seeds(data, shared, found)
    lanes = check_lanes(data, holdout, names, shared, found)
    cands = check_candidates(data, lanes, seeds, exclude, shared, found)

    missed: list[str] = []
    for domain in holdout:
        row = cands["judged"].find(domain)
        fit = cands["fit"].get(row) if row else None
        if fit == "yes" and cands["found"].find(domain):
            continue
        missed.append(domain)
        if not cands["found"].find(domain):
            state = "was not found by any lane"
        else:
            state = f"was judged {fit}" if fit in FITS else "has no judgment"
        found.add("recall", f"holdout seed {domain} {state}: the sweep is too narrow", "widen the lanes or loosen the filter, then run this again")
    recall = {"found": len(holdout) - len(missed), "total": len(holdout), "missed": missed}

    last = lanes[-1] if lanes else None
    dry = {"last_lane": last["name"] if last else None, "share": None, "limit": dry_limit, "ok": False}
    lane_problems = any(kind == "lanes" for kind in found.kinds())
    if last and not lane_problems and last["rows"]:
        share = Fraction(last["new_rows"], last["rows"])
        dry["share"] = round(float(share), 4)
        dry["ok"] = share < Fraction(str(dry_limit))  # exact: equal to the limit is not dry
        if not dry["ok"]:
            found.add("dry", f"keep sweeping: lane {last['name']} added {percent(float(share))} new companies (the limit is {percent(dry_limit)}, a default)",
                      "run another lane that searches a different way until a lane adds almost nothing new")

    kinds = found.kinds()
    if not kinds:
        verdict = "a qualified company list"
    elif kinds == {"dry"}:
        verdict = "keep sweeping"
    elif kinds == {"recall"}:
        verdict = "a sweep that is too narrow"
    else:
        verdict = "a sweep that is not ready"
    ok = not kinds
    return {
        "ok": ok,
        "verdict": verdict,
        "kept": cands["kept"] if ok else None,
        "known": cands["known"] if ok else None,
        "lanes": [{k: lane[k] for k in ("name", "rows", "new_rows")} for lane in lanes],
        "recall": recall,
        "dry": dry,
        "reasons": [f"{wrong}; {fix}" for _, wrong, fix in found.items],
        "fixes": [fix for _, _, fix in found.items],
        "next": NEXT_PASS if ok else (NEXT_SWEEP if kinds == {"dry"} else NEXT_FAIL),
        "_wrong": [wrong for _, wrong, _ in found.items],
    }


def main() -> int:
    parser = QuietParser(
        description="Check that a seeds-to-companies sweep is evidenced, re-finds its holdouts and has run dry.",
        epilog=EXAMPLE,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--file", help="Path to the seeds JSON (gtm/seeds.json)")
    parser.add_argument("--stdin", action="store_true", help="Read the JSON object from stdin")
    parser.add_argument("--json", action="store_true", help="Print the result as one JSON object")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    result = evaluate(load_payload(args))
    wrongs = result.pop("_wrong")

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(result["verdict"])
        if result["ok"]:
            recall, dry = result["recall"], result["dry"]
            print(f"kept: {result['kept']} companies ({result['known']} seeds or excluded companies found again, not kept)")
            print(f"recall: {recall['found']}/{recall['total']} held-out seeds found")
            print(f"dry: last lane {dry['last_lane']} added {percent(dry['share'])} new companies (limit {percent(dry['limit'])})")
            print("This checks the recorded sweep. It cannot show no market segment was missed.")
        for wrong, fix in zip(wrongs, result["fixes"]):
            print(f"- {wrong} → {fix}")
        print(f"Next: {result['next']}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
