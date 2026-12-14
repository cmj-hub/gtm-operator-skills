#!/usr/bin/env python3
"""
score_experiment.py: Refuse a cold-email test that cannot teach anything,
and a readout that claims more than its counts.

The card (before sending) is refused when:

  1. there is no hypothesis
  2. there is no type (list, copy, offer or combined)
  3. nothing is named as changing between the two arms
  4. the sending setup (infrastructure, timing) changes between arms
  5. a list, copy or offer test changes more than one thing, or a thing
     other than its type
  6. the metric is not positive replies per sent (opens and raw replies
     do not count)
  7. the sample floor is under 200 sends per arm (default 300)

A combined test passes, labelled: its result is a hypothesis for the
next single-variable test, not a conclusion.

The readout (both arms' sent and positive_replies) is refused when:

  8. it makes a call before both arms reach the floor, or with no counts
  9. it calls a winner on fewer than 10 positive replies in all
 10. it calls a winner when a two-sided two-proportion z-test gives
     p of 0.05 or more, or when the arms are so uneven that the smaller
     arm expects under 5 positives at the pooled rate (the z-test does
     not hold there)
 11. the call runs against the counts (the other arm is ahead, or "no
     difference" on a significant gap)
 12. the call (a winner or "no difference") claims something the test
     type cannot show (`about`): a list test says nothing about copy, and
     a combined test cannot say which change won or that none did

USAGE:
    python3 score_experiment.py --file gtm/experiment.json [--json]
    python3 score_experiment.py --stdin < gtm/experiment.json

Input JSON (see examples/experiment.json):
    {"hypothesis": "...", "type": "copy", "changes": ["copy"],
     "metric": "positive_reply_rate", "min_sent_per_arm": 300,
     "baseline": {"name": "...", "sent": 640, "positive_replies": 7},
     "variant":  {"name": "...", "sent": 655, "positive_replies": 19},
     "conclusion": "variant wins", "about": ["copy"]}
    conclusion is "variant wins", "baseline wins" or "no difference".

EXIT CODES:
    0   ok (card ready, test running, or a readout the counts support)
    1   refused: every reason reads "- what is wrong → what to change"
    2   bad input (never echoed)

NO network calls. NO LLM. Does not send.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import List, Optional


MAX_INPUT_BYTES = 2_000_000
DEFAULT_FLOOR = 300
HARD_MIN_FLOOR = 200
MIN_POSITIVES = 10
MIN_EXPECTED = 5  # expected positives and non-replies in the smaller arm for the z-test to hold
ALPHA = 0.05

TYPES = {"list", "copy", "offer", "combined"}
CONTENT = {"list", "copy", "offer"}
SETUP = {"infrastructure", "timing"}
METRICS = {"positive_reply_rate", "positive_replies_per_sent"}
CALLS = {"variant wins", "baseline wins", "no difference", "inconclusive"}
MAX_COUNT = 10 ** 12  # larger numbers are not real send counts

NEXT_FIX = "Next: fix the lines above and run this again."

FIXES = [
    ("missing hypothesis", "write one sentence: what change should move positive replies, and why"),
    ("missing type", "set type to list, copy, offer or combined"),
    ("nothing changes", "name the one thing that differs between the arms in changes"),
    ("sending setup changes", "send both arms from the same domains on the same schedule"),
    ("more than one variable", "keep one change; test the other next week"),
    ("changes do not match type", "make changes the same as type (a combined test needs two or more)"),
    ("missing metric", "set metric to positive_reply_rate"),
    ("wrong metric", "judge on positive replies per sent; opens and raw replies mislead"),
    ("sample floor too low", f"set min_sent_per_arm to {HARD_MIN_FLOOR} or more"),
    ("readout needs both arms", "add sent and positive_replies for baseline and variant"),
    ("concluded early", "clear conclusion and keep both arms running to the floor"),
    ("too few positive replies", "call it inconclusive; for a firmer answer, plan a new test with a larger floor set before it starts"),
    ("not significant", "call it no difference; never raise the floor after looking, plan a new test instead"),
    ("arms too uneven", "call it inconclusive; plan a new test with balanced arms sized before it starts"),
    ("too little data", "call it inconclusive; plan a new test with a larger floor set before it starts"),
    ("call contradicts the counts", "make the call the counts support"),
    ("claim outside the test", "claim only what this test varied; test the rest on its own"),
]


def fix_for(reason: str) -> str:
    for prefix, fix in FIXES:
        if reason.startswith(prefix):
            return fix
    return "rewrite that line"


def fail_input(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    print("Next: fix the input to match modes/test.md, then run this again.", file=sys.stderr)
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
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        fail_input("file is not UTF-8 text")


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


def parse_json(text: str) -> dict:
    try:
        data = json.loads(text, parse_constant=reject_constant)  # NaN and Infinity are not numbers here
    except (ValueError, RecursionError):  # JSONDecodeError, and the int-digit limit
        fail_input("invalid JSON")
    if not isinstance(data, dict):
        fail_input("JSON must be an object")
    try:  # JSON allows an escaped lone surrogate; it cannot be printed, so it is bad input
        json.dumps(data, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        fail_input("invalid text in JSON")
    return data


def text_field(data: dict, key: str) -> str:
    value = data.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        fail_input(f"{key} must be text")
    return value.strip()


def word_list(data: dict, key: str, allowed: set) -> List[str]:
    value = data.get(key)
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
        fail_input(f"{key} must be a list of words")
    out = [v.strip().lower() for v in value]
    if any(v not in allowed for v in out):
        fail_input(f"{key} may hold only: {', '.join(sorted(allowed))}")
    return sorted(set(out))


class QuietParser(argparse.ArgumentParser):
    """argparse errors repeat what was typed; this one never echoes input."""

    def error(self, message):  # noqa: D401 - argparse hook
        fail_input("unknown or malformed arguments; see --help")


def reject_constant(name):
    fail_input("invalid JSON")


def arm(data: dict, key: str) -> Optional[dict]:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, dict):
        fail_input(f"{key} must be an object")
    sent, pos = value.get("sent"), value.get("positive_replies")
    for n in (sent, pos):
        if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= MAX_COUNT:
            fail_input(f"{key} needs sent and positive_replies as whole numbers from 0 to {MAX_COUNT}")
    if pos > sent:
        fail_input(f"{key}: positive_replies cannot exceed sent")
    return {"sent": sent, "positive_replies": pos}


def two_proportion_p(a: dict, b: dict) -> float:
    n1, n2 = a["sent"], b["sent"]
    if not n1 or not n2:
        return 1.0
    x1, x2 = a["positive_replies"], b["positive_replies"]
    pooled = (x1 + x2) / (n1 + n2)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    if se == 0:
        return 1.0
    z = (x2 / n2 - x1 / n1) / se
    return math.erfc(abs(z) / math.sqrt(2))


def expected_small_arm(a: dict, b: dict) -> float:
    """The smaller of expected positives and expected non-replies in the smaller arm."""
    n1, n2 = a["sent"], b["sent"]
    if not n1 or not n2:
        return 0.0
    pooled = (a["positive_replies"] + b["positive_replies"]) / (n1 + n2)
    return min(pooled, 1 - pooled) * min(n1, n2)


def rate(a: dict) -> float:
    return a["positive_replies"] / a["sent"] if a["sent"] else 0.0


def check(data: dict) -> dict:
    hypothesis = text_field(data, "hypothesis")
    kind = text_field(data, "type").lower()
    if kind and kind not in TYPES:
        fail_input("type must be list, copy, offer or combined")
    changes = word_list(data, "changes", CONTENT | SETUP)
    metric = text_field(data, "metric").lower()
    floor = data.get("min_sent_per_arm", DEFAULT_FLOOR)
    if isinstance(floor, bool) or not isinstance(floor, int) or floor < 1:
        fail_input("min_sent_per_arm must be a whole number over 0")
    call = text_field(data, "conclusion").lower()
    if call and call not in CALLS:
        fail_input("conclusion must be variant wins, baseline wins, no difference or inconclusive")
    about = word_list(data, "about", CONTENT)
    baseline, variant = arm(data, "baseline"), arm(data, "variant")

    reasons: List[str] = []
    note = ""
    if not hypothesis:
        reasons.append("missing hypothesis")
    if not kind:
        reasons.append("missing type")
    content = [c for c in changes if c in CONTENT]
    setup = [c for c in changes if c in SETUP]
    if not changes:
        reasons.append("nothing changes between the arms")
    if setup:
        reasons.append(f"sending setup changes between arms: {', '.join(setup)}")
    if kind in CONTENT and content:
        if len(content) > 1:
            reasons.append(f"more than one variable: {', '.join(content)}")
        elif content != [kind]:
            reasons.append(f"changes do not match type: type is {kind}, changes is {content[0]}")
    if kind == "combined":
        if content and len(content) < 2:
            reasons.append("changes do not match type: a combined test changes two or more things")
        note = "combined test: the result is a hypothesis for the next single-variable test, not a conclusion"
    if not metric:
        reasons.append("missing metric")
    elif metric not in METRICS:
        reasons.append(f"wrong metric: {metric}")
    if floor < HARD_MIN_FLOOR:
        reasons.append(f"sample floor too low: {floor} sends per arm (minimum {HARD_MIN_FLOOR})")

    stage, readout, suggested = "card", None, ""
    if (baseline is None) != (variant is None):
        reasons.append("readout needs both arms")
    elif baseline is None and call:
        reasons.append("concluded early: no counts recorded for either arm")
    elif baseline and variant:
        p = two_proportion_p(baseline, variant)
        positives = baseline["positive_replies"] + variant["positive_replies"]
        short = [f"{name} {a['sent']} of {floor}" for name, a in (("baseline", baseline), ("variant", variant))
                 if a["sent"] < floor]
        stage = "running" if short else "readout"
        leader = "variant wins" if rate(variant) > rate(baseline) else "baseline wins"
        expected = expected_small_arm(baseline, variant)
        enough = positives >= MIN_POSITIVES and expected >= MIN_EXPECTED
        callable_gap = enough and p < ALPHA
        suggested = "" if short else (leader if callable_gap else ("no difference" if enough else "inconclusive"))
        readout = dict(baseline_rate=round(rate(baseline), 4), variant_rate=round(rate(variant), 4),
                       p_value=round(p, 4), positives=positives)
        if call and short:
            reasons.append(f"concluded early: {', '.join(short)} sends")
        elif call in ("variant wins", "baseline wins"):
            if positives < MIN_POSITIVES:
                reasons.append(f"too few positive replies to call a winner: {positives} (need {MIN_POSITIVES})")
            elif expected < MIN_EXPECTED:
                reasons.append(f"arms too uneven to call a winner: the smaller arm expects "
                               f"{expected:.1f} positives or non-replies (need {MIN_EXPECTED})")
            elif p >= ALPHA:
                reasons.append(f"not significant: p = {p:.2f}")
            elif call != leader:
                reasons.append(f"call contradicts the counts: the counts say {leader}")
        elif call == "no difference" and callable_gap:
            reasons.append(f"call contradicts the counts: the gap is significant (p = {p:.3f}), {leader}")
        elif call == "no difference" and not enough:
            reasons.append(f"too little data to call no difference: {positives} positive replies, "
                           f"smaller arm expects {expected:.1f}")
        if call and call != "inconclusive" and about:
            outside = about if kind == "combined" else [a for a in about if a != kind]
            if outside:
                reasons.append(f"claim outside the test: a {kind or 'untyped'} test cannot show {', '.join(outside)}")

    if reasons:
        nxt = NEXT_FIX
    elif stage == "card":
        nxt = f"Next: run both arms to {floor} sends each, then add the counts and run this again."
    elif stage == "running":
        nxt = f"Next: keep both arms running to {floor} sends each; make no call yet."
    elif not call:
        nxt = f"Next: set conclusion to \"{suggested}\" and run this again."
    else:
        nxt = "Next: log the result and pick next week's one change (/cold-email:cold-email rhythm)."

    return dict(ok=not reasons, stage=stage, min_sent_per_arm=floor, readout=readout,
                suggested_call=suggested, note=note, reasons=reasons,
                fixes=[fix_for(r) for r in reasons], next=nxt)


def format_text(result: dict, data: dict) -> str:
    lines = []
    readout = result["readout"]
    if readout:
        b, v = data["baseline"], data["variant"]
        lines.append(f"baseline {readout['baseline_rate'] * 100:.1f}% ({b['positive_replies']}/{b['sent']}) vs "
                     f"variant {readout['variant_rate'] * 100:.1f}% ({v['positive_replies']}/{v['sent']}), "
                     f"p = {readout['p_value']:.3f}")
    if result["note"]:
        lines.append(f"note: {result['note']}")
    if result["ok"]:
        lines.insert(0, f"ok ({result['stage']}): floor {result['min_sent_per_arm']} sends per arm, "
                        "metric positive replies per sent")
    else:
        lines.append("refused:")
        for reason, fix in zip(result["reasons"], result["fixes"]):
            lines.append(f"- {reason} → {fix}")
    lines.append(result["next"])
    return "\n".join(lines)


def main() -> int:
    parser = QuietParser(
        description="Score a cold-email experiment card and its readout",
        epilog="example: python3 scripts/score_experiment.py --file examples/experiment.json   # exit 0",
    )
    parser.add_argument("--file", help="Path to an experiment JSON file")
    parser.add_argument("--stdin", action="store_true", help="Read the experiment JSON from stdin")
    parser.add_argument("--json", action="store_true", help="Print the result as JSON")
    args = parser.parse_args()

    if args.file and args.stdin:
        fail_input("pass --file or --stdin, not both")
    if args.stdin:
        data = parse_json(read_stdin_text())
    elif args.file:
        data = parse_json(read_text(Path(args.file)))
    else:
        fail_input("pass --file or --stdin")

    result = check(data)
    print(json.dumps(result, indent=2) if args.json else format_text(result, data))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
