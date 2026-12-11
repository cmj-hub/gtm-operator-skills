#!/usr/bin/env python3
"""Check a yes/no fit question against the operator's labels before it runs on a whole list.

Stdlib only. No network. No model call. Any cheap yes/no classifier can produce
the answers; this scorer only checks how often they agree with the operator.

  python3 scripts/score_tune.py --file gtm/fit-tune.json
  python3 scripts/score_tune.py --stdin --json

The draft holds one question and a list of rounds. Each round is a batch of
rows (about ten) with the classifier's answer and the operator's label.

The question is refused when it:
  1. is missing, or has no yes or no description (or the two are the same)
  2. is not answerable yes or no (opens with which, what, how many ...)
  3. asks about two things at once

The question is ready to scale only when the last two rounds:
  4. each have at least `min_rows` labelled rows (default 10)
  5. each reach `agreement_floor` (default 1.0, that is 100%)
  6. used the same question version, and it is the question now written
  7. cover different companies (no domain in both rounds)
  8. together meet `min_per_label` for each label (default 2)
An `unsure` answer counts as a disagreement. The defaults are settable cut-offs,
not industry facts.

Input (see examples/fit-tune-ready.json):
  {"question": {"text": "...", "yes": "...", "no": "...", "version": "v2"},
   "min_rows": 10, "agreement_floor": 1.0, "min_per_label": 2,
   "rounds": [{"question_version": "v1",
               "rows": [{"domain": "a.example", "answer": "yes",
                         "probability": 0.9, "label": "no"}]}]}
`answer` is yes, no or unsure. `label` is yes or no; leave it null until the
operator has labelled the row. A round may give `question` (the text used)
instead of `question_version`.

Exit codes: 0 ready to scale, 1 refused, 2 unreadable input (never echoed).
Each refusal line reads `- what is wrong → what to change`; the last line is
`Next: ...`. Nothing here sends, buys or writes anywhere.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import List


MAX_INPUT_BYTES = 2_000_000
MAX_TEXT = 2_000
DEFAULT_MIN_ROWS = 10
DEFAULT_FLOOR = 1.0
DEFAULT_MIN_PER_LABEL = 2
ANSWERS = {"yes", "no", "unsure"}
LABELS = {"yes", "no"}

OPENERS = {"is", "are", "was", "were", "does", "do", "did", "has", "have", "had",
           "can", "could", "will", "would", "should", "might", "may", "must"}
# A conservative syntax gate, not a natural-language parser. Mask only bounded
# noun phrases, never an entire suffix that could contain another predicate.
TWO_THINGS = [
    re.compile(r"\b(?:and|or)\b|&", re.I),
    re.compile(r"\b(?:as well as|but|while|whereas|yet)\b", re.I),
    re.compile(r"\b(?:a|an|the)\s+[\w-]+\s+(?:that|which|who)\b", re.I),
    re.compile(r"\?.*\?"),
]
PAIRED_GROUP = re.compile(
    r"\b(?:to|for|of|with|between)\s+both\s+[\w-]+\s+and\s+[\w-]+(?=[?.!,;]|$)", re.I)
EXCLUSION = re.compile(
    r",\s*not\s+(?:a|an|the)\s+[\w-]+"
    r"(?:\s+or\s+(?:a|an|the)\s+[\w-]+)*(?=[?.!,;]|$|\s+(?:and|or)\b)", re.I)
# Capitalization cannot distinguish a place from a predicate such as
# ISO-certified. Only mask named compounds, with a boundary after the name.
COMPOUND_LOCATIONS = (
    "Trinidad and Tobago", "Bosnia and Herzegovina", "Antigua and Barbuda",
    "Saint Kitts and Nevis", "Saint Vincent and the Grenadines",
    "Sao Tome and Principe", "São Tomé and Príncipe",
    "Turks and Caicos Islands", "Wallis and Futuna",
)
LOCATION_NAME = re.compile(
    r"\b(?:in|within)\s+(?:" + "|".join(re.escape(name) for name in COMPOUND_LOCATIONS)
    + r")(?=[?.!,;]|$|\s+(?:and|or)\b)", re.I)
READER_SUBJECT = re.compile(r"^\S+\s+(?:you|we|I)\b", re.I)
# A bounded shared category immediately after a supply verb. Do not mask
# arbitrary suffixes or noun/verb pairs elsewhere in the question.
SUPPLY_VERBS = r"provide|provides|sell|sells|offer|offers"
CATEGORY_PHRASE = re.compile(
    r"\b(?:" + SUPPLY_VERBS + r")\s+"
    r"[\w-]+\s+and\s+(?!(?:" + SUPPLY_VERBS + r")\b)[\w-]+(?:\s+advisory)?"
    r"\s+(?:services|software|products)\b", re.I)
CONTRACTIONS = {word + "n't" for word in OPENERS if word not in {"can", "will", "may"}}
CONTRACTIONS.update({"can't", "won't", "shan't"})
CLAUSE_AFTER_PUNCTUATION = re.compile(
    r"[.:]\s*(?:" + "|".join(sorted(OPENERS | CONTRACTIONS))
    + r"|what|which|who|where|when|why|how)\b", re.I)
# Requests can address arbitrary people, not just a fixed list of pronouns.
# Keep direct questions about a company's capabilities available.
INDIRECT_REQUEST = re.compile(
    r"^(?:can|could|will|would|should|may|might)\s+"
    r"(?!(?:this|that|the)\s+(?:company|business|firm|organization)\b)"
    r".+?\s+(?:describe|explain|list|summari[sz]e|tell|outline)\b", re.I)
TERMINAL_OR_NOT = re.compile(r"\s+or\s+not\s*([?.!]?)$", re.I)
HOSTNAME = re.compile(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+", re.ASCII)


def compound_question(text: str) -> bool:
    if re.search(r"\?\s*\S|;", text) or CLAUSE_AFTER_PUNCTUATION.search(text):
        return True
    # A simple exclusion describes the no case. Leave subsequent conjunctions
    # and clauses visible, including those without another auxiliary.
    predicate = TERMINAL_OR_NOT.sub(r"\1", text)
    predicate = EXCLUSION.sub("", predicate)
    # Outside a bounded exclusion, commas can coordinate predicates without
    # another auxiliary. Ask for a rewrite rather than guess the grammar.
    predicate = re.sub(r"(?<=\d),(?=\d)", "", predicate)
    if "," in predicate:
        return True
    predicate = PAIRED_GROUP.sub("customer group", predicate)
    predicate = LOCATION_NAME.sub("in location", predicate)

    # Recognize conventional noun compounds with a shared category head. Do
    # not assume arbitrary words around a conjunction are nouns rather than
    # verbs: that would hide shared-auxiliary predicates again.
    predicate = CATEGORY_PHRASE.sub("category", predicate)
    return any(pattern.search(predicate) for pattern in TWO_THINGS)


NEXT_FIX = "Next: fix the lines above, run the question on a fresh batch, and run this again."
NEXT_PASS = ("Next: run this question over the full list, then run the ICP field check "
             "(score) on gtm/qualify.json before any paid lookup.")
TIGHTEN = "tighten the yes/no description for this case"


def fail_input(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    print("Next: correct the input or arguments and run this again; use --help for usage.",
          file=sys.stderr)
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


def decode(raw: bytes, what: str) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        fail_input(f"{what} is not UTF-8 text")


def read_stdin_text() -> str:
    raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        fail_input("input is too large")
    return decode(raw, "input")


def parse_json(text: str) -> dict:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        fail_input("invalid JSON")
    if not isinstance(data, dict):
        fail_input("JSON must be an object")
    return data


def one_line(value: object, name: str, required: bool = False) -> str:
    """Optional text. Wrong type, control characters or a huge value is bad input."""
    if value is None:
        if required:
            fail_input(f"{name} is required")
        return ""
    if not isinstance(value, str):
        fail_input(f"{name} must be text")
    if len(value) > MAX_TEXT or re.search(r"[\x00-\x1f\x7f]", value):
        fail_input(f"{name} must be one short line of text")
    return value.strip()


def number(data: dict, key: str, default, whole: bool):
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail_input(f"{key} must be a number")
    if whole:
        if not isinstance(value, int) or value < 1:
            fail_input(f"{key} must be a whole number of 1 or more")
    elif not 0 < value <= 1:
        fail_input(f"{key} must be over 0 and at most 1")
    return value


def read_question(data: dict) -> dict:
    value = data.get("question")
    if value is None:
        return dict(text="", yes="", no="", version="")
    if not isinstance(value, dict):
        fail_input("question must be an object")
    return dict(text=one_line(value.get("text"), "question.text"),
                yes=one_line(value.get("yes"), "question.yes"),
                no=one_line(value.get("no"), "question.no"),
                version=one_line(value.get("version"), "question.version"))


def read_row(value: object) -> dict:
    if not isinstance(value, dict):
        fail_input("each row must be an object")
    domain = one_line(value.get("domain"), "domain", required=True).lower()
    if domain.endswith("."):
        domain = domain[:-1]
    if not domain:
        fail_input("each row needs a domain")
    if len(domain) > 253 or not HOSTNAME.fullmatch(domain):
        fail_input("domain must be a hostname without a scheme, path or port")
    answer = one_line(value.get("answer"), "answer", required=True).lower()
    if answer not in ANSWERS:
        fail_input("answer must be yes, no or unsure")
    label = one_line(value.get("label"), "label").lower()
    if label and label not in LABELS:
        fail_input("label must be yes or no, or empty until labelled")
    prob = value.get("probability")
    if prob is not None and (isinstance(prob, bool) or not isinstance(prob, (int, float))
                             or not 0 <= prob <= 1):
        fail_input("probability must be a number from 0 to 1")
    return dict(domain=domain, answer=answer, label=label, probability=prob)


def read_rounds(data: dict) -> List[dict]:
    value = data.get("rounds")
    if value is None:
        return []
    if not isinstance(value, list):
        fail_input("rounds must be a list")
    rounds = []
    for item in value:
        if not isinstance(item, dict):
            fail_input("each round must be an object")
        rows = item.get("rows")
        if not isinstance(rows, list):
            fail_input("each round needs a rows list")
        version = one_line(item.get("question_version"), "question_version")
        text = one_line(item.get("question"), "question")
        rounds.append(dict(version=version, text=text, rows=[read_row(r) for r in rows]))
    return rounds


def question_problems(q: dict) -> List[str]:
    out = []
    if not q["text"]:
        return ["missing question"]
    words = re.findall(r"[A-Za-z']+", q["text"].replace("’", "'"))
    if not words or words[0].lower() not in OPENERS | CONTRACTIONS:
        out.append("not a yes or no question: it does not open with is, does, has or can")
    if READER_SUBJECT.search(q["text"]) or INDIRECT_REQUEST.search(q["text"]):
        out.append("not a yes or no question about the company: it addresses the reader")
    if compound_question(q["text"]):
        out.append("asks about two things at once")
    if not q["yes"]:
        out.append("missing yes description")
    if not q["no"]:
        out.append("missing no description")
    if q["yes"] and q["yes"].lower() == q["no"].lower():
        out.append("yes and no descriptions are the same")
    return out


def summarise(index: int, rnd: dict) -> dict:
    labelled = [r for r in rnd["rows"] if r["label"]]
    agree = sum(1 for r in labelled if r["answer"] == r["label"])
    misses = [dict(domain=r["domain"], answered=r["answer"], labelled=r["label"])
              for r in labelled if r["answer"] != r["label"]]
    return dict(index=index, version=rnd["version"] or rnd["text"], used_text=not rnd["version"],
                labelled=len(labelled), unlabelled=len(rnd["rows"]) - len(labelled), agree=agree,
                agreement=(agree / len(labelled)) if labelled else 0.0, disagreements=misses)


def question_identity(rnd: dict, question: dict) -> tuple:
    """Resolve supported references to the current question before comparing."""
    if rnd["version"]:
        if rnd["version"] == question["version"] and (
                not rnd["text"] or rnd["text"] == question["text"]):
            return ("current",)
        return ("version", rnd["version"])
    if rnd["text"] and rnd["text"] == question["text"]:
        return ("current",)
    return ("text", rnd["text"])


def pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def check(data: dict) -> dict:
    question = read_question(data)
    min_rows = number(data, "min_rows", DEFAULT_MIN_ROWS, whole=True)
    floor = number(data, "agreement_floor", DEFAULT_FLOOR, whole=False)
    min_per_label = number(data, "min_per_label", DEFAULT_MIN_PER_LABEL, whole=True)
    rounds = read_rounds(data)
    summary = [summarise(i + 1, r) for i, r in enumerate(rounds)]

    reasons = question_problems(question)
    last = list(zip(summary, rounds))[-2:]
    balance = dict(yes=0, no=0)

    if not rounds:
        reasons.append("no rounds yet")
    elif len(rounds) < 2:
        reasons.append("only 1 round: two clean rounds in a row are needed")
    for s, r in last:
        n = s["index"]
        domains = [x["domain"] for x in r["rows"]]
        if len(set(domains)) != len(domains):
            reasons.append(f"round {n} lists a domain twice: label each company once")
        if not s["version"]:
            reasons.append(f"round {n} names no question version")
        if r["text"] and r["text"] != question["text"]:
            reasons.append(f"round {n} tested different question text from the current question")
        if s["labelled"] < min_rows:
            reasons.append(f"round {n} has {s['labelled']} labelled rows (need {min_rows})")
        if s["labelled"] and s["agreement"] + 1e-9 < floor:
            reasons.append(f"round {n} agreement {pct(s['agreement'])} is under the floor of {pct(floor)}")
        for x in r["rows"]:
            if x["label"]:
                balance[x["label"]] += 1
    if len(last) == 2:
        (s1, r1), (s2, r2) = last
        identity1 = question_identity(r1, question)
        identity2 = question_identity(r2, question)
        if s1["version"] and s2["version"] and identity1 != identity2:
            reasons.append("last two rounds used different question versions "
                           f"({s1['version']} and {s2['version']})")
        elif s2["version"] and identity2 != ("current",):
            current = question["text"] if s2["used_text"] else question["version"]
            if not current and not s2["used_text"]:
                reasons.append("the question is missing its current version")
            elif s2["version"] != current:
                if s2["used_text"]:
                    reasons.append("the question text changed after the last round: "
                                   "the last two rounds tested an older wording")
                else:
                    reasons.append(f"the question is {current} but the last two rounds tested {s2['version']}")
        shared = {x["domain"] for x in r1["rows"]} & {x["domain"] for x in r2["rows"]}
        if shared:
            reasons.append(f"round {s2['index']} repeats {plural(len(shared), 'domain')} from round "
                           f"{s1['index']}: use fresh companies each round")
        for word in ("no", "yes"):
            if balance[word] < min_per_label:
                reasons.append(f"only {plural(balance[word], word + ' label')} in the last two rounds "
                               f"(need {min_per_label})" + (": a batch of only yeses cannot show false positives"
                                                            if word == "no" else ""))

    return dict(ok=not reasons, question=question, min_rows=min_rows, agreement_floor=floor,
                rounds=summary, balance=balance, min_per_label=min_per_label, reasons=reasons,
                fixes=[fix_for(r) for r in reasons], next=NEXT_PASS if not reasons else NEXT_FIX)


FIX_RULES = [
    (re.compile(r"^round \d+ tested different question text"), "run two fresh rounds on the current question text"),
    (re.compile(r"^round \d+ lists a domain twice"), "keep one row per company in each round"),
    (re.compile(r"^round \d+ names no question version"), "set question_version on the round"),
    (re.compile(r"^round \d+ has \d+ labelled rows"), "label more rows in that round, or add a fresh batch"),
    (re.compile(r"^round \d+ agreement"), "fix the question from the disagreements, then run a fresh batch"),
    (re.compile(r"^last two rounds used different"), "run two fresh rounds on the current version"),
    (re.compile(r"^the question (is|text changed)"), "run two fresh rounds on the question as written, or set question.version"),
    (re.compile(r"^round \d+ repeats"), "label a fresh batch of companies"),
    (re.compile(r"^only \d+ no label"), "add likely-no companies to the batch (lenders, vendors, lookalikes)"),
    (re.compile(r"^only \d+ yes label"), "add likely-yes companies to the batch"),
    (re.compile(r"^only 1 round"), "run and label a second batch on the same version"),
    (re.compile(r"^no rounds"), "run the question on 10 rows, label the same 10, and add the round"),
    (re.compile(r"^missing question"), "write one yes/no question about one company in question.text"),
    (re.compile(r"^missing yes description"), "say in question.yes what makes the answer yes"),
    (re.compile(r"^missing no description"), "say in question.no what makes the answer no"),
    (re.compile(r"^yes and no descriptions are the same"), "describe yes and no differently"),
    (re.compile(r"^not a yes or no question about the company"), "ask directly about the company, not the reader"),
    (re.compile(r"^not a yes or no question"), "rewrite it as a question that opens with is, does, has or can"),
    (re.compile(r"^asks about two things"), "split it into two questions and tune each on its own"),
]


def fix_for(reason: str) -> str:
    for pattern, fix in FIX_RULES:
        if pattern.search(reason):
            return fix
    return "rewrite that line"


def format_text(result: dict) -> str:
    q = result["question"]
    lines = ["ok: the question is tuned" if result["ok"] else "refused: the question is not ready to scale"]
    if q["text"]:
        lines.append(f"Question: {q['text']}")
        if q["yes"]:
            lines.append(f"yes: {q['yes']}")
        if q["no"]:
            lines.append(f"no: {q['no']}")
    for s in result["rounds"]:
        label = f" ({s['version']})" if s["version"] and not s["used_text"] else ""
        extra = f", {s['unlabelled']} unlabelled" if s["unlabelled"] else ""
        lines.append(f"round {s['index']}{label}: {s['labelled']} labelled, {s['agree']} agree "
                     f"({pct(s['agreement'])}){extra}")
        for d in s["disagreements"]:
            lines.append(f"- {d['domain']}: answered {d['answered']}, labelled {d['labelled']} → {TIGHTEN}")
    if not result["ok"]:
        lines.append("refused:")
        for reason, fix in zip(result["reasons"], result["fixes"]):
            lines.append(f"- {reason} → {fix}")
    lines.append(result["next"])
    return "\n".join(lines)


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        fail_input("invalid arguments; use --help for usage")


def main() -> int:
    parser = SafeArgumentParser(
        description="Check a yes/no fit question against the operator's labels before scaling it",
        epilog="example: python3 scripts/score_tune.py --file examples/fit-tune-ready.json   # exit 0",
    )
    parser.add_argument("--file", help="Path to the fit-tune JSON (gtm/fit-tune.json)")
    parser.add_argument("--stdin", action="store_true", help="Read the JSON object from stdin")
    parser.add_argument("--json", action="store_true", help="Print the result as one JSON object")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    if args.file and args.stdin:
        fail_input("pass --file or --stdin, not both")
    if args.stdin:
        data = parse_json(read_stdin_text())
    elif args.file:
        data = parse_json(read_text(Path(args.file)))
    else:
        fail_input("pass --file or --stdin")

    result = check(data)
    print(json.dumps(result, indent=2) if args.json else format_text(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
