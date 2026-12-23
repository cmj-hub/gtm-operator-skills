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
  6. the metric is not positive replies per sent or meetings per sent
     (opens do not count)
  7. there is no baseline rate to size the test
  8. min_sent_per_arm is under the power floor for that rate and lift
     (default lift +50% relative), or under the absolute floor of 200.
     The power floor is n ≈ 7.85·(p1(1−p1)+p2(1−p2))/(p2−p1)², rounded up.
     At 2% to 3% that is 3,823 sends per arm.

A combined test passes, labelled: its result is a hypothesis for the
next single-variable test, not a conclusion.

The readout (both arms' sent and positive_replies, or meetings) is
refused when:

  9. it makes a call before both arms reach the floor, or with no counts
 10. it calls a winner on fewer than 10 successes in all
 11. it calls a winner the beta-binomial read does not support. Each arm
     is Beta(1+successes, 1+sent−successes). The probability is
     P(p_variant ≥ (1+lift)·p_baseline), computed over effective posterior support.
     Variant wins at 0.95 or more. Drop variant / retain control at 0.05 or less, without proving control superiority. Anything else is "no call yet"
     and is a pass.
 12. the call runs against the counts
 13. a winner claims something the test type cannot show (`about`): a
     list test says nothing about copy, and a combined test cannot say
     which change won

USAGE:
    python3 score_experiment.py --file gtm/experiment.json [--json]
    python3 score_experiment.py --stdin < gtm/experiment.json

Input JSON (see examples/experiment.json):
    {"hypothesis": "...", "type": "copy", "changes": ["copy"],
     "metric": "positive_reply_rate", "baseline_rate": 0.02, "lift": 0.5,
     "min_sent_per_arm": 3823,
     "baseline": {"name": "...", "sent": 4000, "positive_replies": 80},
     "variant":  {"name": "...", "sent": 4000, "positive_replies": 160},
     "conclusion": "no call yet", "about": ["copy"]}
    conclusion is "variant wins", "drop variant / retain control", "no call yet" or "inconclusive".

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
# (z_0.025 + z_0.20)^2 ≈ 7.85. Equal-arm, two-sided 0.05, 80% power.
SAMPLE_FACTOR = 7.85
HARD_MIN_FLOOR = 200
DEFAULT_LIFT = 0.5  # +50% relative: detect p2 = 1.5 * p1
ADOPT_AT = 0.95
DROP_AT = 0.05
MIN_POSITIVES = 10
MAX_LIFT = 20.0

TYPES = {"list", "copy", "offer", "combined"}
CONTENT = {"list", "copy", "offer"}
SETUP = {"infrastructure", "timing"}
REPLY_METRICS = {"positive_reply_rate", "positive_replies_per_sent"}
MEETING_METRICS = {"meeting_rate", "meetings_per_sent"}
METRICS = REPLY_METRICS | MEETING_METRICS
WINNERS = {"variant wins", "drop variant / retain control"}
QUIET = {"no call yet", "inconclusive"}
CALLS = WINNERS | QUIET
MAX_COUNT = 10 ** 12  # larger numbers are not real send counts

NEXT_FIX = "Next: fix the lines above and run this again."
NO_CALL = "no call yet"

FIXES = [
    ("missing hypothesis", "write one sentence: what change should move positive replies or meetings, and why"),
    ("missing type", "set type to list, copy, offer or combined"),
    ("nothing changes", "name the one thing that differs between the arms in changes"),
    ("sending setup changes", "send both arms from the same domains on the same schedule"),
    ("more than one variable", "keep one change; test the other next week"),
    ("changes do not match type", "make changes the same as type (a combined test needs two or more)"),
    ("missing metric", "set metric to positive_reply_rate or meetings_per_sent"),
    ("wrong metric", "judge on positive replies per sent or meetings per sent; opens do not count"),
    ("missing baseline rate", "set baseline_rate to the rate you expect before sending, as a proportion such as 0.02"),
    ("lift not detectable", "lower lift so the target rate stays under 100%"),
    ("sample floor too low", "set min_sent_per_arm to the number in that line, chosen before the first send"),
    ("readout needs both arms", "add sent and positive_replies, or sent and meetings, for baseline and variant"),
    ("concluded early", "clear conclusion and keep both arms running to the floor"),
    ("too few positive replies", "call it no call yet; for a firmer answer, plan a new test with a floor set before it starts"),
    ("too few meetings", "call it no call yet; for a firmer answer, plan a new test with a floor set before it starts"),
    ("no call yet", "call it no call yet; variant wins needs P of 0.95 or more, drop variant / retain control needs P of 0.05 or less"),
    ("call contradicts the counts", "make the call the counts support"),
    ("claim outside the test", "claim only what this test varied; test the rest on its own"),
]

_NODES = {}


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


def proportion(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail_input(f"{label} must be a proportion between 0 and 1")
    try:
        rate = float(value)
    except OverflowError:
        fail_input(f"{label} must be a proportion between 0 and 1")
    if not math.isfinite(rate) or rate <= 0.0 or rate >= 1.0:
        fail_input(f"{label} must be a proportion between 0 and 1")
    return rate


def relative_lift(data: dict) -> float:
    if "lift" not in data or data.get("lift") is None:
        return DEFAULT_LIFT
    value = data.get("lift")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail_input("lift must be a number")
    try:
        lift = float(value)
    except OverflowError:
        fail_input("lift must be greater than 0 and at most 20")
    if not math.isfinite(lift) or lift <= 0.0 or lift > MAX_LIFT:
        fail_input("lift must be greater than 0 and at most 20")
    return lift


def required_per_arm(p1: float, p2: float) -> int:
    """Sends per arm to detect p1 vs p2. Rounded up so the plan is not short."""
    diff = p2 - p1
    if diff <= 0.0 or diff * diff == 0.0:
        fail_input("target gap is not representable")
    n = SAMPLE_FACTOR * (p1 * (1.0 - p1) + p2 * (1.0 - p2)) / (diff * diff)
    if not math.isfinite(n) or n > MAX_COUNT:
        fail_input("sample requirement exceeds supported count range")
    return int(math.ceil(n - 1e-9))


def _floor_float(value: float) -> float:
    return 1e-300 if abs(value) < 1e-300 else value


def _fraction(a: float, b: float, x: float) -> float:
    """Lentz continued fraction for the incomplete-beta tail."""
    c = 1.0
    d = 1.0 / _floor_float(1.0 - (a + b) * x / (a + 1.0))
    h = d
    for m in range(1, 1001):
        terms = (
            m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
            -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1)),
        )
        for q in terms:
            d = 1.0 / _floor_float(1.0 + q * d)
            c = _floor_float(1.0 + q / c)
            delta = d * c
            h *= delta
            if q < 0 and abs(delta - 1.0) < 1e-13:
                return h
    raise RuntimeError("incomplete beta did not converge")


