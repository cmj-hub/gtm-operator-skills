#!/usr/bin/env python3
"""Check a seeds-to-companies sweep: is this company list wide enough to trust?

Stdlib only. No network. No LLM. Does not send.

  python3 scripts/score_seeds.py --file gtm/seeds.json
  python3 scripts/score_seeds.py --stdin
  python3 scripts/score_seeds.py --file gtm/seeds.json --json

The draft holds known-good companies (`seeds`), the ones kept out of every
search (`holdout`), the search `lanes` that were run, and one row per company
found (`candidates`). The scorer refuses the list when:

  1. there are fewer than 5 seeds (default floor, set `min_seeds`), a seed has
     no reason, or a domain repeats
  2. fewer than 2 seeds are held out, a held-out domain is not a seed, a
     held-out seed was used as a search input, or no seed is left as an input
  3. fewer than 3 lanes were run (default, set `min_lanes`), or a lane has no
     name, no description, no inputs, no rows, or claims more new rows than rows
  4. a company repeats, is judged something other than yes, no or unsure, names
     a lane that was not run, or is counted as kept when it is not a yes
  5. a kept (yes) company has no evidence: a web address and the words on that
     page that show fit
  6. a kept company is on `exclude` (customers, competitors, do-not-contact)
  7. a held-out seed is not among the companies judged yes (recall)

It does not pass the list as complete until the last lane is dry: its share of
new rows must be under 10% (default, set `dry_share`). Otherwise the result is
"keep sweeping".

The numbers are defaults you can change in the file, not industry facts.

Exit codes: 0 pass, 1 refused or keep sweeping, 2 unreadable or malformed input
(the input is never echoed).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


MAX_INPUT_BYTES = 2_000_000
DEFAULT_MIN_SEEDS = 5
MIN_HOLDOUT = 2
DEFAULT_MIN_LANES = 3
DEFAULT_DRY_SHARE = 0.10
MIN_EVIDENCE_WORDS = 3
MIN_WHY_WORDS = 3
FITS = ("yes", "no", "unsure")

DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$")
SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*://")
URL_RE = re.compile(r"^https?://[^\s/]+\.[^\s/]+", re.IGNORECASE)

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


def fail_input(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(2)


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
    except OSError:
        fail_input("cannot read file")
    return decode(raw, "file")


def decode(raw: bytes, label: str) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        fail_input(f"{label} is not UTF-8 text")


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
        data = json.loads(text)
    except json.JSONDecodeError:
        fail_input("invalid JSON")
    except RecursionError:
        fail_input("invalid JSON")
    if not isinstance(data, dict):
        fail_input("JSON must be an object")
    return data


# --- reading fields: wrong types exit 2, missing values become refusals ---


def text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def list_of(data: dict, key: str, kind: type) -> list:
    value = data.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        fail_input(f"{key} must be a list")
    if any(not isinstance(item, kind) for item in value):
        fail_input(f"every item in {key} must be {'an object' if kind is dict else 'text'}")
    return value


def whole_number(row: dict, key: str, where: str):
    value = row.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        fail_input(f"{where} {key} must be a whole number of 0 or more")
    return value


def setting(data: dict, key: str, default, whole: bool):
    value = data.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int,) if whole else (int, float)):
        fail_input(f"{key} must be a number")
    if whole and value < 1:
        fail_input(f"{key} must be 1 or more")
    if not whole and not 0 < value <= 1:
        fail_input(f"{key} must be over 0 and at most 1")
    return value


def norm(value: str) -> str:
    """Lowercase host: no scheme, path, port, www. or trailing dot."""
    host = SCHEME_RE.sub("", value.strip().lower())
    host = re.split(r"[/?#\s]", host, maxsplit=1)[0]
    host = host.rsplit("@", 1)[-1].split(":", 1)[0].rstrip(".")
    return host[4:] if host.startswith("www.") else host


def valid_domain(domain: str) -> bool:
    return bool(DOMAIN_RE.match(domain))


def words(value: str) -> int:
    return len(re.sub(r"[^\w\s-]", " ", value).split())


def percent(share: float) -> str:
    return f"{round(share * 100, 1):g}%"


class Findings:
    def __init__(self) -> None:
        self.items: list[tuple[str, str, str]] = []

    def add(self, kind: str, wrong: str, fix: str) -> None:
        self.items.append((kind, wrong, fix))

    def kinds(self) -> set:
        return {kind for kind, _, _ in self.items}


def check_seeds(data: dict, found: Findings) -> tuple[list[str], list[str]]:
    floor = setting(data, "min_seeds", DEFAULT_MIN_SEEDS, True)
    seeds = list_of(data, "seeds", dict)
    domains: list[str] = []
    for row in seeds:
        domain = norm(text(row.get("domain")))
        if not domain or not valid_domain(domain):
            found.add("seeds", f"seed domain {domain or '(blank)'} is not a domain", "give the company's domain, like example.com")
            continue
        if domain in domains:
            found.add("seeds", f"duplicate seed {domain}", "list each seed once")
            continue
        domains.append(domain)
        if words(text(row.get("why"))) < MIN_WHY_WORDS:
            found.add("seeds", f"seed {domain} has no reason", f"write one line on why it is a good fit (at least {MIN_WHY_WORDS} words)")
    if len(domains) < floor:
        found.add("seeds", f"only {len(domains)} seeds (the floor is {floor}, a default)", f"add known-good companies until you have {floor}")

    holdout_raw = list_of(data, "holdout", str)
    holdout: list[str] = []
    for item in holdout_raw:
        domain = norm(item)
        if domain and domain not in holdout:
            holdout.append(domain)
    if not holdout:
        found.add("holdout", "no holdout", f"hold back at least {MIN_HOLDOUT} seeds and keep them out of every search input")
    elif len(holdout) < MIN_HOLDOUT:
        found.add("holdout", f"only {len(holdout)} holdout (need {MIN_HOLDOUT})", f"hold back at least {MIN_HOLDOUT} seeds")
    for domain in holdout:
        if domain not in domains:
            found.add("holdout", f"{domain} is held out but is not a seed", "hold out a company listed in seeds, or add it there")
    if domains and holdout and not [d for d in domains if d not in holdout]:
        found.add("holdout", "no seed is left as a search input", "hold out some seeds, not all of them")
    return domains, holdout


def check_lanes(data: dict, holdout: list[str], found: Findings) -> list[dict]:
    floor = setting(data, "min_lanes", DEFAULT_MIN_LANES, True)
    rows = list_of(data, "lanes", dict)
    lanes: list[dict] = []
    names: list[str] = []
    for index, row in enumerate(rows, start=1):
        name = text(row.get("name"))
        label = f"lane {name}" if name else f"lane number {index}"
        if not name:
            found.add("lanes", f"{label} has no name", "give each lane a short name")
        elif name in names:
            found.add("lanes", f"duplicate lane name {name}", "give each lane its own name")
        names.append(name)
        if not text(row.get("searched")):
            found.add("lanes", f"{label} says nothing about what was searched", "write what you searched, in a line")
        inputs_raw = row.get("inputs")
        if inputs_raw is not None and (
            not isinstance(inputs_raw, list) or any(not isinstance(i, str) for i in inputs_raw)
        ):
            fail_input("lane inputs must be a list of text")
        inputs = [i.strip() for i in (inputs_raw or []) if i.strip()]
        if not inputs:
            found.add("lanes", f"{label} has no inputs", "list what the lane searched with: seed domains, keywords or descriptions")
        for domain in holdout:
            pattern = r"(?<![a-z0-9-])" + re.escape(domain) + r"(?![a-z0-9-])"
            if any(re.search(pattern, i.lower()) for i in inputs):
                found.add("holdout", f"{domain} is a search input in {label}", "take it out of the inputs and rerun the lane, or pick another seed to hold out")
        count = whole_number(row, "rows", label)
        new = whole_number(row, "new_rows", label)
        if count is None or new is None:
            found.add("lanes", f"{label} has no rows or new_rows count", "record how many rows it returned and how many no earlier lane had")
        elif count == 0:
            found.add("lanes", f"{label} returned no rows, so it shows nothing", "check the search, or run a lane that returns rows")
        elif new > count:
            found.add("lanes", f"{label} reports more new rows than rows", "new_rows counts only rows no earlier lane found; fix the count")
        lanes.append({"name": name, "rows": count, "new_rows": new})
    if len(lanes) < floor:
        found.add("lanes", f"only {len(lanes)} lanes (the floor is {floor}, a default)", f"run {floor} lanes that search in different ways")
    return lanes


def check_candidates(data: dict, lanes: list[dict], exclude: list[str], found: Findings) -> dict:
    rows = list_of(data, "candidates", dict)
    lane_names = {lane["name"] for lane in lanes if lane["name"]}
    if not rows:
        found.add("candidates", "no candidates", "add one row per company the lanes found")
    seen: set = set()
    fit_by_domain: dict = {}
    kept = 0
    for row in rows:
        domain = norm(text(row.get("domain")))
        if not domain or not valid_domain(domain):
            found.add("candidates", f"candidate domain {domain or '(blank)'} is not a domain", "give the company's domain, like example.com")
            continue
        if domain in seen:
            found.add("candidates", f"duplicate domain {domain}", "keep one row per company and list every lane that found it")
            continue
        seen.add(domain)
        marked = row.get("kept")
        if marked is not None and not isinstance(marked, bool):
            fail_input("kept must be true or false")
        fit = text(row.get("fit")).lower()
        fit_by_domain[domain] = fit
        if fit not in FITS:
            found.add("candidates", f"{domain} fit is not yes, no or unsure", "judge every row yes, no or unsure")
            continue
        if not isinstance(row.get("lanes"), (list, type(None))) or any(
            not isinstance(n, str) for n in (row.get("lanes") or [])
        ):
            fail_input("candidate lanes must be a list of text")
        found_by = [n.strip() for n in (row.get("lanes") or []) if n.strip()]
        if not found_by:
            found.add("candidates", f"{domain} names no lane", "say which lane found it")
        for name in found_by:
            if name not in lane_names:
                found.add("candidates", f"{domain} names lane {name} that is not in lanes", "use a lane name from lanes, or add the lane")
        if marked is True and fit != "yes":
            found.add("candidates", f"{domain} is {fit} but counted as kept", "only a yes is kept; set kept to false or judge it again")
        if marked is False and fit == "yes":
            found.add("candidates", f"{domain} is a yes but not counted as kept", "a yes is kept; set kept to true or change the judgment")
        if fit != "yes":
            continue
        kept += 1
        if domain in exclude:
            found.add("candidates", f"{domain} is on exclude", "drop it from the list: it is a customer, competitor or do-not-contact")
        evidence = row.get("evidence")
        if not isinstance(evidence, dict):
            found.add("candidates", f"{domain} is kept (fit yes) but has no evidence", "add evidence: the page url and the words on it that show fit, or judge it unsure")
            continue
        if not URL_RE.match(text(evidence.get("url"))):
            found.add("candidates", f"{domain} evidence url is not a web address", "give the full page address, starting with https://")
        if words(text(evidence.get("quote"))) < MIN_EVIDENCE_WORDS:
            found.add("candidates", f"{domain} evidence has no quote of {MIN_EVIDENCE_WORDS} or more words", "copy the words on that page that show fit")
    return {"kept": kept, "fit": fit_by_domain}


def evaluate(data: dict) -> dict:
    found = Findings()
    exclude = [norm(item) for item in list_of(data, "exclude", str) if norm(item)]
    dry_limit = setting(data, "dry_share", DEFAULT_DRY_SHARE, False)
    seed_domains, holdout = check_seeds(data, found)
    lanes = check_lanes(data, holdout, found)
    cands = check_candidates(data, lanes, exclude, found)

    missed: list[str] = []
    for domain in holdout:
        fit = cands["fit"].get(domain)
        if fit == "yes":
            continue
        missed.append(domain)
        state = f"was judged {fit}" if fit in FITS else "was not found"
        found.add("recall", f"holdout seed {domain} {state}: the sweep is too narrow", "widen the lanes or loosen the filter, then run this again")
    recall = {"found": len(holdout) - len(missed), "total": len(holdout), "missed": missed}

    last = lanes[-1] if lanes else None
    dry = {"last_lane": last["name"] if last else None, "share": None, "limit": dry_limit, "ok": False}
    lane_problems = any(kind == "lanes" for kind in found.kinds())
    if last and not lane_problems and last["rows"]:
        share = last["new_rows"] / last["rows"]
        dry["share"] = round(share, 4)
        dry["ok"] = share < dry_limit - 1e-9
        if not dry["ok"]:
            found.add("dry", f"keep sweeping: lane {last['name']} added {percent(share)} new rows (the limit is {percent(dry_limit)}, a default)", "run another lane that searches a different way until a lane adds almost nothing new")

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
        "recall": recall,
        "dry": dry,
        "reasons": [f"{wrong}; {fix}" for _, wrong, fix in found.items],
        "fixes": [fix for _, _, fix in found.items],
        "next": NEXT_PASS if ok else (NEXT_SWEEP if kinds == {"dry"} else NEXT_FAIL),
        "_wrong": [wrong for _, wrong, _ in found.items],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check that a seeds-to-companies sweep is wide enough and evidenced.",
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
            print(f"kept: {result['kept']} companies")
            print(f"recall: {recall['found']}/{recall['total']} held-out seeds found")
            print(f"dry: last lane {dry['last_lane']} added {percent(dry['share'])} new rows (limit {percent(dry['limit'])})")
        for wrong, fix in zip(wrongs, result["fixes"]):
            print(f"- {wrong} → {fix}")
        print(f"Next: {result['next']}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
