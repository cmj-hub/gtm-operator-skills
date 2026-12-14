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

Every host has one company key: a domain listed in `company_domains` that it
sits under; else, under a host in `shared_hosts` (a platform whose subdomains
are separate companies), the label directly below it; else its base domain
(app.acme.example and sales.acme.example are both acme.example; acme.co.uk
keeps three labels). A host with three or more labels under a country code
whose suffix is not on the scorer's short offline list (held.school-board.nz,
app.acme.de, app.me.ai) cannot be judged offline: it is refused until its company domain is in `company_domains`. That
one key is used for duplicates, exclusions, seeds, holdouts, leaks and recall.

The scorer refuses the sweep when:

  1. there are fewer than 5 seeds (default floor, set `min_seeds`), a seed has
     no reason, or a seed repeats
  2. fewer than 2 seeds are held out, a holdout is not a seed, no seed is left
     as a search input, or a holdout shows up in a lane's `searched` or
     `inputs` (any host of the same company, or the seed's `name` or
     `aliases`, spaced, hyphenated or joined, also URL-encoded); every
     holdout needs a name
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
import unicodedata
import sys
from fractions import Fraction
from pathlib import Path
from typing import NoReturn
from urllib.parse import unquote_plus, urlsplit


MAX_INPUT_BYTES = 2_000_000
DEFAULT_MIN_SEEDS = 5
MIN_HOLDOUT = 2
DEFAULT_MIN_LANES = 3
DEFAULT_DRY_SHARE = 0.10
DEFAULT_MIN_EVIDENCE_WORDS = 3  # settable with min_evidence_words
DEFAULT_MIN_WHY_WORDS = 3  # settable with min_why_words
# legal-form words a search may leave off a company name ("Northwind Billing" for "Northwind Billing Inc.")
LEGAL_SUFFIXES = {"inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation", "co", "company",
                  "plc", "gmbh", "ag", "sa", "sas", "srl", "bv", "nv", "pty", "oy", "ab", "as", "kk"}
MAX_NAME_CHARS = 200  # a company name or alias; longer is bad input
UNICODE_DOTS = str.maketrans({"\u3002": ".", "\uff0e": ".", "\uff61": "."})  # read as "." by DNS
FITS = ("yes", "no", "unsure")

LABEL = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
DOMAIN_RE = re.compile(rf"^{LABEL}(?:\.{LABEL})+$")
UNICODE_HOST_IN_TEXT = re.compile(r"(?<![\w-])[^\W_](?:[\w-]*[^\W_])?(?:\.[^\W_](?:[\w-]*[^\W_])?)+")
HOST_IN_TEXT = re.compile(rf"(?<![a-z0-9]){LABEL}(?:\.{LABEL})+(?![a-z0-9-]|\.[a-z0-9])")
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
    print("Next: fix the input to match modes/seeds.md, then run this again.", file=sys.stderr)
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


def scalar(row: dict, key: str, label: str) -> str:
    """A text field: missing is empty (a refusal later); any other type is bad input."""
    value = row.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        fail_input(f"{label} {key} must be text")
    return value.strip()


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


def ascii_host(host: str) -> str:
    """A Unicode host in its ASCII (punycode) spelling, the way current browsers read it, so
    bücher.de is xn--bcher-kva.de and faß.example is xn--fa-hia.example (not fass.example, which
    Python's older idna codec would give). Each label is NFKC-normalized and lowercased, then
    punycoded if it is not ASCII. A host that cannot be encoded is returned unchanged and later
    fails the domain check."""
    if host.isascii():
        return host
    labels = []
    try:
        for label in unicodedata.normalize("NFKC", host).lower().split("."):
            labels.append(label if label.isascii() else "xn--" + label.encode("punycode").decode("ascii"))
    except UnicodeError:
        return host
    return ".".join(labels)


def norm(value: str) -> str:
    """Lowercase ASCII host: no scheme, path, port, user, www. or trailing dot."""
    host = SCHEME_RE.sub("", value.strip().lower().translate(UNICODE_DOTS))
    host = re.split(r"[/?#\s]", host, maxsplit=1)[0]
    host = ascii_host(host.rsplit("@", 1)[-1].split(":", 1)[0].rstrip("."))
    return host[4:] if host.startswith("www.") else host


def valid_domain(domain: str) -> bool:
    return bool(DOMAIN_RE.match(domain))


def words(value: str) -> int:
    return len(re.sub(r"[^\w\s-]", " ", value).split())


