#!/usr/bin/env python3
"""
clean_names.py — Turn merge-field names into the name a person would say aloud.

Reads a send list (CSV or JSONL, the same input contract as score_list.py) and
cleans two columns when they exist:

    first_name   "DR MATTHEW" -> "Matthew"; "Smith, John" -> "John"
    company      "ACME HOLDINGS, LLC" -> "Acme Holdings"

For each row it reports the original, the cleaned value, and `ok` or `hold`
with a reason. A hold is a value the script could not clean with confidence:
it is never guessed and the row is never dropped. The email column is never
changed. last_name is read only as a clue (Last, First order; a company that
is really the contact's own name).

Deterministic rules. Zero dependencies. Python 3.8+. No network. No LLM.

USAGE:
    python3 clean_names.py --file gtm/send-list.csv
    python3 clean_names.py --file prospects.jsonl --json
    python3 clean_names.py --file gtm/send-list.jsonl --write   # also writes
        send-list.names.jsonl: every input field, plus first_name_clean,
        company_clean, name_status and name_hold_reason (existing columns refused)
    python3 clean_names.py --stdin < gtm/send-list.jsonl
    python3 clean_names.py --file gtm/send-list.csv --acronym-max 4
    (--input is the old name for --file; --format json is the same as --json)

Columns (header names are case-insensitive): email (required), first_name
and/or company (at least one), last_name (optional clue).

EXIT CODES:
    0   every value cleaned (or already fine)
    1   at least one hold; each reads
        "- row N (field): reason → fix by hand or drop the merge field"
    2   bad input (never echoed)
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Tuple


MAX_INPUT_BYTES = 20_000_000
DEFAULT_ACRONYM_MAX = 3
DEFAULT_COMPOUND_MAX_WORDS = 2  # given words, not counting particles such as "del"
OK, HOLD = "ok", "hold"

HONORIFICS = {"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "professor", "sir", "madam",
              "rev", "fr", "hon"}
# Trailing only. "MD" is also Muhammad's short form, so it is never stripped from the front.
POSTNOMINALS = {"jr", "sr", "ii", "iii", "iv", "phd", "md", "mba", "cpa", "esq", "dds",
                "dvm", "rn", "pmp", "cfa", "pe", "msc", "bsc", "mph"}
# Ordinals can identify a fund or company when business context is present.
# Keep this exception separate from credentials and personal Jr/Sr suffixes.
COMPANY_ORDINALS = {"ii", "iii", "iv"}
COMMERCIAL_WORDS = {"capital", "fund", "funds", "group", "holdings", "solutions",
                    "technologies", "consulting", "services", "foods", "company"}
PARTICLES = {"de", "del", "della", "di", "da", "van", "von", "der", "den", "la", "le", "du",
             "dos", "das", "bin", "ibn", "al", "el", "st"}
SMALL_WORDS = {"a", "an", "and", "at", "by", "de", "der", "for", "in", "la", "le", "of", "on",
               "or", "the", "to", "van", "von", "y"}

# Match department phrases without banning their individual words as names.
ROLE_PHRASES = {("customer", "success"), ("human", "resources"),
                ("business", "development")}

# A word here in a first-name field means the field holds a role or a company.
ROLE_WORDS = {
    "ceo", "cfo", "cto", "coo", "cmo", "cro", "vp", "svp", "evp", "president", "founder",
    "cofounder", "owner", "partner", "director", "manager", "head", "chief", "officer",
    "recruiter", "team", "sales", "support", "info", "admin", "office", "hello", "contact",
    "marketing", "billing", "help", "hr", "careers", "jobs", "accounts", "accounting",
    "inc", "llc", "ltd", "limited", "corp", "corporation", "co", "company", "gmbh", "plc",
    "group", "holdings", "solutions", "technologies", "consulting", "services",
}
# Shared vocabulary for standalone and compound given-name checks.
# Exact confirmed surnames remain exempt in supported surname positions.
COMPOUND_ROLE_WORDS = ROLE_WORDS | {
    "executive", "assistant", "customer", "service", "talent", "acquisition",
    "recruiting", "operations", "finance", "administrator", "department", "desk",
    "reception", "partnerships", "procurement", "purchasing", "engineering", "legal",
    "people", "success", "growth", "lead", "coordinator", "specialist",
}
COMPOUND_PARTICLES = PARTICLES | {"do", "ben"}
FIRST_PLACEHOLDERS = {"n/a", "na", "none", "null", "unknown", "test", "tbd", "customer",
                      "friend", "there", "user", "-", "--", "?"}
COMPANY_PLACEHOLDERS = {"n/a", "na", "none", "null", "unknown", "test", "tbd", "self",
                        "self employed", "self-employed", "freelance", "freelancer",
                        "independent", "stealth", "stealth startup", "confidential", "-", "--", "?"}

LEGAL_SUFFIXES = {
    "inc", "incorporated", "llc", "llp", "lp", "pllc", "ltd", "limited", "corp",
    "corporation", "co", "gmbh", "ag", "sa", "sas", "sarl", "srl", "bv", "nv", "plc",
    "pty", "pte", "pvt", "sdn", "bhd", "oy", "ab", "kg", "kk", "ulc",
}

# Match only complete trailing suffixes, including dotted letters separated by
# spaces. A word boundary prevents removing suffixes embedded in real words.
LEGAL_SUFFIX_RE = re.compile(
    r"(?<![\w'’\-.])(?:" + "|".join(
        re.escape(k) + r"\.?|" + r"\.\s*".join(k) + r"\.?"
        for k in sorted(LEGAL_SUFFIXES, key=lambda k: (-len(k), k))
    ) + r")[.,;()\s]*$", re.IGNORECASE)

DOMAIN_RE = re.compile(r"^(?:https?://)?(?:www\.)?[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?:[/?#]\S*)?$",
                       re.IGNORECASE)
TAGLINE_RE = re.compile(r"\s*\|\s*|\s+[-–—]\s+|\s*:\s+|:$")
VOWELS = set("aeiouyAEIOUY")

NEXT_OK = "Next: score the list (/cold-email:cold-email list) or write the first touch (/cold-email:cold-email write)."
NEXT_FIX = "Next: fix the held rows by hand, or drop the merge field for them, then run this again."
HOLD_FIX = "fix by hand or drop the merge field"

Result = Tuple[str, str, str]  # cleaned, status, reason


def fail_input(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    print("Next: check the input, arguments and output destination using --help, then run this again.", file=sys.stderr)
    raise SystemExit(2)


# ----------------------------------------------------------------------------
# Loading (same contract as score_list.py)
# ----------------------------------------------------------------------------

def read_text(path: Path) -> str:
    try:
        if not path.is_file():
            fail_input("cannot read input file")
        if path.stat().st_size > MAX_INPUT_BYTES:
            fail_input("input file is too large")
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        fail_input("input file is not UTF-8 text")
    except OSError:
        fail_input("cannot read input file")
    return ""  # unreachable


def read_stdin_text() -> str:
    raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        fail_input("input is too large")
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        fail_input("input is not UTF-8 text")
    return ""  # unreachable


def normalized_headers(keys: List[str]) -> List[str]:
    header = [k.strip().lower() for k in keys]
    if len(header) != len(set(header)):
        fail_input("duplicate normalized column names")
    return header


def json_object(pairs: list) -> dict:
    # Decode pairs before a dict can erase an exact duplicate JSON key.
    header = normalized_headers([k for k, _ in pairs])
    return dict(zip(header, (v for _, v in pairs)))


def load_rows(path: Optional[Path], text: Optional[str] = None) -> Tuple[List[Dict[str, str]], List[str]]:
    """Return (rows, header). Keys are lower-cased. With `text` (stdin), JSONL is
    detected by a leading '{'."""
    if text is None:
        text = read_text(path)
        is_jsonl = path.suffix.lower() in (".jsonl", ".ndjson")
    else:
        is_jsonl = text.lstrip().startswith("{")
    if is_jsonl:
        rows: List[Dict[str, str]] = []
        header: List[str] = []
        for n, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line, object_pairs_hook=json_object)
            except (ValueError, RecursionError):
                fail_input(f"line {n}: bad JSON")
            if not isinstance(obj, dict):
                fail_input(f"line {n}: JSON must be an object")
            if any(v is not None and not isinstance(v, str) for v in obj.values()):
                fail_input(f"line {n}: values must be strings or null")
            # Reject lone surrogates even in unused fields before any output.
            json.dumps(obj, ensure_ascii=False).encode("utf-8")
            row = {k.strip().lower(): "" if v is None else v for k, v in obj.items()}
            for k in row:
                if k not in header:
                    header.append(k)
            rows.append(row)
        return rows, header

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        fail_input("CSV has no header row")
    header = normalized_headers(reader.fieldnames)
    rows = []
    for raw in reader:
        row = {}
        for k, v in raw.items():
            if k is None:
                continue  # extra cells beyond the header
            row[k.strip().lower()] = v if isinstance(v, str) else ""
        rows.append(row)
    return rows, header


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------

def key_of(token: str) -> str:
    """Lower-case a token with its periods, commas and brackets removed, in NFC with
    one apostrophe form, so imported fields compare alike."""
    token = unicodedata.normalize("NFC", token).replace("\u2019", "'")
    return re.sub(r"[.,()]", "", token).lower()


def hold(reason: str) -> Result:
    return "", HOLD, reason


def ok(value: str) -> Result:
    return value, OK, ""


def is_single_case(token: str) -> bool:
    return token == token.upper() or token == token.lower()


def post_key(token: str) -> str:
    """Normalize credential dots, keeping personal suffixes distinct from initials."""
    key = token.lower().strip(".,")
    undotted = key.replace(".", "")
    if undotted in POSTNOMINALS - COMPANY_ORDINALS - {"jr", "sr"}:
        return undotted
    return key


def is_postnominal_part(part: str) -> bool:
    words = part.split()
    return bool(words) and all(post_key(t) in POSTNOMINALS for t in words)


def title_token(token: str, company_word: bool = False) -> Optional[str]:
    """Normal case for a single-case name token; None when the casing is a guess."""
    out = []
    for piece in re.split(r"([-’'])", token.lower()):
        if piece in ("-", "’", "'"):
            out.append(piece)
        elif company_word and piece in {"machine", "machinery"}:
            out.append(piece.capitalize())
        elif piece.startswith("mac") and len(piece) >= 6:
            return None  # MacDonald or Mackenzie: the source does not say
        elif piece.startswith("mc") and len(piece) > 3:
            out.append("Mc" + piece[2:].capitalize())
        else:
            out.append(piece.capitalize())
    return "".join(out)


def valid_name_letters(text: str, separators: str) -> bool:
    """Marks extend a letter sequence; they cannot start one after a separator."""
    in_letters = False
    for char in text:
        if char.isalpha():
            in_letters = True
        elif unicodedata.category(char).startswith("M"):
            if not in_letters:
                return False
        elif char in separators:
            in_letters = False
        else:
            return False
    return bool(text) and in_letters


# ----------------------------------------------------------------------------
# First names
# ----------------------------------------------------------------------------

def clean_first_name(raw: str, last_name: str = "",
                     compound_max_words: int = DEFAULT_COMPOUND_MAX_WORDS) -> Result:
    result = _clean_first_name(raw, last_name, compound_max_words)
    # Removing a title, a comma part or a surname can leave a placeholder ("Dr. Unknown").
    if result[1] == OK and result[0].lower() in FIRST_PLACEHOLDERS:
        return hold("placeholder, not a name")
    return result


def _clean_first_name(raw: str, last_name: str = "",
                      compound_max_words: int = DEFAULT_COMPOUND_MAX_WORDS) -> Result:
    text = unicodedata.normalize("NFC", " ".join((raw or "").split()))
    if not text:
        return hold("empty")
    if text.lower() in FIRST_PLACEHOLDERS:
        return hold("placeholder, not a name")
    if not valid_name_letters(text.strip(" .,'’-"), " .,'’-"):
        return hold("digits or symbols in the name")

    phrase_words = [key_of(t) for t in re.split(r"[\s,\-]+", text)]
    if any(tuple(phrase_words[i:i + len(phrase)]) == phrase
           for phrase in ROLE_PHRASES for i in range(len(phrase_words))):
        return hold("a department in the name field")

    # Inspect the entire field before choosing a comma component.
    if any(LEGAL_SUFFIX_RE.search(part.strip()) for part in text.split(",")):
        return hold("a role or company in the name field")
    # Compare the surname clue in the same form as the name: NFC, and without a
    # generational suffix or credential ("Smith Jr." is the surname Smith).
    last_words = unicodedata.normalize("NFC", (last_name or "").replace(",", " ")).lower().split()
    while len(last_words) > 1 and post_key(last_words[-1]) in POSTNOMINALS:
        last_words.pop()
    last = " ".join(last_words)
    # Write the clue with the apostrophe the name uses, so "O'Neil" matches "O’Neil".
    last = last.replace("’", "'").replace("'", "’") if "’" in text else last.replace("’", "'")
    parts = [p.strip() for p in text.split(",")]
    parts = [p for p in parts if p]
    # Only trailing credential components are safe to discard. An interior
    # credential must not turn an unclear three-part name into "Last, First".
    while len(parts) > 1 and is_postnominal_part(parts[-1]):
        parts.pop()
    if not parts:
        return hold("empty after removing titles")
    if len(parts) > 2:
        return hold("more than one comma, order unclear")
    # Exempt only an exact surname in a supported surname position. Other
    # components, including roles after the surname, still get inspected.
    surname_words = last.split()
    role_parts = []
    for part in parts:
        part_words = part.split()
        while len(part_words) > 1 and post_key(part_words[-1]) in POSTNOMINALS:
            part_words.pop()
        if last:
            if len(parts) == 2 and " ".join(part_words).lower() == last:
                part_words = []
            elif len(part_words) > len(surname_words) and " ".join(part_words[-len(surname_words):]).lower() == last:
                part_words = part_words[:-len(surname_words)]
        role_parts.extend(re.split(r"[\s,\-]+", " ".join(part_words)))
    if any(key_of(token) in COMPOUND_ROLE_WORDS for token in role_parts):
        return hold("a role or company in the name field")
    if len(parts) == 2:
        # "Last, First" unless the last_name column says the other way round.
        def bare(part):  # the component without a trailing suffix or credential
            words = part.split()
            while len(words) > 1 and post_key(words[-1]) in POSTNOMINALS:
                words.pop()
            return " ".join(words).lower()

        right_is_surname = bool(last) and bare(parts[1]) == last
        left_has_title = key_of(parts[0].split()[0]) in HONORIFICS
        if left_has_title and not right_is_surname:
            return hold("title conflicts with comma order, order unclear")
        chosen = parts[0] if right_is_surname else parts[1]
    else:
        chosen = parts[0]

    words = chosen.split()
    while len(words) > 1 and key_of(words[0]) in HONORIFICS:
        words.pop(0)
    while len(words) > 1 and post_key(words[-1]) in POSTNOMINALS:
        words.pop()

    keys = [key_of(t) for t in words]
    if len(words) == 1 and (keys[0] in HONORIFICS or post_key(words[0]) in POSTNOMINALS):
        return hold("only a title, no name")
    if keys[0] in COMPOUND_ROLE_WORDS:
        return hold("a role or company in the name field")

    given = words[0].strip(".,")
    letters = given.replace(".", "")
    components = re.split(r"['’\-]", given)
    if len(components) > 1 and all(sum(c.isalpha() for c in part) == 1
           and any(c.lower() != c.upper() for c in part) for part in components):
        return hold("initials, not a given name")
    if "." in given or (len(letters) <= 1 and any(c.lower() != c.upper() for c in letters)):
        return hold("a bare initial, not a name" if len(words) == 1 else "starts with an initial")
    if len(words) > 1 and last and given.lower() == last:
        return hold("first word matches the last name column, order unclear")
    if len(words) > 1 and given.lower() in PARTICLES and not (last and " ".join(words[1:]).lower() == last):
        return hold("starts with a name particle, so the given name is unclear")
    if not all(valid_name_letters(p, "") for p in re.split(r"['’\-]", given)):
        return hold("digits or symbols in the name")

    # Remove only an exact confirmed surname tail before counting given words.
    # The order and initial checks above still inspect the original first word.
    if (surname_words and len(words) > len(surname_words)
            and " ".join(words[-len(surname_words):]).lower() == last):
        words = words[:-len(surname_words)]

    # A separate surname makes a short field of name-shaped words a compound
    # given name. Preserve every word and apply the existing casing checks.
    if (last and len(words) >= 2
            and sum(word.lower() not in COMPOUND_PARTICLES for word in words) <= compound_max_words
            and all(word.lower() != last for word in words)
            and not any(part.lower() in set(re.split(r"[\s\-]+", last))
                        for word in words for part in re.split(r"[\-]", word))
            and " ".join(words[1:]).lower() != last):
        if any(key_of(part) in COMPOUND_ROLE_WORDS
               for word in words for part in re.split(r"[-'’]", word)):
            return hold("a role or department in the name field")
        cleaned_words = []
        for index, word in enumerate(words):
            if not valid_name_letters(word, "-'’"):
                return hold("digits or symbols in the name")
            if word.lower() in COMPOUND_PARTICLES:
                if index == 0 or index == len(words) - 1:
                    return hold("name particle outside the given name")
                cleaned_words.append(word.lower())
                continue
            cleaned, status, reason = clean_first_name(word)
            if status == HOLD:
                return hold(reason)
            cleaned_words.append(cleaned)
        return ok(" ".join(cleaned_words))

    # A surname column accounts for the complete tail, not arbitrary middle
    # words. Comma order already selects the given-name component above.
    if len(words) > 1 and (not last or " ".join(words[1:]).lower() != last):
        return hold("unaccounted words after the given name")

    if is_single_case(given):
        if len(given) <= 2 and any(c.lower() != c.upper() for c in given):
            return hold("two letters in one case could be initials or a nickname")
        fixed = title_token(given)
        if fixed is None:
            return hold("not sure of the casing (Mac prefix)")
        return ok(fixed)
    if given[0].islower():
        return hold("not sure of the casing (odd capitals)")
    if "-" in given:
        given = "-".join(p[:1].upper() + p[1:] if p.islower() else p for p in given.split("-"))
    return ok(given)


# ----------------------------------------------------------------------------
# Company names
# ----------------------------------------------------------------------------

def looks_like_domain(text: str) -> bool:
    return " " not in text and bool(DOMAIN_RE.match(text))


def person_key(first: str, last: str) -> List[str]:
    def tokens(text: str) -> List[str]:
        return [k for k in (key_of(t) for t in text.replace(",", " ").split())
                if k and k not in HONORIFICS and k not in POSTNOMINALS]

    given, surname = tokens(first), tokens(last)
    # A full first-name field can already contain the surname, at either end
    # for the supported "First Last" and "Last, First" formats.
    if surname and (given[:len(surname)] == surname or given[-len(surname):] == surname):
        return given
    return given + surname


def strip_legal_suffixes(words: List[str]) -> List[str]:
    text = re.sub(r"(?:^|\s)[.,;]+$", "", " ".join(words)).rstrip(",; ")
    while text:
        match = LEGAL_SUFFIX_RE.search(text)
        if not match:
            break
        if re.search(r"(?:^|\s)[^\W\d_]\.\s*$", text[:match.start()]):
            break  # The suffix is the tail of a larger spaced dotted acronym.
        prefix = text[:match.start()].rstrip(",; .(")
        connector = re.search(r"(?:^|\s)(?:&|\+|and)$", prefix, re.I)
        if re.sub(r"[^a-z]", "", match.group().lower()) == "co" and connector:
            before = prefix[:connector.start()].split()
            if before and key_of(before[-1]) in LEGAL_SUFFIXES:
                text = prefix[:connector.start()].rstrip(",; .(")  # "GmbH & Co. KG" is one legal form
                continue
            break  # "Smith & Co" is the name, not a suffix
        text = prefix
    return text.rstrip(",;:-").split()


def is_acronym(token: str, acronym_max: int) -> bool:
    if any(c.isdigit() or c == "&" for c in token):
        return True
    letters = "".join(c for c in unicodedata.normalize("NFC", token) if c.isalpha())
    if letters.lower() in {"co", "bros"}:
        return False  # "Smith & Co", "Quill Bros" are words, not acronyms
    if not letters:
        return True
    if len(letters) <= acronym_max and letters.lower() not in SMALL_WORDS:
        return True
    # The consonant heuristic only knows ASCII vowels. Other alphabets and
    # accented words use the Unicode length rule above, then normal casing.
    return letters.isascii() and len(letters) <= 2 * acronym_max and not (set(letters) & VOWELS)


def fix_all_caps(words: List[str], acronym_max: int) -> Optional[List[str]]:
    out = []
    for i, tok in enumerate(words):
        if "-" in tok:
            fixed_parts = fix_all_caps(tok.split("-"), acronym_max)
            if fixed_parts is None:
                return None
            out.append("-".join(fixed_parts))
            continue
        low = key_of(tok)
        if is_acronym(tok, acronym_max) and not (low in SMALL_WORDS and i > 0):
            out.append(tok)
        elif low in SMALL_WORDS and i > 0:
            out.append(tok.lower())
        else:
            wrapped = re.fullmatch(r"([^\w]*)(.*?)([^\w]*)", tok)
            prefix, core, suffix = wrapped.groups()
            fixed = title_token(core, company_word=True)
            if fixed is None:
                return None
            out.append(prefix + re.sub(r"(['’])S$", r"\1s", fixed) + suffix)
    return out


def clean_company(raw: str, first_name: str = "", last_name: str = "",
                  acronym_max: int = DEFAULT_ACRONYM_MAX) -> Result:
    text = unicodedata.normalize("NFC", " ".join((raw or "").split()))
    if not text:
        return hold("empty")
    if looks_like_domain(text):
        return hold("a bare domain, not a company name")
    if text.lower() in COMPANY_PLACEHOLDERS:
        return hold("placeholder, not a company name")

    head = TAGLINE_RE.split(text, maxsplit=1)
    if not head[0].strip():
        return hold("empty after removing the tagline")
    # Normalize connector spacing only when it introduces the protected Co name.
    company_head = re.sub(r"\s*([&+])\s*(?=Co\b)", r" \1 ", head[0], flags=re.I)
    words = company_head.split()
    stripped_words = strip_legal_suffixes(words)
    had_legal_suffix = (stripped_words != words and
                        bool(LEGAL_SUFFIX_RE.search(" ".join(words))))
    business_context = (had_legal_suffix or
                        any(key_of(t) in COMMERCIAL_WORDS for t in stripped_words))

    def personal_credential(tokens: List[str]) -> bool:
        if len(tokens) < 2:
            return False
        tail = post_key(tokens[-1])
        return (tail in POSTNOMINALS and
                not (tail in COMPANY_ORDINALS and business_context))

    keys = [key_of(t) for t in words]
    if len(words) > 1 and keys[0] in HONORIFICS:
        return hold("looks like a person's name (title)")
    if personal_credential(words):
        return hold("looks like a person's name (credential)")

    before_suffixes = " ".join(words)
    words = stripped_words
    # Suffix matching can consume a closing parenthesis whose opener remains
    # in the brand text. Never approve that broken merge field.
    for opener, closer in ("()", "[]"):
        depth = 0
        for char in " ".join(words):
            if char == opener:
                depth += 1
            elif char == closer:
                depth -= 1
                if depth < 0:
                    return hold("unbalanced parentheses after removing the legal suffix")
        if depth:
            return hold("unbalanced parentheses after removing the legal suffix")
    keys = [key_of(t) for t in words]
    if len(words) > 1 and keys[0] in HONORIFICS:
        return hold("looks like a person's name (title)")
    if personal_credential(words):
        return hold("looks like a person's name (credential)")
    if not words:
        return hold("empty after removing the legal suffix")
    if " ".join(words) != before_suffixes and all(key_of(t) in SMALL_WORDS for t in words):
        return hold("only function words after removing the legal suffix")
    name = " ".join(words).strip()
    if re.search(r"(?:^|\s)(?:co|bros)\.$", name, re.I):
        name = name[:-1]  # "Smith & Co." and "Quill Bros." end in an abbreviation, not stray punctuation
        words = name.split()
    if not name:
        return hold("empty after removing the legal suffix or punctuation")
    # A closing bracket already passed the balance check above ("Acme (UK)").
    if ((unicodedata.category(name[-1])[0] in {"P", "S"} and name[-1] not in ")]")
            or name.split()[-1].lower() in {"and", "or"}):
        return hold("ends in a connector or punctuation")
    if name.lower() in COMPANY_PLACEHOLDERS:
        return hold("placeholder, not a company name")
    if looks_like_domain(name):
        return hold("a bare domain, not a company name")

    contact = person_key(first_name, last_name)
    if len(contact) >= 2:
        bare = person_key(name, "")
        if sorted(bare) == sorted(contact):
            return hold("looks like a person's name (the contact's own)")

    given, given_status, _ = clean_first_name(first_name, last_name)
    surname = person_key(last_name, "")
    # An unsafe greeting can still supply evidence for a conservative company
    # hold. Compare known endpoints without approving unaccounted middle words.
    if given_status != OK and surname:
        given_parts = person_key(first_name, "")
        if given_parts[:len(surname)] == surname:
            given_parts = given_parts[len(surname):]
        if given_parts:
            given, given_status, _ = clean_first_name(given_parts[0])
    bare = person_key(name, "")
    # Known endpoints identify the contact even when middle names differ.
    # Extra words after the surname remain company extensions, not middles.
    if (given_status == OK and surname and len(bare) >= 1 + len(surname)
            and bare[0] == key_of(given.split()[0]) and bare[-len(surname):] == surname):
        return hold("looks like a person's name (the contact's own)")

    letters = [c for c in name if c.isalpha()]
    if letters and all(c.isupper() for c in letters):
        fixed = fix_all_caps(name.split(), acronym_max)
        if fixed is None:
            return hold("not sure of the casing (Mac prefix)")
        name = " ".join(fixed)
    return ok(name)



# ----------------------------------------------------------------------------
# Rows
# ----------------------------------------------------------------------------

def clean_rows(rows: List[Dict[str, str]], header: List[str], acronym_max: int,
               compound_max_words: int = DEFAULT_COMPOUND_MAX_WORDS) -> List[dict]:
    has_first = "first_name" in header
    has_company = "company" in header
    results = []
    for i, r in enumerate(rows, start=1):
        item: dict = {"row": i, "email": r.get("email", "")}
        if has_first:
            raw = r.get("first_name", "")
            cleaned, status, reason = clean_first_name(raw, r.get("last_name", ""), compound_max_words)
            item["first_name"] = dict(original=raw, cleaned=cleaned, status=status, reason=reason)
        if has_company:
            raw = r.get("company", "")
            cleaned, status, reason = clean_company(raw, r.get("first_name", ""), r.get("last_name", ""), acronym_max)
            item["company"] = dict(original=raw, cleaned=cleaned, status=status, reason=reason)
        results.append(item)
    return results


def held_fields(item: dict) -> List[Tuple[str, dict]]:
    return [(f, item[f]) for f in ("first_name", "company") if f in item and item[f]["status"] == HOLD]


def summarise(results: List[dict]) -> dict:
    hold_rows = sum(1 for it in results if held_fields(it))
    return {
        "rows": len(results),
        "ok_rows": len(results) - hold_rows,
        "hold_rows": hold_rows,
        "results": results,
        "next": NEXT_FIX if hold_rows else NEXT_OK,
    }


def format_text(name: str, summary: dict) -> str:
    results = summary["results"]
    lines = [
        f"# Name cleaning — {name}",
        "",
        f"Rows: {summary['rows']} | ok: {summary['ok_rows']} | hold: {summary['hold_rows']}",
    ]
    changed = []
    for it in results:
        for f in ("first_name", "company"):
            v = it.get(f)
            if v and v["status"] == OK and v["cleaned"] != v["original"]:
                changed.append(f'- row {it["row"]} ({f}): "{v["original"]}" → "{v["cleaned"]}"')
    if changed:
        lines += ["", "## Cleaned"] + changed
    held = [(it, f, v) for it in results for f, v in held_fields(it)]
    if held:
        lines += ["", "## Held for review"]
        for it, f, v in held:
            shown = f' "{v["original"]}"' if v["original"] else ""
            lines.append(f'- row {it["row"]} ({f}{shown}): {v["reason"]} → {HOLD_FIX}')
    lines += ["", summary["next"]]
    return "\n".join(lines)


def write_names(path: Path, rows: List[Dict[str, str]], results: List[dict]) -> Path:
    reserved = {"first_name_clean", "company_clean", "name_status", "name_hold_reason"}
    if any(reserved.intersection(row) for row in rows):
        fail_input("reserved output columns already exist; rename them before --write")
    out_path = Path(f"{path.with_suffix('')}.names.jsonl")
    # Stage a complete file, then publish without replacing any existing entry.
    # A hard link is atomic and refuses files, directories and dangling symlinks.
    staged = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=out_path.parent,
                                         prefix=".names-", delete=False) as fh:
            staged = Path(fh.name)
            for r, it in zip(rows, results):
                held = held_fields(it)
                row = dict(r)
                if "first_name" in it:
                    row["first_name_clean"] = it["first_name"]["cleaned"]
                if "company" in it:
                    row["company_clean"] = it["company"]["cleaned"]
                row["name_status"] = HOLD if held else OK
                row["name_hold_reason"] = "; ".join(f"{f}: {v['reason']}" for f, v in held)
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        os.link(staged, out_path)
    finally:
        if staged is not None:
            staged.unlink()
    return out_path


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        fail_input("invalid command arguments; use --help")


def run_main() -> int:
    parser = SafeArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="example: python3 scripts/clean_names.py --file /path/to/your-private-input.csv --json",
    )
    parser.add_argument("--file", dest="input", metavar="PATH", default=None, help="Send list (.csv or .jsonl)")
    parser.add_argument("--input", dest="input", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--stdin", action="store_true", help="Read the list (CSV or JSONL) from stdin")
    parser.add_argument("--json", action="store_true", help="Print one JSON object")
    parser.add_argument("--format", default="text", choices=["text", "json"])
    parser.add_argument("--acronym-max", default=str(DEFAULT_ACRONYM_MAX), metavar="N",
                        help=f"Keep acronyms up to N Unicode letters, or 2*N ASCII consonants (default N={DEFAULT_ACRONYM_MAX})")
    parser.add_argument("--compound-max-words", default=str(DEFAULT_COMPOUND_MAX_WORDS), metavar="N",
                        help=f"Maximum compound given-name words, not counting particles, with a separate surname (default {DEFAULT_COMPOUND_MAX_WORDS})")
    parser.add_argument("--write", action="store_true", help="Write <input>.names.jsonl with the cleaned values")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    if not re.fullmatch(r"[0-9]{1,2}", args.acronym_max) or not 1 <= int(args.acronym_max) <= 10:
        fail_input("--acronym-max must be a whole number from 1 to 10")
    acronym_max = int(args.acronym_max)
    if not re.fullmatch(r"[0-9]{1,2}", args.compound_max_words) or int(args.compound_max_words) < 2:
        fail_input("--compound-max-words must be a whole number from 2 to 99")
    compound_max_words = int(args.compound_max_words)

    if args.input and args.stdin:
        fail_input("pass --file or --stdin, not both")
    if args.stdin:
        if args.write:
            fail_input("--write needs --file (it writes next to the input)")
        path = Path("stdin")
        rows, header = load_rows(None, read_stdin_text())
    elif args.input:
        path = Path(args.input)
        rows, header = load_rows(path)
    else:
        fail_input("pass --file or --stdin")
    if "email" not in header:
        fail_input("list needs an 'email' column")
    if "first_name" not in header and "company" not in header:
        fail_input("list needs a 'first_name' or 'company' column")
    if not rows:
        fail_input("list has no rows")

    results = clean_rows(rows, header, acronym_max, compound_max_words)
    summary = summarise(results)

    if args.json or args.format == "json":
        report = json.dumps(summary, indent=2, ensure_ascii=False)
    else:
        report = format_text(path.name, summary)
    report.encode(sys.stdout.encoding or "utf-8")

    if args.write:
        write_names(path, rows, results)
        print("Wrote cleaned names next to the input.", file=sys.stderr)
    print(report)

    return 1 if summary["hold_rows"] else 0


def main() -> int:
    try:
        return run_main()
    except (OSError, UnicodeError, ValueError, RecursionError, csv.Error):
        fail_input("cannot process input or create output; check text and destination")


if __name__ == "__main__":
    sys.exit(main())
