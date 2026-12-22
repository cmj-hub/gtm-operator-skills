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
  2. is open-ended: after any leading context ("Based on its website,") it opens
     with what, which, how or an instruction such as describe or list (unless the
     instruction asks for a yes or no, "Tell me whether ..."), or it asks
     someone to describe the company ("Can you describe ...?"); wording that
     opens neither way passes with a Check: line
  3. lacks the operator's confirmation that it tests one condition

The question is ready to scale only when the last two rounds:
  4. each have at least `min_rows` labelled rows (default 10)
  5. each reach `agreement_floor` (default 1.0, that is 100%)
  6. used the same question version, and it is the question now written
  7. cover different companies (no domain in both rounds; www.x and x are the
     same domain, any other subdomain is its own)
  8. together meet `min_per_label` for each label (default 2)
An `unsure` answer counts as a disagreement. The defaults are settable cut-offs,
not industry facts.

Input (see examples/fit-tune-ready.json):
  {"question": {"text": "...", "yes": "...", "no": "...", "version": "v2", "one_condition": true},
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
CONTRACTIONS = {word + "n't" for word in OPENERS if word not in {"can", "will", "may"}}
CONTRACTIONS.update({"can't", "won't", "shan't"})
# Refuse only on positive evidence. Open words start an open question or an instruction.
QUESTION_WORDS = {"what", "which", "who", "whom", "whose", "why", "where", "when", "how"}
INSTRUCTION_WORDS = {"describe", "explain", "list", "summarize", "summarise", "outline", "tell",
                     "name", "identify", "give", "provide", "let", "answer", "state"}
BINARY_MARKER = re.compile(r"\b(?:whether|yes\s*(?:/|or|-or-)\s*no)\b"
                           r"|\bif\s+(?:this|that|the|it|its|they|their)\b"
                           # "tell me if Acme ...", "let me know if our target ...", but not "if possible"
                           r"|\b(?:tell|know|ask|check|confirm|say)\b[^?.;:]*?\bif\s+"
                           r"(?!(?:possible|so|any|anything|needed|necessary|applicable|relevant|known|available|at)\b)\w",
                           re.I)
ASIDE_WORDS = {"when", "where", "while"}
# "Tell me whether ..." asks for a yes or no, not a description.
BINARY_ASK = re.compile(r"^(?:tell|let|identify|state|answer)\s+(?:me\s+|us\s+)?(?:know\s+)?(?:whether|if)\b")
# A describe-request asks a person to describe the company ("Can you describe what this company
# sells?"). "They" usually means the company, and "tell me whether" is still a yes/no ask, so
# neither is one; a capability question ("Can this platform tell whether ...") has no person subject.
DESCRIBE_REQUEST = re.compile(
    r"^(?:can|could|will|would|may|might)\s+(?:you|we|i|someone|somebody|anyone|anybody|"
    r"the\s+(?:operator|reader|analyst))\s+(?:please\s+)?(?:\w+\s+)?"
    r"(?:describe|explain|list|summari[sz]e|tell|outline|give|provide|name|identify)\b", re.I)
TERMINAL_OR_NOT = re.compile(r"\s+or\s+not\s*([?.!]?)$", re.I)
HOSTNAME = re.compile(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+", re.ASCII)


def question_warnings(text: str) -> List[str]:
    """Surface wording for human review, without trying to parse its meaning."""
    warnings = []
    if question_clause(text.replace("’", "'"))[0] == "undecided":
        warnings.append("the question does not open with is, does, has or can: confirm it is a yes or no question")
    text = TERMINAL_OR_NOT.sub(r"\1", text)
    for word in ("and", "or", "&", "but", "while", "whereas", "yet", "as well as"):
        pattern = re.escape(word) if word == "&" else r"\b" + word + r"\b"
        if re.search(pattern, text, re.I):
            warnings.append(f"the question contains '{word}': confirm it asks one thing")
    if "," in re.sub(r"(?<=\d),(?=\d)", "", text):
        warnings.append("the question contains a comma outside a number: confirm it asks one thing")
    # A preceding word is a simple proxy for a noun, not a grammar judgement.
    for word in ("that", "which", "who"):
        if re.search(r"\b[\w-]+\s+" + word + r"\b", text, re.I):
            warnings.append(f"the question contains '{word}' after a word: confirm it asks one thing")
    return warnings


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
        return dict(text="", yes="", no="", version="", one_condition=False)
    if not isinstance(value, dict):
        fail_input("question must be an object")
    if "one_condition" in value and not isinstance(value["one_condition"], bool):
        fail_input("question.one_condition must be a boolean")
    return dict(one_condition=value.get("one_condition", False),
                text=one_line(value.get("text"), "question.text"),
                yes=one_line(value.get("yes"), "question.yes"),
                no=one_line(value.get("no"), "question.no"),
                version=one_line(value.get("version"), "question.version"))


def read_row(value: object) -> dict:
    if not isinstance(value, dict):
        fail_input("each row must be an object")
    domain = one_line(value.get("domain"), "domain", required=True).lower()
    if domain.endswith("."):
        domain = domain[:-1]
    if domain.startswith("www.") and "." in domain[4:]:
        domain = domain[4:]  # the same website; any other subdomain counts as its own company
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


def question_clause(text: str) -> tuple:
    """Find the clause that decides the question's shape. Clauses start at the text and after each
    comma, colon or semicolon. An auxiliary means yes/no. An instruction (describe, list, tell, give
    ...) is open-ended unless the text asks for a yes or no ("whether", "yes/no") or a yes/no clause
    follows ("Tell me, is this company ...?"). A question word is open-ended unless it starts an
    aside ("When assessing its business,") before a yes/no clause. Anything else is context.
    Returns ("yes/no" | "open" | "undecided", clause)."""
    def words_of(part):
        words = [w.lower() for w in re.findall(r"[A-Za-z']+", part)]
        while words and words[0] == "please":
            words = words[1:]
        return words

    binary = binary_ask(text, BINARY_MARKER)

    def own(words):
        if words[0] in OPENERS | CONTRACTIONS or BINARY_ASK.match(" ".join(words)):
            return "yes/no"
        if words[0] in INSTRUCTION_WORDS:
            return "yes/no" if binary else "instruction"
        if words[0] in QUESTION_WORDS:
            return "question word"
        return None

    segments = re.split(r"[,:;]", text)
    clauses = []  # (words to the end of the text, words in this segment)
    for i in range(len(segments)):
        words = words_of(",".join(segments[i:]))
        if words:
            clauses.append((words, words_of(segments[i])))
    for index, (words, segment) in enumerate(clauses):
        kind = own(words)
        if kind == "yes/no":
            return "yes/no", " ".join(words)
        if kind:
            later = any(own(w) == "yes/no" for w, _ in clauses[index + 1:])
            # a lead-in before a colon ("What I need to know is: does ...") is context too
            lead_in = ":" in text and segment == words_of(text.split(":", 1)[0])
            if later and (kind == "instruction" or lead_in or (len(segment) > 1 and (words[0] in ASIDE_WORDS
                                         # a relative clause mid-sentence (", which may be outdated,")
                                         or (index > 0 and words[0] in {"which", "who", "whose"})))):
                continue
            return "open", " ".join(words)
    return "undecided", text

# An explicit ask for a yes or no, strong enough to outweigh an open question word.
EXPLICIT_BINARY = re.compile(r"\b(?:whether|yes\s*(?:/|or|-or-)\s*no)\b"
                             r"|\b(?:tell|know|ask|check|confirm|say)\b[^?.;:]*?\bif\s+"
                             r"(?!(?:possible|so|any|anything|needed|necessary|applicable|relevant|known|available|at)\b)\w",
                             re.I)


# Words that make a "whether" part of an open or describe request ("explain how it decides whether").
EMBEDDING_WORDS = re.compile(r"\b(?:what|how|which|why|where|who|whom|whose|when|describe|explain|list|"
                             r"summari[sz]e|outline)\b", re.I)


def binary_ask(text: str, marker: "re.Pattern") -> bool:
    """A yes/no marker that is the request itself: no question word or describe verb before it in
    its own clause ("Tell me, based on its website, if ..." counts; "explain how ... whether" does not)."""
    for match in marker.finditer(text):
        clause = re.split(r"[,:;]", text[:match.start()])[-1]
        if not EMBEDDING_WORDS.search(clause):
            return True
    return False


def asks_yes_or_no(text: str, explicit: bool = False) -> bool:
    """A request that still asks for a yes or no: "whether", "yes or no", "tell ... if", or a
    yes/no question after a colon or comma ("Can you tell me: does this company ...?")."""
    text = text.replace("’", "'")
    if binary_ask(text, EXPLICIT_BINARY if explicit else BINARY_MARKER):
        return True
    # "Would you describe this company as a bank?" asks for a category, like "classify ... as".
    if re.search(r"\bdescribe\s+(?!(?:what|how|why|where|who|which|when)\b)[^?,:;]*?\bas\b(?!\s+(?:of|at|well|to|for|if|though|soon|long|far)\b)", text, re.I):
        return True
    segments = [re.findall(r"[A-Za-z']+", part.lower()) for part in re.split(r"[,:;]", text)]
    segments = [words[1:] if words[:1] == ["please"] else words for words in segments]
    # Only clauses after the request itself count ("Based on its website, can you describe ..." has none).
    starts = [i for i, words in enumerate(segments) if words and words[0] in OPENERS | CONTRACTIONS]
    return len(starts) > 1


def question_problems(q: dict) -> List[str]:
    out = []
    if not q["text"]:
        return ["missing question"]
    shape, clause = question_clause(q["text"].replace("’", "'"))
    # an explicit yes/no ask ("whether", "yes or no", "tell me if ...") is positive evidence
    # against an open question, so the open-question refusal stands down for it
    if shape == "open" and not asks_yes_or_no(q["text"], explicit=True):
        out.append("not a yes or no question: it asks what, which or how, or asks for a description")
    elif shape == "yes/no" and DESCRIBE_REQUEST.search(clause) and not asks_yes_or_no(q["text"]):
        out.append("not a yes or no question about the company: it asks someone to describe it")
    if re.search(r"\?\s*\S", q["text"]):
        out.append("text follows the question mark")
    if not q["one_condition"]:
        out.append("the question is not confirmed as one condition")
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
                warnings=question_warnings(question["text"]),
                fixes=[fix_for(r) for r in reasons], next=NEXT_PASS if not reasons else NEXT_FIX)


FIX_RULES = [
    (re.compile(r"^round \d+ tested different question text"), "run two fresh rounds on the current question text"),
    (re.compile(r"^round \d+ lists a domain twice"), "keep one row per company in each round"),
    (re.compile(r"^round \d+ names no question version"), "set question_version on the round"),
    (re.compile(r"^round \d+ has \d+ labelled rows"), "label more rows in that round, or add a fresh batch"),
    (re.compile(r"^round \d+ agreement"), "fix the question from the disagreements, then run a fresh batch"),
    (re.compile(r"^last two rounds used different"), "run two fresh rounds on the current version"),
    (re.compile(r"^the question is not confirmed as one condition"),
     "read it; if it asks one thing set question.one_condition to true, otherwise split it into separate questions"),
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
    (re.compile(r"^text follows the question mark"), "keep one question with nothing after its question mark"),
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
    lines.extend("Check: " + warning for warning in result["warnings"])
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