def plain(value: str) -> str:
    """NFKC-normalized, case-folded words separated by single spaces, for name matching."""
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.sub(r"[\W_]+", " ", value).split())


def compact(value: str) -> str:
    """Normalized name words joined, so "Holdout One", "holdout-one" and "HoldoutOne" match."""
    return "".join(plain(value).split())


def percent(share: float) -> str:
    return f"{round(share * 100, 1):g}%"


def valid_url(value: str) -> bool:
    try:
        parts = urlsplit(value)
        host = ascii_host((parts.hostname or "").rstrip(".").translate(UNICODE_DOTS))
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and valid_domain(host)


# Public suffixes under a country code that are not a company (acme.co.uk is acme). This is a
# small subset of the Public Suffix List, kept offline. A host with three or more labels under any
# other country code (app.acme.de, app.me.ai) cannot be read offline: the scorer refuses it until
# the operator names the company domain in `company_domains`.
COUNTRY_SUFFIXES = {
    "co.uk", "org.uk", "me.uk", "ltd.uk", "plc.uk", "net.uk", "ac.uk", "gov.uk",
    "com.au", "net.au", "org.au", "edu.au", "gov.au",
    "co.nz", "net.nz", "org.nz", "ac.nz", "govt.nz", "school.nz",
    "co.jp", "ne.jp", "or.jp", "ac.jp", "go.jp",
    "co.in", "net.in", "org.in", "firm.in", "gen.in", "ind.in",
    "co.za", "org.za",
    "com.br", "net.br", "org.br",
    "com.mx", "org.mx", "com.ar", "com.cn", "net.cn", "org.cn",
    "com.sg", "com.hk", "co.kr", "or.kr", "co.il", "org.il", "com.tr",
    "com.ai", "net.ai", "org.ai", "off.ai",
}


class Boundaries:
    """Where one company ends: declared company domains, shared hosts, then a base-domain rule."""

    def __init__(self, shared: set, declared: set) -> None:
        self.shared = sorted(shared, key=len, reverse=True)
        self.declared = sorted(declared, key=len, reverse=True)
        self.ambiguous: set = set()

    def key(self, host: str) -> str:
        for domain in self.declared:
            if host == domain or host.endswith("." + domain):
                return domain
        for parent in self.shared:
            if host == parent:
                return host
            if host.endswith("." + parent):
                return host[: -len(parent) - 1].split(".")[-1] + "." + parent
        labels = host.split(".")
        if len(labels) >= 3 and len(labels[-1]) == 2:
            if ".".join(labels[-2:]) not in COUNTRY_SUFFIXES:
                self.ambiguous.add(host)
                return host  # treat as its own company; the run is refused until declared
            return ".".join(labels[-3:])
        return ".".join(labels[-2:])


class Companies:
    """Hosts as companies: every host has one company key (see Boundaries)."""

    def __init__(self, bounds: Boundaries) -> None:
        self.bounds = bounds
        self.exact: dict[str, str] = {}  # company key -> the host first added for it

    def find(self, host: str):
        """The added host that is the same company as `host`, or None."""
        return self.exact.get(self.bounds.key(host))

    def add(self, host: str) -> None:
        self.exact.setdefault(self.bounds.key(host), host)


class Findings:
    def __init__(self) -> None:
        self.items: list[tuple[str, str, str]] = []

    def add(self, kind: str, wrong: str, fix: str) -> None:
        self.items.append((kind, wrong, fix))

    def kinds(self) -> set:
        return {kind for kind, _, _ in self.items}


