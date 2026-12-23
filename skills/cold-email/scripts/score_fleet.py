#!/usr/bin/env python3
"""
score_fleet.py: Weekly keep / fix / cancel / promote / buy plan for a
cold-email sending fleet.

Gives every sending domain one verdict from what was measured, in this
order, and stops at the first that applies:

  WARMING / RESERVE      not sending to prospects yet; not judged
  BURNED                 on a blocklist (at any age or volume)
  AUTH_FIX               SPF, DKIM or DMARC incomplete: fixable, never cancelled
  CHECK_AUTH             auth not confirmed: run the deliverability mode first
  TOO_YOUNG              under the age floor (default 30 days) or undated
  NEEDS_DATA             sent, replies or bounces missing (unknown is not zero)
  LOW_SAMPLE             under the send floor (default 200 sends)
  BOUNCE_SAMPLE          bounce rate high, too few bounces classified (default 30)
  LIST_PROBLEM           most bounces are recipients that do not exist
  BURNED                 most bounces are the receiver refusing the sender
  MIXED                  both, in between
  HEALTHY                reply rate at or over the floor (default 1%)
  PLACEMENT_TEST         replies low, no seed placement test with a control yet
  BURNED                 this domain lands in spam, the control does not
  COPY_PROBLEM           this domain and the control both land in spam
  NOT_DELIVERABILITY     lands in the inbox and still gets no replies

With `daily_target` and `per_domain_daily` it then plans capacity.
Only active domains that are neither burned nor waiting on a fix
count as usable now. It promotes warmed reserves that pass auth and are
not blocklisted, credits domains warming or under repair against the
buy (never a domain with missing counts), and buys the rest. Any gap left today is reported even when the
buy is zero. A burned domain whose cancel would leave the fleet short
becomes HOLD_CANCEL (cut its volume, cancel once a replacement carries
sends), unless it is on a blocklist. A reserve or warm-up domain on a
blocklist or with failed auth gets that verdict, never RESERVE.

`proposed_cancel` lists the domains the operator means to cancel; any
that is not BURNED is refused with its verdict.

The floors are defaults, not industry facts. Set your own under
`thresholds`: min_age_days, min_sent, min_classified_bounces,
reply_floor, bounce_ceiling, placement_floor, sender_share_burned,
sender_share_list.

USAGE:
    python3 score_fleet.py --file gtm/fleet.json [--json]
    python3 score_fleet.py --stdin < gtm/fleet.json

Input JSON (see examples/fleet.json):
    {"as_of": "2026-12-10", "daily_target": 400, "per_domain_daily": 20,
     "proposed_cancel": ["old.example"],
     "domains": [{"domain": "a.example", "status": "active",
                  "first_send": "2026-09-01" (or "age_days": 100),
                  "sent": 900, "replies": 11, "bounces": 14,
                  "bounces_recipient": 9, "bounces_sender": 3,
                  "auth": {"spf": true, "dkim": true, "dmarc": true},
                  "blocklisted": false,
                  "placement_inbox": 0.82, "control_inbox": 0.88}]}
    status is active (default), reserve (warmed, not in campaigns) or
    warmup. auth may also be "pass", "fail" or "unknown". Placement
    values are the share of seed inboxes that got the test (0 to 1).

EXIT CODES:
    0   no domain needs action and capacity covers the target
    1   action needed: every line reads "- what is wrong → what to change"
    2   bad input (never echoed)

Plans only. NO network calls. NO LLM. Cancels, buys and moves nothing.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from pathlib import Path
from typing import List, Optional


MAX_INPUT_BYTES = 2_000_000
MAX_DOMAINS = 5_000
MAX_COUNT = 10 ** 12  # larger numbers are not real fleet counts

SHARES = {"reply_floor", "bounce_ceiling", "placement_floor", "sender_share_burned", "sender_share_list"}
DEFAULTS = {
    "min_age_days": 30,
    "min_sent": 200,
    "min_classified_bounces": 30,
    "reply_floor": 0.01,
    "bounce_ceiling": 0.03,
    "placement_floor": 0.7,
    "sender_share_burned": 0.5,
    "sender_share_list": 0.25,
}
STATUSES = {"active", "reserve", "warmup"}
UNUSABLE_UNTIL_FIXED = {"AUTH_FIX", "CHECK_AUTH", "NEEDS_DATA"}
NO_ACTION = {"WARMING", "RESERVE", "TOO_YOUNG", "LOW_SAMPLE", "HEALTHY"}

NEXT_OK = "Next: run this again next week; score Monday's send list first (/cold-email:cold-email list)."
NEXT_FIX = "Next: fix the lines above and run this again."


def fail_input(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    print("Next: fix the input to match modes/fleet.md, then run this again.", file=sys.stderr)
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


# ---------------- validation ----------------
class QuietParser(argparse.ArgumentParser):
    """argparse errors repeat what was typed; this one never echoes input."""

    def error(self, message):  # noqa: D401 - argparse hook
        fail_input("unknown or malformed arguments; see --help")


def reject_constant(name):
    fail_input("invalid JSON")


def ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def count(row: dict, key: str, missing: Optional[int] = 0) -> Optional[int]:
    """A missing count is `missing` (None for sent, replies and bounces: unknown is not zero)."""
    value = row.get(key)
    if value is None:
        return missing
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_COUNT:
        fail_input(f"{key} must be a whole number from 0 to {MAX_COUNT}")
    return value


def fraction(row: dict, key: str) -> Optional[float]:
    value = row.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        fail_input(f"{key} must be a share between 0 and 1")  # NaN fails the range test too
    return float(value)


def parse_date(value, key: str) -> Optional[dt.date]:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        fail_input(f"{key} must be YYYY-MM-DD")
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        fail_input(f"{key} must be YYYY-MM-DD")


def auth_state(value) -> Optional[bool]:
    """True = all three pass, False = one fails, None = not confirmed."""
    if isinstance(value, str):
        state = {"pass": True, "fail": False, "unknown": None}.get(value.strip().lower(), "bad")
        if state == "bad":
            fail_input("auth must be pass, fail, unknown or {spf, dkim, dmarc}")
        return state
    if value is None:
        return None
    if not isinstance(value, dict):
        fail_input("auth must be pass, fail, unknown or {spf, dkim, dmarc}")
    parts = [value.get(k) for k in ("spf", "dkim", "dmarc")]
    if any(p is not None and not isinstance(p, bool) for p in parts):
        fail_input("auth values must be true, false or null")
    if any(p is False for p in parts):
        return False
    if any(p is None for p in parts):
        return None
    return True


def thresholds(data: dict) -> dict:
    given = data.get("thresholds")
    given = {} if given is None else given
    if not isinstance(given, dict):
        fail_input("thresholds must be an object")
    out = dict(DEFAULTS)
    for key, value in given.items():
        if key not in DEFAULTS:
            fail_input("unknown key in thresholds")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= MAX_COUNT:
            fail_input("thresholds must be numbers of 0 or more")
        if key in SHARES and value > 1:
            fail_input("share thresholds must be between 0 and 1")
        if key not in SHARES and (not isinstance(value, int) or (key == "min_classified_bounces" and value < 1)):
            fail_input("count thresholds must be whole numbers (min_classified_bounces at least 1)")
        out[key] = value
    return out


def pct(value: float) -> str:
    return f"{value * 100:.1f}%"


# ---------------- verdicts ----------------

def judge(row: dict, today: dt.date, t: dict) -> dict:
    name = row.get("domain")
    if not isinstance(name, str) or not name.strip():
        fail_input("every domain needs a domain name")
    name = name.strip().lower()
    status = row.get("status")
    status = "active" if status is None else status
    if not isinstance(status, str) or status not in STATUSES:
        fail_input("status must be active, reserve or warmup")

    sent, replies, bounces = (count(row, k, None) for k in ("sent", "replies", "bounces"))
    recipient, sender = count(row, "bounces_recipient"), count(row, "bounces_sender")
    missing = [k for k, v in (("sent", sent), ("replies", replies), ("bounces", bounces)) if v is None]
    if sent is not None and ((replies or 0) > sent or (bounces or 0) > sent):
        fail_input("replies and bounces cannot exceed sent")
    if recipient + sender > (bounces or 0) and bounces is not None:
        fail_input("classified bounces cannot exceed bounces")

    age = row.get("age_days")
    if age is not None and (isinstance(age, bool) or not isinstance(age, int) or age < 0):
        fail_input("age_days must be a whole number of 0 or more")
    if age is None:
        first = parse_date(row.get("first_send"), "first_send")
        age = (today - first).days if first else None

    auth = auth_state(row.get("auth"))
    listed = row.get("blocklisted")
    if listed is not None and not isinstance(listed, bool):
        fail_input("blocklisted must be true, false or null")
    inbox, control = fraction(row, "placement_inbox"), fraction(row, "control_inbox")

    reply_rate = replies / sent if sent and replies is not None else 0.0
    bounce_rate = bounces / sent if sent and bounces is not None else 0.0
    out = dict(domain=name, status=status, age_days=age, sent=sent,
               reply_rate=round(reply_rate, 4), bounce_rate=round(bounce_rate, 4),
               blocklisted=bool(listed))

    # an active domain's counts must be known before it earns any capacity credit
    out["missing"] = missing if status == "active" else []

    def give(verdict: str, why: str, action: str = "") -> dict:
        if out["missing"] and verdict in ("AUTH_FIX", "CHECK_AUTH"):
            why += f"; {', '.join(missing)} also missing"
            action += "; also add the missing counts from the sending tool"
        out.update(verdict=verdict, why=why, action=action)
        return out

    warmed = age is not None and age >= t["min_age_days"]
    out["ready"] = False
    if listed:
        return give("BURNED", "on a blocklist", "cancel it and stop new sequences on it now")
    if auth is False:
        return give("AUTH_FIX", "SPF, DKIM or DMARC is incomplete, which is fixable",
                    "fix the DNS records, run /cold-email:cold-email deliverability, judge again in 7 days; do not cancel")
    if status == "warmup":
        return give("WARMING", "in warm-up; not judged")
    if status == "reserve" and auth is None:
        return give("CHECK_AUTH", "reserve with SPF, DKIM and DMARC not confirmed; not ready to promote",
                    "run /cold-email:cold-email deliverability on this domain before promoting it")
    if status == "reserve":
        out["ready"] = warmed
        return give("RESERVE", "warmed reserve, ready to promote" if warmed else "reserve, still warming")
    if auth is None:
        return give("CHECK_AUTH", "SPF, DKIM and DMARC not confirmed",
                    "run /cold-email:cold-email deliverability on this domain before judging it")
    if missing:
        return give("NEEDS_DATA", f"{', '.join(missing)} missing; not judged (unknown is not zero)",
                    "add the counts from the sending tool (0 when there were none) and run this again")
    if age is None:
        return give("TOO_YOUNG", "no age or first_send date; not judged")
    if age < t["min_age_days"]:
        return give("TOO_YOUNG", f"{age} days old (floor {t['min_age_days']}); too early to judge")
    if sent < t["min_sent"]:
        return give("LOW_SAMPLE", f"{sent} sends (floor {t['min_sent']}); judge next window")

    if bounce_rate > t["bounce_ceiling"]:
        classified = recipient + sender
        if classified < t["min_classified_bounces"]:
            return give("BOUNCE_SAMPLE",
                        f"bounce rate {pct(bounce_rate)}, only {classified} bounces classified "
                        f"(floor {t['min_classified_bounces']})",
                        "classify the bounces (recipient missing vs sender refused) before deciding")
        share = sender / classified if classified else 0.0
        if share >= t["sender_share_burned"]:
            return give("BURNED", f"bounce rate {pct(bounce_rate)}, {pct(share)} are the receiver refusing this sender",
                        "cancel it and stop new sequences on it now")
        if share <= t["sender_share_list"]:
            return give("LIST_PROBLEM", f"bounce rate {pct(bounce_rate)}, {pct(1 - share)} are recipients that do not exist",
                        "re-verify the list before sending (found-vs-deliverable); leave the domain alone")
        return give("MIXED", f"bounce rate {pct(bounce_rate)}, {pct(share)} sender refusals and the rest missing recipients",
                    "re-verify the list and run a seed placement test; do not cancel yet")

    if reply_rate >= t["reply_floor"]:
        return give("HEALTHY", f"reply rate {pct(reply_rate)}, bounce rate {pct(bounce_rate)}")

    low = f"reply rate {pct(reply_rate)} under the {pct(t['reply_floor'])} floor"
    test = "run a seed placement test from this domain and from a control domain on the same copy"
    if inbox is None:
        return give("PLACEMENT_TEST", f"{low}, no placement test yet", test)
    floor = t["placement_floor"]
    if inbox >= floor:
        return give("NOT_DELIVERABILITY", f"{low}, but {pct(inbox)} of seeds got it in the inbox",
                    "fix the offer or the list, not the infrastructure")
    if control is None:
        return give("PLACEMENT_TEST", f"{low}, {pct(inbox)} inbox placement, no control to compare", test)
    if control >= floor:
        return give("BURNED", f"{pct(inbox)} inbox placement against {pct(control)} for the control on the same copy",
                    "cancel it and stop new sequences on it now")
    return give("COPY_PROBLEM", f"{pct(inbox)} inbox here and {pct(control)} on the control: the copy is filtered",
                "rewrite and spam-lint the copy (/cold-email:cold-email lint); keep the domain")


# ---------------- capacity ----------------

def plan_capacity(domains: List[dict], data: dict, t: dict) -> Optional[dict]:
    target, per = data.get("daily_target"), data.get("per_domain_daily")
    if target is None and per is None:
        return None
    for key, value in (("daily_target", target), ("per_domain_daily", per)):
        if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= MAX_COUNT:
            fail_input(f"{key} must be a whole number over 0 (or leave both out)")

    # Usable now: active domains that are neither burned nor waiting on an auth fix.
    active = [d for d in domains if d["status"] == "active"]
    burned = [d for d in active if d["verdict"] == "BURNED"]
    # a fixable problem earns credit against the buy; unknown counts do not (they may hide a burned domain)
    repairable = sum(1 for d in domains  # any status
                     if d["verdict"] in UNUSABLE_UNTIL_FIXED - {"NEEDS_DATA"} and not d["missing"])
    unmeasured = sum(1 for d in domains
                     if d["verdict"] == "NEEDS_DATA" or (d["verdict"] in UNUSABLE_UNTIL_FIXED and d["missing"]))
    usable = sum(1 for d in active if d["verdict"] != "BURNED" and d["verdict"] not in UNUSABLE_UNTIL_FIXED)
    shortfall = max(0, target - usable * per)
    ready = [d for d in domains if d["status"] == "reserve" and d["ready"]]
    promote = ready[:ceil_div(shortfall, per)] if shortfall else []
    remaining = max(0, shortfall - len(promote) * per)
    warming = sum(1 for d in domains if d["verdict"] == "WARMING" or
                  (d["verdict"] == "RESERVE" and not d["ready"]))
    need = ceil_div(remaining, per)
    waiting = min(need, warming + repairable)  # domains that will carry sends once warm or fixed
    buy = need - waiting

    holdable = sorted((d for d in burned if not d["blocklisted"]), key=lambda d: -d["reply_rate"])
    replacement = "buy the replacement, cancel it once the replacement is warm" if buy else \
        "cancel it once a warming or repaired domain carries its sends"
    for d in holdable[:need]:
        d.update(verdict="HOLD_CANCEL",
                 why=d["why"] + "; cancelling now leaves the fleet short",
                 action="cut its volume, " + replacement)

    return dict(daily_target=target, per_domain_daily=per, usable_now=usable * per,
                shortfall=shortfall, promote=[d["domain"] for d in promote],
                warming=warming, repairable=repairable, unmeasured=unmeasured, waiting=waiting, buy=buy)


def plan(data: dict) -> dict:
    t = thresholds(data)
    today = parse_date(data.get("as_of"), "as_of") or dt.date.today()
    rows = data.get("domains")
    if not isinstance(rows, list) or not rows or len(rows) > MAX_DOMAINS:
        fail_input(f"domains must be a list of 1 to {MAX_DOMAINS} objects")
    if any(not isinstance(r, dict) for r in rows):
        fail_input("each domain must be an object")
    domains = [judge(r, today, t) for r in rows]
    names = [d["domain"] for d in domains]
    if len(set(names)) != len(names):
        fail_input("each domain may appear once")

    capacity = plan_capacity(domains, data, t)
    if capacity is None:
        for d in domains:
            if d["verdict"] == "BURNED" and not d["blocklisted"]:
                d.update(action="cut its volume; add daily_target and per_domain_daily so this plan can check "
                                "the rest of the fleet covers its sends, then cancel it")

    reasons, fixes = [], []
    for d in domains:
        if d["verdict"] not in NO_ACTION:
            reasons.append(f"{d['domain']} {d['verdict']}: {d['why']}")
            fixes.append(d["action"])

    proposed = data.get("proposed_cancel")
    proposed = [] if proposed is None else proposed
    if not isinstance(proposed, list) or any(not isinstance(p, str) for p in proposed):
        fail_input("proposed_cancel must be a list of domain names")
    by_name = {d["domain"]: d for d in domains}
    for raw in proposed:
        name = raw.strip().lower()
        d = by_name.get(name)
        if d is None:
            reasons.append(f"cancel refused: {name} is not in domains")
            fixes.append("add its numbers to domains, or drop it from proposed_cancel")
        elif d["verdict"] != "BURNED":
            reasons.append(f"cancel refused: {name} is {d['verdict']}, {d['why']}")
            fixes.append(d["action"] or "keep it and judge it again next week")
        elif capacity is None and not d["blocklisted"]:
            reasons.append(f"cancel refused: {name} is burned, but the fleet's capacity was not given")
            fixes.append("add daily_target and per_domain_daily, so the plan can check the cancel leaves no shortfall")

    if capacity and capacity["shortfall"]:
        steps = []
        if capacity["promote"]:
            steps.append("promote " + ", ".join(capacity["promote"]))
        if capacity["unmeasured"]:
            steps.append(f"measure the {capacity['unmeasured']} domain(s) with missing counts first; "
                         "the buy below assumes they carry no sends")
        if capacity["buy"]:
            steps.append(f"buy {capacity['buy']} domain(s); they need warm-up before they carry sends")
        if capacity["waiting"]:
            steps.append(f"wait for {capacity['waiting']} warming or repaired domain(s), "
                         "and cut the send target until they carry sends")
        reasons.append(f"fleet short by {capacity['shortfall']} sends a day now, after cancels")
        fixes.append("; ".join(steps))

    return dict(ok=not reasons, as_of=today.isoformat(), thresholds=t, domains=domains,
                capacity=capacity, reasons=reasons, fixes=fixes,
                next=NEXT_FIX if reasons else NEXT_OK)


def format_text(result: dict) -> str:
    lines = [f"# Fleet: {result['as_of']}", ""]
    width = max(len(d["domain"]) for d in result["domains"])
    for d in result["domains"]:
        lines.append(f"  {d['domain'].ljust(width)}  {d['verdict'].ljust(18)} {d['why']}")
    cap = result["capacity"]
    if cap:
        lines += ["", f"Capacity: {cap['usable_now']} of {cap['daily_target']} sends a day usable now, "
                      f"after cancels; {cap['warming']} domain(s) warming, {cap['repairable']} waiting on a fix, "
                      f"{cap['unmeasured']} with missing counts (not counted)."]
    lines.append("")
    if result["ok"]:
        lines.append("ok: no domain needs action")
    else:
        lines.append("act on:")
        for reason, fix in zip(result["reasons"], result["fixes"]):
            lines.append(f"- {reason} → {fix}")
    lines.append(result["next"])
    return "\n".join(lines)


def main() -> int:
    parser = QuietParser(
        description="Weekly keep / fix / cancel / promote / buy plan for a sending fleet",
        epilog="example: python3 scripts/score_fleet.py --file examples/fleet.json   # exit 1",
    )
    parser.add_argument("--file", help="Path to a fleet JSON file")
    parser.add_argument("--stdin", action="store_true", help="Read the fleet JSON from stdin")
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

    result = plan(data)
    print(json.dumps(result, indent=2) if args.json else format_text(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
