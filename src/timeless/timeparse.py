"""Parse human-friendly dates, times and durations.

All parsing is relative to a ``now`` that is passed in so results are
deterministic and testable.  Parsed date-times are naive wall-clock times
meant to be interpreted in some IANA time zone held alongside them.
"""

import os
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil import parser as dateparser

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

_TIME_RE = re.compile(
    r"^(?P<h>\d{1,2})(?::(?P<m>\d{2}))?(?::(?P<s>\d{2}))?\s*(?P<ampm>am|pm)?$", re.I
)
_OFFSET_RE = re.compile(r"^(?P<sign>[+-])(?P<n>\d+)(?P<unit>[dw])$")
_DURATION_RE = re.compile(
    r"^(?:(?P<w>\d+)w)?(?:(?P<d>\d+)d)?(?:(?P<h>\d+)h)?(?:(?P<m>\d+)m(?:in)?)?$", re.I
)


def local_tzname() -> str:
    """Best guess at the IANA name of the system time zone."""
    tz = os.environ.get("TZ", "").lstrip(":")
    if tz and _valid_tz(tz):
        return tz
    try:
        resolved = str(Path("/etc/localtime").resolve())
        if "zoneinfo/" in resolved:
            name = resolved.split("zoneinfo/", 1)[1]
            if _valid_tz(name):
                return name
    except OSError:
        pass
    try:
        name = Path("/etc/timezone").read_text().strip()
        if _valid_tz(name):
            return name
    except OSError:
        pass
    return "UTC"


def _valid_tz(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


def check_tz(name: str) -> str:
    """Return name if it is a known IANA zone, else raise ValueError."""
    if not _valid_tz(name):
        raise ValueError(f"unknown time zone: {name!r}")
    return name


def parse_time(text: str) -> time | None:
    """Parse '14:00', '9:30am', '2pm', 'noon'.  Return None if not a time.

    A bare number is not taken as a time unless it carries am/pm.
    """
    text = text.strip().lower()
    if text == "noon":
        return time(12, 0)
    if text == "midnight":
        return time(0, 0)
    m = _TIME_RE.match(text)
    if not m or (m["m"] is None and m["ampm"] is None):
        return None
    hour, minute, sec = int(m["h"]), int(m["m"] or 0), int(m["s"] or 0)
    if m["ampm"]:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if m["ampm"] == "pm" else 0)
    if hour > 23 or minute > 59 or sec > 59:
        return None
    return time(hour, minute, sec)


def parse_date(text: str, today: date) -> date | None:
    """Parse a date word relative to today.  Return None if not a date.

    Accepts: today, tomorrow, yesterday, weekday names (the next such day,
    today included), 'next <weekday>' (strictly after today), +Nd/-Nw
    offsets and ISO YYYY-MM-DD.
    """
    text = text.strip().lower()
    if text == "today":
        return today
    if text == "tomorrow":
        return today + timedelta(days=1)
    if text == "yesterday":
        return today - timedelta(days=1)
    strict = False
    if text.startswith("next "):
        strict, text = True, text[5:].strip()
    wd = _weekday(text)
    if wd is not None:
        ahead = (wd - today.weekday()) % 7
        if strict and ahead == 0:
            ahead = 7
        return today + timedelta(days=ahead)
    if strict:
        return None
    m = _OFFSET_RE.match(text)
    if m:
        days = int(m["n"]) * (7 if m["unit"] == "w" else 1)
        return today + timedelta(days=days if m["sign"] == "+" else -days)
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _weekday(text: str) -> int | None:
    if len(text) < 3:
        return None
    for i, name in enumerate(WEEKDAYS):
        full = date(2024, 1, 1 + i).strftime("%A").lower()  # 2024-01-01 is a Monday
        if full.startswith(text) and text.startswith(name):
            return i
    return None


def parse_when(text: str, now: datetime) -> tuple[datetime, bool]:
    """Parse a date and/or time.

    Return (naive datetime, has_time).  A date without a time gives
    midnight and has_time=False.  A time without a date means today.
    ``now`` is a naive wall-clock time in the zone the text refers to.
    """
    text = " ".join(text.strip().split())
    if not text:
        raise ValueError("empty date/time")
    today = now.date()

    # ISO forms first: 2026-12-21, 2026-12-21T14:00, 2026-12-21 14:00
    try:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", text):
            return datetime.fromisoformat(text), False
        if re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{1,2}:\d{2}", text):
            return datetime.fromisoformat(text.replace(" ", "T")).replace(tzinfo=None), True
    except ValueError:
        pass

    t = parse_time(text)
    if t is not None:
        return datetime.combine(today, t), True

    d = parse_date(text, today)
    if d is not None:
        return datetime.combine(d, time()), False

    # "<date words> <time>" where the time is the last token
    words = text.rsplit(" ", 1)
    if len(words) == 2:
        t = parse_time(words[1])
        d = parse_date(words[0], today)
        if t is not None and d is not None:
            return datetime.combine(d, t), True

    try:
        default = datetime.combine(today, time())
        dt = dateparser.parse(text, default=default)
    except (ValueError, OverflowError) as err:
        raise ValueError(f"can not understand date/time: {text!r}") from err
    has_time = bool(re.search(r"\d:\d|\d\s*(am|pm)\b|noon", text, re.I))
    return dt.replace(tzinfo=None), has_time


def parse_duration(text: str) -> timedelta:
    """Parse '1h', '90m', '1h30m', '2d', '2w', 'H:MM' or bare minutes."""
    text = text.strip().replace(" ", "")
    if re.match(r"^\d+$", text):
        return timedelta(minutes=int(text))
    m = re.match(r"^(\d+):(\d{2})$", text)
    if m:
        return timedelta(hours=int(m[1]), minutes=int(m[2]))
    m = _DURATION_RE.match(text)
    if not text or not m:
        raise ValueError(f"can not understand duration: {text!r}")
    return timedelta(
        weeks=int(m["w"] or 0), days=int(m["d"] or 0), hours=int(m["h"] or 0), minutes=int(m["m"] or 0)
    )


def format_duration(td: timedelta) -> str:
    """Inverse of parse_duration, e.g. '1h30m'."""
    minutes = int(td.total_seconds() // 60)
    days, minutes = divmod(minutes, 24 * 60)
    hours, minutes = divmod(minutes, 60)
    out = ""
    if days:
        out += f"{days}d"
    if hours:
        out += f"{hours}h"
    if minutes or not out:
        out += f"{minutes}m"
    return out