def check_seeds(data: dict, shared: Boundaries, found: Findings):
    floor = setting(data, "min_seeds", DEFAULT_MIN_SEEDS, True)
    min_why = setting(data, "min_why_words", DEFAULT_MIN_WHY_WORDS, True)
    seeds = Companies(shared)
    names: dict[str, list] = {}
    generic: set = set()  # seeds whose name is a common word: hosts are checked, the name is not
    for index, row in enumerate(list_of(data, "seeds", dict), start=1):
        tag = f"seed number {index}"
        domain = norm(scalar(row, "domain", tag))
        given = [scalar(row, "name", tag)] + [a.strip() for a in list_of(row, "aliases", str, tag)]
        if any(len(n) > MAX_NAME_CHARS for n in given):
            fail_input(f"{tag} name or alias is over {MAX_NAME_CHARS} characters")
        why = scalar(row, "why", tag)
        is_generic = row.get("generic_name", False)
        if not isinstance(is_generic, bool):
            fail_input(f"{tag} generic_name must be true or false")
        if not domain or not valid_domain(domain):
            found.add("seeds", f"{tag} domain is not a domain", "give the company's domain, like example.com")
            continue
        if seeds.find(domain):
            found.add("seeds", f"duplicate seed {domain}", "list each company once")
            continue
        seeds.add(domain)
        names[domain] = sorted({form for n in given for form in name_forms(n)})
        if is_generic:
            generic.add(domain)
        if words(why) < min_why:
            found.add("seeds", f"seed {domain} has no reason", f"write one line on why it is a good fit (at least {min_why} words, a default)")
    count = len(seeds.exact)
    if count < floor:
        found.add("seeds", f"only {count} seeds (the floor is {floor}, a default)", f"add known-good companies until you have {floor}")

    holdout: list[str] = []
    for index, item in enumerate(list_of(data, "holdout", str), start=1):
        domain = norm(item)
        if not domain or not valid_domain(domain):
            found.add("holdout", f"holdout number {index} is not a domain", "list held-out seeds by domain")
            continue
        seed = seeds.find(domain)
        if not seed:
            found.add("holdout", f"{domain} is held out but is not a seed", "hold out a company listed in seeds, or add it there")
            continue
        if seed in holdout:
            found.add("holdout", f"{domain} is the same company as another holdout", "hold out two different companies")
            continue
        holdout.append(seed)
    if not holdout:
        found.add("holdout", "no holdout", f"hold back at least {MIN_HOLDOUT} seeds and keep them out of every search")
    elif len(holdout) < MIN_HOLDOUT:
        found.add("holdout", f"only {len(holdout)} holdout (need {MIN_HOLDOUT})", f"hold back at least {MIN_HOLDOUT} seeds")
    for domain in holdout:
        if not names.get(domain):
            found.add("holdout", f"held-out seed {domain} has no name",
                      "add its company name (and any other names in aliases) so a search by name is caught")
    off = sorted(d for d in holdout if d in generic)
    if count and holdout and len(holdout) >= count:
        found.add("holdout", "no seed is left as a search input", "hold out some seeds, not all of them")
    return seeds, holdout, names, off


def name_forms(name: str) -> list[str]:
    """The compact name, plus the name without trailing legal-form words when something is left."""
    tokens = plain(name).split()
    forms = {compact(name)}
    while tokens and tokens[-1] in LEGAL_SUFFIXES:
        tokens.pop()
        if tokens:
            forms.add("".join(tokens))
    return [f for f in forms if f]


def name_in(name: str, value: str) -> bool:
    """True when a run of whole words in `value`, joined, is exactly the name: "Acme Health",
    "acme-health" and "AcmeHealth" match "Acme Health"; "Acme Healthcare" does not."""
    tokens = plain(value).split()
    for i in range(len(tokens)):
        joined = ""
        for token in tokens[i:]:
            joined += token
            if joined == name:
                return True
            if len(joined) >= len(name):
                break
    return False


def readings(value: str) -> list[str]:
    """The text as written and URL-decoded (twice), so %2E or %2D cannot hide a host or a name."""
    out = [value.translate(UNICODE_DOTS)]
    for _ in range(2):
        decoded = unquote_plus(out[-1])
        if decoded == out[-1]:
            break
        out.append(decoded)
    return out


def leaks(texts: list[str], holdout: list[str], names: dict, bounds: Boundaries) -> tuple[list[str], list[tuple]]:
    """Holdouts that appear in a lane's search text, as a host of the same company or by name; and
    (host, holdout) pairs where a host may or may not be a declared holdout's company."""
    held = Companies(bounds)
    for domain in holdout:
        held.add(domain)
    # a declared company domain (app.acme.de) may share its company with its parents and their other
    # subdomains (acme.de, www.acme.de); offline the scorer cannot tell, so it asks. Not past a
    # shared platform, a country suffix, or a parent the operator declared or declared a company under
    family = {}
    for domain in holdout:
        if domain not in bounds.declared:
            continue
        base = domain
        while "." in base.split(".", 1)[1]:  # walk up while the parent still has two labels
            parent = base.split(".", 1)[1]
            if (parent in COUNTRY_SUFFIXES
                    or any(parent == s or parent.endswith("." + s) for s in bounds.shared)
                    or any(o != domain and (o == parent or o.endswith("." + parent)) for o in bounds.declared)):
                break
            base = parent
        if base != domain:
            family[domain] = base
    out: list[str] = []
    unsure: list[tuple] = []
    for value in (r for t in texts for r in readings(t)):
        hosts = HOST_IN_TEXT.findall(value.lower())
        hosts += [ascii_host(h) for h in UNICODE_HOST_IN_TEXT.findall(value.lower()) if not h.isascii()]
        for host in (norm(h) for h in hosts):
            # the holdout itself or any subdomain of it, whatever the country-domain rule says
            match = next((d for d in holdout if host == d or host.endswith("." + d)), None)
            if match is None and not any(host == o or host.endswith("." + o) for o in bounds.declared):
                near = next((d for d in family if host == family[d] or host.endswith("." + family[d])), None)
                if near and (host, near) not in unsure:
                    unsure.append((host, near))
                    continue
            if match is None:
                before = set(bounds.ambiguous)
                match = held.find(host)
                bounds.ambiguous.intersection_update(before)  # a search source is not a company row
            if match and match not in out:
                out.append(match)
        for domain in holdout:
            if domain not in out and any(name_in(n, value) for n in names.get(domain, [])):
                out.append(domain)
    return out, [(h, d) for h, d in unsure if d not in out]