def _cdf(x: float, a: float, b: float, log_beta: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(a * math.log(x) + b * math.log1p(-x) - log_beta)
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _fraction(a, b, x) / a
    return 1.0 - front * _fraction(b, a, 1.0 - x) / b


def _nodes(n: int):
    if n in _NODES:
        return _NODES[n]
    out = []
    for i in range(n):
        z = math.cos(math.pi * (i + 0.75) / (n + 0.5))
        derivative = 1.0
        for _ in range(20):
            p = 1.0
            q = 0.0
            for k in range(1, n + 1):
                old = p
                p = ((2 * k - 1) * z * p - (k - 1) * q) / k
                q = old
            derivative = n * (z * p - q) / (z * z - 1.0)
            step = p / derivative
            z -= step
            if abs(step) < 1e-15:
                break
        weight = 2.0 / ((1.0 - z * z) * derivative * derivative)
        out.append((z, weight))
    _NODES[n] = out
    return out


def probability(n_b: int, k_b: int, n_v: int, k_v: int, multiplier: float = 1.5) -> float:
    """P(p_variant >= multiplier * p_baseline) for independent Beta(1, 1) posteriors.

    Deterministic Gauss-Legendre quadrature over posterior support, with
    normalization and refinement checks. Validated up to 10 million per arm.
    """
    if multiplier <= 1.0:
        raise RuntimeError("multiplier must be greater than 1")
    ca, cb = 1.0 + k_b, 1.0 + n_b - k_b
    va, vb = 1.0 + k_v, 1.0 + n_v - k_v
    log_c = math.lgamma(ca) + math.lgamma(cb) - math.lgamma(ca + cb)
    log_v = math.lgamma(va) + math.lgamma(vb) - math.lgamma(va + vb)
    # lgamma subtraction loses precision at still larger counts. Refuse those
    # reads until a separately validated asymptotic implementation is available.
    if max(n_b, n_v) > 10_000_000:
        raise RuntimeError("posterior counts exceed validated range")

    def support(a, b):
        mean = a / (a + b)
        sd = math.sqrt(a * b / ((a + b) ** 2 * (a + b + 1)))
        return max(0.0, mean - 16 * sd), min(1.0, mean + 16 * sd)

    lo, hi = support(ca, cb)
    vlo, vhi = support(va, vb)
    # Split at both posteriors' mass: a narrow variant CDF transition can
    # otherwise fall between nodes even when the control density is resolved.
    points = sorted({lo, hi, *[x / multiplier for x in (vlo, vhi)
                              if lo < x / multiplier < hi]})
    mass = _cdf(hi, ca, cb, log_c) - _cdf(lo, ca, cb, log_c)
    if abs(mass - 1.0) > 1e-6:
        raise RuntimeError("posterior support omits mass")
    last = None
    for n in (32, 64, 128, 256, 512):
        total = normalization = 0.0
        for left, right in zip(points, points[1:]):
            half = (right - left) / 2
            for z, weight in _nodes(n):
                x = left + (z + 1.0) * half
                density = math.exp((ca - 1.0) * math.log(x)
                                   + (cb - 1.0) * math.log1p(-x) - log_c)
                w = weight * half * density
                normalization += w
                total += w * _cdf(1.0 - multiplier * x, vb, va, log_v)
        if abs(normalization - mass) < 1e-6 and last is not None and abs(last - total) < 1e-8:
            return max(0.0, min(1.0, total / normalization))
        last = total
    raise RuntimeError("posterior quadrature did not converge")


def decide(n_b: int, k_b: int, n_v: int, k_v: int, lift: float = DEFAULT_LIFT) -> str:
    """Winner rule on the counts alone. The sample floor is a separate gate."""
    successes = k_b + k_v
    if successes < MIN_POSITIVES or not n_b or not n_v:
        return NO_CALL
    p = probability(n_b, k_b, n_v, k_v, 1.0 + lift)
    rate_b = k_b / n_b
    rate_v = k_v / n_v
    if p >= ADOPT_AT and rate_v > rate_b:
        return "variant wins"
    if p <= DROP_AT:
        return "drop variant / retain control"
    return NO_CALL


def pct(rate: float) -> str:
    text = f"{rate * 100:.4f}".rstrip("0").rstrip(".")
    return text + "%"


def meeting_metric(metric: str) -> bool:
    return metric in MEETING_METRICS


def metric_phrase(metric: str) -> str:
    if meeting_metric(metric):
        return "meetings per sent"
    return "positive replies per sent"


def count_key(metric: str) -> str:
    return "meetings" if meeting_metric(metric) else "positive_replies"


def arm(data: dict, key: str, metric: str) -> Optional[dict]:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, dict):
        fail_input(f"{key} must be an object")
    field = count_key(metric) if metric in METRICS else "positive_replies"
    sent, pos = value.get("sent"), value.get(field)
    for n in (sent, pos):
        if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= MAX_COUNT:
            fail_input(f"{key} needs sent and {field} as whole numbers from 0 to {MAX_COUNT}")
    if pos > sent:
        fail_input(f"{key}: {field} cannot exceed sent")
    return {"sent": sent, "successes": pos}


