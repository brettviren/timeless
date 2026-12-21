"""Recurrence rules: build, normalize, describe and expand RFC 5545 RRULEs."""

from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

from dateutil.rrule import rrulestr

from .model import Event, Occurrence

FREQS = {
    "daily": "DAILY",
    "weekly": "WEEKLY",
    "monthly": "MONTHLY",
    "yearly": "YEARLY",
}
DAYCODES = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def parse_rrule(text: str) -> dict[str, str]:
    """Split an RRULE value into an ordered dict of parts."""
    text = text.strip()
    if text.upper().startswith("RRULE:"):
        text = text[6:]
    parts = {}
    for item in filter(None, text.split(";")):
        key, sep, val = item.partition("=")
        if not sep:
            raise ValueError(f"bad RRULE part: {item!r}")
        parts[key.strip().upper()] = val.strip().upper()
    if "FREQ" not in parts:
        raise ValueError("RRULE lacks FREQ")
    return parts


def format_rrule(parts: dict[str, str]) -> str:
    ordered = ["FREQ"] + [k for k in parts if k != "FREQ"]
    return ";".join(f"{k}={parts[k]}" for k in ordered)


def until_utc(until: date | datetime, tz: str) -> str:
    """Format an UNTIL bound in UTC.  A bare date means end of that day."""
    if not isinstance(until, datetime):
        until = datetime.combine(until, time(23, 59, 59))
    if until.tzinfo is None:
        until = until.replace(tzinfo=ZoneInfo(tz))
    return until.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def build_rrule(
    freq: str,
    tz: str,
    interval: int = 1,
    byday: list[str] | None = None,
    count: int | None = None,
    until: date | datetime | None = None,
) -> str:
    """Build an RRULE from friendly terms.

    freq is daily, weekly, monthly, yearly or weekdays.  byday holds
    two-letter codes (MO, TU, ...) or weekday names.
    """
    freq = freq.lower()
    parts: dict[str, str] = {}
    if freq == "weekdays":
        parts["FREQ"] = "WEEKLY"
        byday = byday or DAYCODES[:5]
    elif freq in FREQS:
        parts["FREQ"] = FREQS[freq]
    else:
        raise ValueError(f"unknown repeat frequency: {freq!r}")
    if interval and interval != 1:
        parts["INTERVAL"] = str(interval)
    if byday:
        parts["BYDAY"] = ",".join(_daycode(d) for d in byday)
    if count and until:
        raise ValueError("give at most one of count and until")
    if count:
        parts["COUNT"] = str(count)
    if until:
        parts["UNTIL"] = until_utc(until, tz)
    return format_rrule(parts)


def _daycode(text: str) -> str:
    text = text.strip().upper()
    if text[-2:] in DAYCODES and (len(text) == 2 or text[:-2].lstrip("+-").isdigit()):
        return text
    for code in DAYCODES:
        if text.startswith(code):
            return code
    raise ValueError(f"unknown weekday: {text!r}")


def normalize_rrule(text: str, tz: str) -> str:
    """Validate an RRULE and make any UNTIL a UTC time."""
    parts = parse_rrule(text)
    if "UNTIL" in parts and not parts["UNTIL"].endswith("Z"):
        val = parts["UNTIL"]
        if "T" in val:
            until = datetime.strptime(val, "%Y%m%dT%H%M%S")
        else:
            until = datetime.strptime(val, "%Y%m%d").date()
        parts["UNTIL"] = until_utc(until, tz)
    out = format_rrule(parts)
    rrulestr(out, dtstart=datetime(2000, 1, 1, tzinfo=ZoneInfo(tz)))  # validate
    return out


def truncate(text: str, before: datetime) -> str:
    """Return the rule ended so no occurrence starts at or after ``before``.

    ``before`` must be time zone aware.
    """
    parts = parse_rrule(text)
    parts.pop("COUNT", None)
    last = (before - timedelta(seconds=1)).astimezone(timezone.utc)
    parts["UNTIL"] = last.strftime("%Y%m%dT%H%M%SZ")
    return format_rrule(parts)


def describe(text: str | None) -> str:
    """A short human description of a rule."""
    if not text:
        return ""
    parts = parse_rrule(text)
    unit = {"DAILY": "day", "WEEKLY": "week", "MONTHLY": "month", "YEARLY": "year"}
    n = int(parts.get("INTERVAL", 1))
    base = unit.get(parts["FREQ"], parts["FREQ"].lower())
    out = f"every {base}" if n == 1 else f"every {n} {base}s"
    if "BYDAY" in parts:
        out += " on " + parts["BYDAY"]
    if "COUNT" in parts:
        out += f", {parts['COUNT']} times"
    if "UNTIL" in parts:
        until = datetime.strptime(parts["UNTIL"].rstrip("Z")[:8], "%Y%m%d").date()
        out += f", until {until.isoformat()}"
    return out


@lru_cache(maxsize=4096)
def _rule(rrule: str, dtstart: datetime):
    """A parsed rule, kept with the dates it has generated so that
    expanding it again (as each new view does) is quick."""
    return rrulestr(rrule, dtstart=dtstart, cache=True)


def occurrences(event: Event, start: datetime, end: datetime) -> list[Occurrence]:
    """Occurrences of event overlapping the aware interval [start, end)."""
    first = event.aware_start
    if not event.rrule:
        occ = Occurrence(event, first)
        return [occ] if occ.start < end and occ.end > start else []
    if first >= end:
        return []
    rule = _rule(event.rrule, first)
    # Widen the lower bound so occurrences already in progress are found.
    found = rule.between(start - event.duration - timedelta(days=1), end, inc=True)
    out = []
    for dt in found:
        occ = Occurrence(event, dt)
        if occ.recurrence_id in event.exdates:
            continue
        if occ.start < end and occ.end > start:
            out.append(occ)
    return out


def occurrence_on(event: Event, when: datetime, has_time: bool) -> Occurrence:
    """Find the occurrence of event at naive wall-clock ``when``.

    If has_time is False, match any occurrence starting on that date.
    ``when`` is in the event's zone.  Cancelled occurrences are included
    so that a cancellation can be undone.
    """
    zone = event.zone
    day0 = datetime.combine(when.date(), time()).replace(tzinfo=zone)
    saved, event.exdates = event.exdates, set()
    try:
        found = occurrences(event, day0, day0 + timedelta(days=1))
    finally:
        event.exdates = saved
    found = [o for o in found if o.recurrence_id.date() == when.date()]
    if has_time:
        found = [o for o in found if o.recurrence_id == when]
    if not found:
        raise LookupError(f"{event.title!r} has no occurrence at {when:%Y-%m-%d %H:%M}"
                          if has_time else
                          f"{event.title!r} has no occurrence on {when:%Y-%m-%d}")
    if len(found) > 1:
        raise LookupError(f"{event.title!r} has several occurrences on {when:%Y-%m-%d}, "
                          "give a time")
    return found[0]