def check_lanes(data: dict, holdout: list[str], names: dict, shared: Boundaries, found: Findings) -> list[dict]:
    floor = setting(data, "min_lanes", DEFAULT_MIN_LANES, True)
    lanes: list[dict] = []
    seen_names: list[str] = []
    earlier = Companies(shared)
    for index, row in enumerate(list_of(data, "lanes", dict), start=1):
        tag = f"lane number {index}"  # fixed label: bad-input messages never quote operator text
        name = scalar(row, "name", tag)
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
        leaked, unsure = leaks([text(searched)] + inputs, holdout, names, shared)
        for domain in leaked:
            found.add("holdout", f"held-out seed {domain} is in the search of {label}",
                      "take it out and rerun the lane, or hold out another seed (and record the swap)")
        for host, domain in unsure:
            found.add("holdout", f"{host} in the search of {label} may be the company of held-out seed {domain}",
                      f"if {host} is a separate company, add it to company_domains; if not, take it out and rerun the lane")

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
        for host in hosts:
            earlier.add(host)
        lanes.append({"name": name, "found": hosts, "rows": len(hosts), "new_rows": len(new)})
    # an empty lane is honest history, but it shows nothing: it does not count toward the floor,
    # and an empty last lane cannot show the sweep is dry
    if lanes and not lanes[-1]["rows"]:
        found.add("lanes", f"lane {lanes[-1]['name'] or '(unnamed)'} found no companies, so it cannot show the sweep is dry",
                  "list the companies it returned in found, or end with a lane that returns some")
    productive = sum(1 for lane in lanes if lane["rows"])
    if productive < floor:
        found.add("lanes", f"only {productive} lanes found companies (the floor is {floor}, a default)",
                  f"run {floor} lanes that search in different ways and return companies")
    return lanes


def check_candidates(data: dict, lanes: list[dict], seeds: Companies, exclude: Companies,
                     shared: Boundaries, found: Findings) -> dict:
    rows = list_of(data, "candidates", dict)
    min_quote = setting(data, "min_evidence_words", DEFAULT_MIN_EVIDENCE_WORDS, True)
    if not rows:
        found.add("candidates", "no candidates", "add one row per company the lanes found")
    judged = Companies(shared)
    fit_of: dict[str, str] = {}
    kept = known = 0
    for index, row in enumerate(rows, start=1):
        tag = f"candidate number {index}"
        domain = norm(scalar(row, "domain", tag))
        marked = row.get("kept")
        if marked is not None and not isinstance(marked, bool):
            fail_input("candidate kept must be true or false")
        fit = scalar(row, "fit", tag).lower()
        evidence = row.get("evidence")
        if evidence is not None and not isinstance(evidence, dict):
            fail_input("candidate evidence must be an object with url and quote")
        url, quote = (evidence or {}).get("url"), (evidence or {}).get("quote")
        if any(v is not None and not isinstance(v, str) for v in (url, quote)):
            fail_input("evidence url and quote must be text")
        if not domain or not valid_domain(domain):
            found.add("candidates", f"{tag} domain is not a domain", "give the company's domain, like example.com")
            continue
        if judged.find(domain):
            found.add("candidates", f"duplicate company {domain}", "keep one row per company (a subdomain is the same company)")
            continue
        judged.add(domain)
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
        if not evidence:
            found.add("candidates", f"{domain} is a yes but has no evidence", "add evidence: the page url and the words on it that show fit, or judge it unsure")
            continue
        if not valid_url(text(url)):
            found.add("candidates", f"{domain} evidence url is not a web address", "give the full page address, starting with https://")
        if words(text(quote)) < min_quote:
            found.add("candidates", f"{domain} evidence has no quote of {min_quote} or more words (a default)", "copy the words on that page that show fit")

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