def rate(a: dict) -> float:
    return a["successes"] / a["sent"] if a["sent"] else 0.0


def check(data: dict) -> dict:
    hypothesis = text_field(data, "hypothesis")
    kind = text_field(data, "type").lower()
    if kind and kind not in TYPES:
        fail_input("type must be list, copy, offer or combined")
    changes = word_list(data, "changes", CONTENT | SETUP)
    metric = text_field(data, "metric").lower()
    lift = relative_lift(data)
    call = text_field(data, "conclusion").lower()
    if call and call not in CALLS:
        fail_input("conclusion must be variant wins, drop variant / retain control, no call yet or inconclusive")
    about = word_list(data, "about", CONTENT)
    baseline, variant = arm(data, "baseline", metric), arm(data, "variant", metric)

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

    planned = None
    target = None
    required = None
    if "baseline_rate" not in data or data.get("baseline_rate") is None:
        reasons.append("missing baseline rate")
    else:
        planned = proportion(data.get("baseline_rate"), "baseline_rate")
        target = planned * (1.0 + lift)
        if target >= 1.0:
            reasons.append(f"lift not detectable: target rate is {pct(target)}")
        else:
            required = required_per_arm(planned, target)

    if "min_sent_per_arm" in data and data.get("min_sent_per_arm") is not None:
        floor = data.get("min_sent_per_arm")
        if isinstance(floor, bool) or not isinstance(floor, int) or not 1 <= floor <= MAX_COUNT:
            fail_input("min_sent_per_arm must be a whole number over 0")
    elif required is None:
        floor = HARD_MIN_FLOOR
    else:
        floor = max(HARD_MIN_FLOOR, required)

    if required is not None and floor < max(HARD_MIN_FLOOR, required):
        need = max(HARD_MIN_FLOOR, required)
        reasons.append(
            f"sample floor too low: {floor} sends per arm "
            f"(need {need} to detect {pct(planned)} vs {pct(target)})"
        )
    elif floor < HARD_MIN_FLOOR:
        reasons.append(f"sample floor too low: {floor} sends per arm (minimum {HARD_MIN_FLOOR})")

    powered = required is not None and floor >= max(HARD_MIN_FLOOR, required)
    stage, readout, suggested = "card", None, ""
    if (baseline is None) != (variant is None):
        reasons.append("readout needs both arms")
    elif baseline is None and call:
        reasons.append("concluded early: no counts recorded for either arm")
    elif baseline and variant:
        successes = baseline["successes"] + variant["successes"]
        short = [f"{name} {a['sent']} of {floor}" for name, a in (("baseline", baseline), ("variant", variant))
                 if a["sent"] < floor]
        reached = not short
        stage = "readout" if reached else "running"
        posterior = None
        if baseline["sent"] and variant["sent"]:
            try:
                posterior = probability(baseline["sent"], baseline["successes"],
                                        variant["sent"], variant["successes"], 1.0 + lift)
            except RuntimeError:
                fail_input("could not compute the read")
        posterior_call = decide(baseline["sent"], baseline["successes"],
                                variant["sent"], variant["successes"], lift)
        suggested = posterior_call if reached and powered else NO_CALL
        readout = dict(baseline_rate=round(rate(baseline), 4), variant_rate=round(rate(variant), 4),
                       p_lift=None if posterior is None else round(posterior, 4),
                       lift=lift, successes=successes, call=suggested)
        stated = NO_CALL if call in QUIET else call
        if call in WINNERS and not reached:
            reasons.append(f"concluded early: {', '.join(short)} sends")
        elif call in WINNERS:
            noun = "meetings" if meeting_metric(metric) else "positive replies"
            if successes < MIN_POSITIVES:
                reasons.append(f"too few {noun} to call a winner: {successes} (need {MIN_POSITIVES})")
            elif stated != posterior_call and posterior_call in WINNERS:
                reasons.append(f"call contradicts the counts: the counts say {posterior_call}")
            elif stated != posterior_call:
                if posterior is None:
                    reasons.append("no call yet: an arm has no sends")
                else:
                    reasons.append(
                        f"no call yet: P(variant at least {1.0 + lift:g}x baseline) is {posterior:.2f}"
                    )
        elif stated == NO_CALL and reached and powered and posterior_call in WINNERS:
            reasons.append(f"call contradicts the counts: the counts say {posterior_call}")
        if call in WINNERS and about:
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
    elif suggested == NO_CALL or call in QUIET:
        nxt = "Next: no call yet. Log it, and do not make this the default."
    else:
        nxt = "Next: log this screening result. Consequential adoption requires the assigned-person D1 rule, prior sensitivity check and passed frozen D2 confirmation; see test mode."

    return dict(ok=not reasons, stage=stage, min_sent_per_arm=floor, required_per_arm=required,
                baseline_rate=planned, lift=lift, multiplier=1.0 + lift,
                count_key=count_key(metric) if metric in METRICS else "positive_replies",
                readout=readout, suggested_call=suggested, note=note, reasons=reasons,
                fixes=[fix_for(r) for r in reasons], next=nxt)


def format_text(result: dict, data: dict) -> str:
    lines = []
    readout = result["readout"]
    if readout:
        field = result["count_key"]
        b, v = data["baseline"], data["variant"]
        p_text = "n/a" if readout["p_lift"] is None else f"{readout['p_lift']:.3f}"
        lines.append(
            f"baseline {readout['baseline_rate'] * 100:.1f}% ({b[field]}/{b['sent']}) vs "
            f"variant {readout['variant_rate'] * 100:.1f}% ({v[field]}/{v['sent']}), "
            f"P(variant at least {result['multiplier']:g}x baseline) = {p_text}"
        )
        lines.append(readout["call"])
    if result["note"]:
        lines.append(f"note: {result['note']}")
    phrase = metric_phrase(text_field(data, "metric").lower())
    if result["ok"]:
        lines.insert(0, f"ok ({result['stage']}): floor {result['min_sent_per_arm']} sends per arm, "
                        f"metric {phrase}")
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
    print(json.dumps(result, indent=2) if args.json else format_text(result, data))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
