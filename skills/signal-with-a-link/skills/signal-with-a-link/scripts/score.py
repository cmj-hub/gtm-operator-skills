#!/usr/bin/env python3
"""Score a buying signal: dated, linkable event — or refuse.

Stdlib only. No network. No paid APIs.

  python3 scripts/score.py --file gtm/signal.json
  python3 scripts/score.py --stdin
  python3 scripts/score.py --file examples/signal-good.json --json
  python3 scripts/score.py --file examples/signal-good.json --as-of 2026-10-08

An optional "type" (job_posting, funding, new_in_role, hiring_surge,
pricing_change, technology, customer_mention, post) adds that type's
required fields and staleness default. See references/recipes.md.

A signal is a dated, linkable event. An intent score without a URL and a
date is refused. Firmographic state is not a signal.

Exit codes: 0 scored, 1 refused (fix the draft), 2 unreadable input.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse, urlsplit


MAX_INPUT_BYTES = 2_000_000
MAX_AGE_DAYS = 90
MIN_EVENT_WORDS = 3

# State / costume language — who they are, not what they did.
FIRMOGRAPHIC_LABELS = {
    "b2b saas",
    "decision maker",
    "enterprise",
    "growing fast",
    "high intent",
    "icp",
    "icp fit",
    "in market",
    "in-market",
    "mid market",
    "mid-market",
    "persona",
    "series a",
    "series b",
    "series c",
    "target account",
    "vp marketing",
    "vp of marketing",
    "vp sales",
}

# Optional `type`: each names the fields that type must carry and a staleness
# default in days. The days are settable defaults (`max_age_days` on the
# signal), not facts about how long a signal stays useful.
TYPES = {
    "job_posting": {"max_age": 30, "fields": ("role", "quote")},
    "funding": {"max_age": 60, "fields": ("round",)},
    "new_in_role": {"max_age": 60, "fields": ("person", "role", "start_date")},
    "hiring_surge": {
        "max_age": 30,
        "fields": ("department", "count", "window_days", "postings"),
    },
    "pricing_change": {"max_age": 60, "fields": ("change",)},
    "technology": {"max_age": 90, "fields": ("technology", "evidence")},
    "customer_mention": {"max_age": 90, "fields": ("customer",)},
    "post": {"max_age": 14, "fields": ("author", "quote")},
}
QUOTE_TYPES = ("job_posting", "post")
MIN_QUOTE_WORDS = 4
PRICING_CHANGES = ("published", "changed")
DEFAULT_MIN_SURGE = 3
MAX_WINDOW_DAYS = 90
MAX_SETTABLE_AGE = 365

URL_RE = re.compile(r"^https?://", re.IGNORECASE)
DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


class InputParser(argparse.ArgumentParser):
    """Reject usage errors without echoing the supplied arguments."""

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(2, "error: invalid arguments; see --help\n"
                     "Next: fix the input to match the mode doc, then run this again.\n")


def fail_input(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    print('Next: fix the input to match the mode doc, then run this again.', file=sys.stderr)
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


def load_payload(args: argparse.Namespace) -> object:
    if args.file and args.stdin:
        fail_input("pass --file or --stdin, not both")
    if args.stdin:
        raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
        if len(raw) > MAX_INPUT_BYTES:
            fail_input("input is too large")
        if raw.startswith(b"\xef\xbb\xbf"):
            raw = raw[3:]
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            fail_input("input is not UTF-8 text")
    elif args.file:
        text = read_text(Path(args.file))
    else:
        fail_input("pass --file or --stdin")
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        fail_input("invalid JSON")


def nonempty_text(value: object) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return ""


def fold(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s-]", " ", text.lower()).split())


def parse_iso_date(value: str) -> date | None:
    match = DATE_RE.match(value)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def url_ok(url: str) -> bool:
    if not URL_RE.match(url):
        return False
    try:
        parsed = urlparse(url)
        parsed.hostname, parsed.port  # an unreadable host or port raises here
        # Older supported interpreters do not validate bracketed hosts.
        if parsed.netloc.rpartition("@")[2].startswith("["):
            ipaddress.IPv6Address(parsed.hostname)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    if not parsed.netloc or "." not in parsed.netloc:
        return False
    return True


def posting_url_ok(url: str) -> bool:
    """Check posting host syntax locally, without changing legacy base URLs."""
    if not url_ok(url) or any(c.isspace() or ord(c) < 32 for c in url):
        return False
    try:
        host = urlsplit(url).hostname
        if not host:
            return False
        if ":" in host:
            ipaddress.IPv6Address(host)
            return True
        host = host[:-1] if host.endswith(".") else host
        labels = host.encode("idna").decode("ascii").split(".")
        return all(re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?", label)
                   for label in labels)
    except (ValueError, UnicodeError):
        return False


def has_intent_score(data: dict) -> bool:
    if "intent_score" not in data:
        return False
    value = data.get("intent_score")
    if value is None:
        return False
    if isinstance(value, str) and not value.strip():
        return False
    return True


def event_problems(event: str) -> list[str]:
    folded = fold(event)
    if folded in FIRMOGRAPHIC_LABELS:
        return ["event is firmographic state; write a dated, linkable thing they did"]
    if len(folded.split()) < MIN_EVENT_WORDS:
        return [f"event is under {MIN_EVENT_WORDS} words; name the observable event"]
    return []


def whole_number(value: object, low: int, high: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < low or value > high:
        return None
    return value


def resolve_type(data: dict) -> tuple[str | None, list[str]]:
    raw = data.get("type")
    if raw is None:
        return None, []
    if isinstance(raw, str) and raw.strip() in TYPES:
        return raw.strip(), []
    names = ", ".join(sorted(TYPES))
    return None, [f"type is not one of {names}; pick one of them or drop type"]


def resolve_max_age(data: dict, signal_type: str | None) -> tuple[int, list[str]]:
    if signal_type is None:
        return MAX_AGE_DAYS, []
    default = TYPES[signal_type]["max_age"]
    raw = data.get("max_age_days")
    if raw is None:
        return default, []
    value = whole_number(raw, 1, MAX_SETTABLE_AGE)
    if value is None:
        return default, [
            f"max_age_days is not a whole number from 1 to {MAX_SETTABLE_AGE}; "
            "fix it or drop it to use the type default"
        ]
    return value, []


def posting_identity(link: str) -> str:
    """Normalize URL syntax without folding meaningful path or query case."""
    parsed = urlsplit(link)
    userinfo, separator, host_port = parsed.netloc.rpartition("@")
    host_port = host_port.lower()
    # Reading port also rejects malformed or out-of-range ports.
    port = parsed.port
    if port == {"http": 80, "https": 443}[parsed.scheme]:
        host_port = host_port.rsplit(":", 1)[0]
    elif port is not None:
        host_port = host_port.rsplit(":", 1)[0] + ":" + str(port)
    # Remove dot segments as in RFC 3986 section 5.2.4. Preserve repeated
    # slashes and trailing slashes, which can identify different resources.
    remaining = parsed.path
    path = ""
    while remaining:
        if remaining.startswith("../"):
            remaining = remaining[3:]
        elif remaining.startswith("./"):
            remaining = remaining[2:]
        elif remaining.startswith("/./") or remaining == "/.":
            remaining = "/" + remaining[3:]
        elif remaining.startswith("/../") or remaining == "/..":
            remaining = "/" + remaining[4:]
            path = path.rsplit("/", 1)[0]
        elif remaining in (".", ".."):
            remaining = ""
        else:
            end = remaining.find("/", 1 if remaining.startswith("/") else 0)
            if end < 0:
                end = len(remaining)
            path += remaining[:end]
            remaining = remaining[end:]
    return parsed._replace(netloc=userinfo + separator + host_port,
                           path=path, fragment="").geturl()


def surge_problems(data: dict, as_of: date, fields: dict) -> list[str]:
    reasons: list[str] = []
    count = None
    window = None
    if data.get("count") is not None:
        count = whole_number(data.get("count"), 1, 10_000)
        if count is None:
            reasons.append("count is not a whole number of 1 or more; count the dated postings")
    if data.get("window_days") is not None:
        window = whole_number(data.get("window_days"), 1, MAX_WINDOW_DAYS)
        if window is None:
            reasons.append(
                f"window_days is not a whole number from 1 to {MAX_WINDOW_DAYS}; "
                "name the span the postings fall in"
            )
    floor = DEFAULT_MIN_SURGE
    if data.get("min_count") is not None:
        floor = whole_number(data.get("min_count"), 1, 10_000)
        if floor is None:
            reasons.append("min_count is not a whole number of 1 or more; fix it or drop it")
            floor = DEFAULT_MIN_SURGE
    postings = data.get("postings")
    dated: dict = {}
    conflicting_dates = False
    postings_ok = False
    if isinstance(postings, list) and postings:
        postings_ok = True
        for item in postings:
            link = nonempty_text(item.get("url")) if isinstance(item, dict) else ""
            when = (
                parse_iso_date(nonempty_text(item.get("date"))) if isinstance(item, dict) else None
            )
            if when is None or not posting_url_ok(link):
                postings_ok = False
                continue
            try:
                identity = posting_identity(link)
            except ValueError:
                postings_ok = False
                continue
            if identity in dated and dated[identity] != when:
                conflicting_dates = True
            dated.setdefault(identity, when)
        if not postings_ok:
            reasons.append(
                "postings has an entry without a public url and an ISO date; "
                "list each posting with its url and date"
            )
        if conflicting_dates:
            postings_ok = False
            reasons.append(
                "postings has conflicting dates for the same URL; "
                "check the source and list one consistent date per posting"
            )
    elif postings is not None and postings != []:
        reasons.append(
            "postings is not a list of dated postings; list each posting with its url and date"
        )
    if count is not None and count < floor:
        reasons.append(
            f"count is under {floor}; a surge needs at least {floor} postings, or set min_count"
        )
    if count is not None and window is not None and postings_ok:
        inside = [when for when in dated.values() if 0 <= (as_of - when).days <= window]
        if count > len(inside):
            reasons.append(
                f"count is {count} but only {len(inside)} of the listed postings are dated "
                f"inside the last {window} days; list the postings or lower count"
            )
        if inside and parse_iso_date(nonempty_text(data.get("date"))) != max(inside):
            reasons.append(
                "date does not match the newest counted posting; "
                "use the newest posting date inside window_days"
            )
        fields["postings_counted"] = len(inside)
    return reasons


def typed_problems(
    signal_type: str, data: dict, as_of: date, max_age: int, company: str
) -> tuple[list[str], dict]:
    reasons: list[str] = []
    fields: dict = {}
    for name in TYPES[signal_type]["fields"]:
        raw = data.get(name)
        if name in ("count", "window_days"):
            if raw is None:
                reasons.append(f"missing {name}; add the {name} from the dated postings")
            else:
                fields[name] = raw
        elif name == "postings":
            if raw is None or raw == []:
                reasons.append("missing postings; list each dated posting with its url and date")
        elif not nonempty_text(raw):
            reasons.append(f"missing {name}; add the {name} you saw on the source page")
        else:
            fields[name] = nonempty_text(raw)

    quote = fields.get("quote")
    if signal_type in QUOTE_TYPES:
        minimum = data.get("min_quote_words", MIN_QUOTE_WORDS)
        if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
            reasons.append(
                "min_quote_words is not a positive whole number; fix it or drop it to use the default"
            )
        elif quote and len(quote.split()) < minimum:
            # Do not interpolate an unbounded input integer into a refusal.
            label = "4 words" if minimum == MIN_QUOTE_WORDS else "the configured minimum"
            reasons.append(
                f"quote is under {label}; copy the source's own words "
                "or set min_quote_words (default 4)"
            )

    start = fields.get("start_date")
    if signal_type == "new_in_role" and start:
        parsed = parse_iso_date(start)
        if parsed is None:
            reasons.append("start_date is not YYYY-MM-DD; use an ISO date like 2026-09-22")
        elif (as_of - parsed).days > max_age:
            reasons.append(
                f"start_date is older than {max_age} days; they are not new in the role, "
                "find a fresher event"
            )

    if signal_type == "pricing_change":
        change = nonempty_text(data.get("change"))
        if change and change not in PRICING_CHANGES:
            reasons.append(
                f"change is not one of {', '.join(PRICING_CHANGES)}; say which one you saw"
            )
        elif change == "changed":
            compared = nonempty_text(data.get("compared_with"))
            if not compared:
                reasons.append(
                    "missing compared_with; link or describe the earlier version you compared"
                )
            else:
                fields["compared_with"] = compared

    if signal_type == "customer_mention" and company and fields.get("customer"):
        if fold(fields["customer"]) == fold(company):
            reasons.append("customer is the company itself; name a customer the prospect names")

    if signal_type == "hiring_surge":
        reasons.extend(surge_problems(data, as_of, fields))
    return reasons, fields


def evaluate(data: dict, as_of: date) -> dict:
    event = nonempty_text(data.get("event"))
    url = nonempty_text(data.get("url"))
    raw_date = nonempty_text(data.get("date"))
    company = nonempty_text(data.get("company"))
    intent = has_intent_score(data)

    reasons: list[str] = []

    signal_type, type_reasons = resolve_type(data)
    max_age, age_reasons = resolve_max_age(data, signal_type)
    reasons.extend(type_reasons)
    reasons.extend(age_reasons)

    if intent and (not url or not raw_date):
        reasons.append(
            "intent score without a URL and a date; add both url and date, or drop intent_score"
        )

    if not event:
        reasons.append("missing event; write the dated, linkable thing they did")
    else:
        reasons.extend(event_problems(event))

    if not url:
        reasons.append("missing url; a signal without a link is not a signal")
    elif not url_ok(url):
        reasons.append("url is not a public http(s) link; paste the page you can open")

    parsed_date: date | None = None
    if not raw_date:
        reasons.append("missing date; a signal without a date is not a signal")
    else:
        parsed_date = parse_iso_date(raw_date)
        if parsed_date is None:
            reasons.append("date is not YYYY-MM-DD; use an ISO date like 2026-09-28")
        elif parsed_date > as_of:
            reasons.append("date is in the future; use the day the event was published")
        else:
            age = (as_of - parsed_date).days
            if age > max_age:
                scope = f" for a {signal_type} signal" if signal_type else ""
                reasons.append(
                    f"date is older than {max_age} days{scope}; find a fresher linkable event"
                )

    fields: dict = {}
    if signal_type:
        more, fields = typed_problems(signal_type, data, as_of, max_age, company)
        reasons.extend(more)

    if not reasons:
        verdict = "a dated, linkable signal"
    elif intent and (not url or not raw_date):
        verdict = "intent without a link and a date"
    elif event and not url and not raw_date:
        verdict = "an undated, unlinkable claim"
    else:
        verdict = "not a signal"

    result = {
        "ok": not reasons,
        "verdict": verdict,
        "reasons": reasons,
        "event": event if not reasons else None,
        "url": url if not reasons else None,
        "date": raw_date if not reasons else None,
        "company": company if not reasons else None,
        "age_days": (as_of - parsed_date).days if (not reasons and parsed_date) else None,
        "as_of": as_of.isoformat(),
    }
    if data.get("type") is not None:
        result.update({
            "type": signal_type if not reasons else None,
            "max_age_days": max_age,
            "fields": fields if not reasons else None,
        })
    return result


NEXT_PASS = "/psp:psp"
NEXT_FAIL = "fix the lines above and run this again."
EXAMPLE = (
    "Exit 0 scored, 1 refused, 2 unreadable input.\n\n"
    "example:\n  python3 scripts/score.py --file examples/signal-good.json"
)


def split_reason(reason: str) -> tuple[str, str]:
    wrong, _, fix = reason.partition("; ")
    return wrong, fix or "fix this field"


def parse_as_of(value: str | None) -> date:
    if not value:
        return date.today()
    parsed = parse_iso_date(value.strip())
    if parsed is None:
        fail_input("--as-of must be YYYY-MM-DD")
    return parsed


def main() -> int:
    parser = InputParser(
        description="Score a dated, linkable buying signal.",
        epilog=EXAMPLE,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--file",
        help="Path to a JSON object with event, url, date (gtm/signal.json)",
    )
    parser.add_argument("--input", dest="file", help=argparse.SUPPRESS)
    parser.add_argument("--stdin", action="store_true", help="Read the JSON object from stdin")
    parser.add_argument("--json", action="store_true", help="Print the result as one JSON object")
    parser.add_argument(
        "--as-of",
        help="Score freshness against this YYYY-MM-DD (default: today)",
    )
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    data = load_payload(args)
    if not isinstance(data, dict):
        fail_input("JSON must be an object")

    as_of = parse_as_of(args.as_of)
    result = evaluate(data, as_of)
    result["fixes"] = [split_reason(reason)[1] for reason in result["reasons"]]
    result["next"] = NEXT_PASS if result["ok"] else NEXT_FAIL

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(result["verdict"])
        if result["ok"]:
            if result["company"]:
                print(f"company: {result['company']}")
            print(f"event: {result['event']}")
            print(f"url: {result['url']}")
            print(f"date: {result['date']}")
            print(f"age_days: {result['age_days']}")
            if result.get("type"):
                print(f"type: {result['type']}")
                for key, value in result["fields"].items():
                    print(f"{key}: {value}")
        for reason in result["reasons"]:
            wrong, fix = split_reason(reason)
            print(f"- {wrong} → {fix}")
        print(f"Next: {result['next']}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