def record_hosts(data: dict) -> set:
    """Every host the record names as a company (seeds, holdouts, exclusions, candidates, lane results).
    Wrong types are skipped here; the checks that follow report them."""
    hosts: set = set()

    def take(value):
        if isinstance(value, str) and norm(value):
            hosts.add(norm(value))

    for key in ("holdout", "exclude"):
        for item in data.get(key) if isinstance(data.get(key), list) else []:
            take(item)
    for key in ("seeds", "candidates"):
        for row in data.get(key) if isinstance(data.get(key), list) else []:
            if isinstance(row, dict):
                take(row.get("domain"))
    for lane in data.get("lanes") if isinstance(data.get("lanes"), list) else []:
        if isinstance(lane, dict) and isinstance(lane.get("found"), list):
            for item in lane["found"]:
                take(item)
    return hosts


def evaluate(data: dict) -> dict:
    found = Findings()
    declared: set = set()
    shared_set = {norm(s) for s in list_of(data, "shared_hosts", str) if norm(s)}
    plain_rule = Boundaries(shared_set, set())
    named = record_hosts(data)
    for index, item in enumerate(list_of(data, "company_domains", str), start=1):
        host = norm(item)
        if not host or not valid_domain(host):
            found.add("domains", f"company_domains entry number {index} is not a domain", "give each company domain, like acme.de")
            continue
        if any(host.endswith("." + d) or d.endswith("." + host) for d in declared):
            found.add("domains", f"company_domains entry number {index} sits under another entry",
                      "list each company's own domain once; a subdomain belongs to its company")
            continue
        # a declaration only settles a boundary the scorer cannot read; it never splits a subdomain off its company
        parent = next((h for h in sorted(named) if host.endswith("." + h) and h not in shared_set), None)
        if parent:
            found.add("domains", f"company_domains entry number {index} sits under {parent}",
                      "remove it; a subdomain of a company already in this record belongs to that company")
            continue
        plain_key = plain_rule.key(host)
        if host not in plain_rule.ambiguous and plain_key != host:
            found.add("domains", f"company_domains entry number {index} is already part of {plain_key}",
                      "remove it; to treat a platform's subdomains as separate companies, list the platform in shared_hosts")
            continue
        declared.add(host)
    shared = Boundaries(shared_set, declared)
    exclude = Companies(shared)
    for index, item in enumerate(list_of(data, "exclude", str), start=1):
        host = norm(item)
        if not host or not valid_domain(host):
            found.add("exclude", f"exclude entry number {index} is not a domain",
                      "give each customer, competitor or do-not-contact company by its domain, like example.com")
            continue
        exclude.add(host)
    dry_limit = setting(data, "dry_share", DEFAULT_DRY_SHARE, False)
    seeds, holdout, names, name_check_off = check_seeds(data, shared, found)
    matched_names = {d: forms for d, forms in names.items() if d not in name_check_off}
    lanes = check_lanes(data, holdout, matched_names, shared, found)
    cands = check_candidates(data, lanes, seeds, exclude, shared, found)

    unclear = sorted(shared.ambiguous)
    for host in unclear[:10]:
        found.add("domains", f"cannot tell which company {host} belongs to (country domains differ)",
                  "add its company domain to company_domains, like acme.de or acme.school.nz")
    if len(unclear) > 10:
        found.add("domains", f"{len(unclear) - 10} more hosts like that", "add their company domains to company_domains too")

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
        found.add("recall", f"holdout seed {domain} {state}: the sweep is too narrow",
                  "widen the lanes or loosen the filter; this holdout has now shaped the search, so move it into "
                  "the inputs, hold out two fresh seeds, and run this again")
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
        "name_check_off": name_check_off,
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
            if result["name_check_off"]:
                print("name check off by choice for: " + ", ".join(result["name_check_off"]) + " (hosts still checked)")
            print("This checks the recorded sweep. It cannot show no market segment was missed.")
        for wrong, fix in zip(wrongs, result["fixes"]):
            print(f"- {wrong} → {fix}")
        print(f"Next: {result['next']}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
