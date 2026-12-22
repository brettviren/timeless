"""Constraint elements: what a statement says about when someone is free.

An element is one line of a small canonical language:

    STATE DAYS [TIMES] [ZONE]

STATE  free, busy or maybe (can if need be)
DAYS   comma separated: all, a date 2027-01-08, a range of dates
       2027-01-08..2027-01-12, weekday names (mon, tue, ...), weekdays,
       weekends
TIMES  comma separated wall-clock ranges like 14:00-16:00 (24:00 is the
       end of the day; an end before the start runs past midnight), left
       out for whole days
ZONE   IANA time zone of the times, left out for the zone of whoever the
       element is about

For example "busy 2027-01-08 15:00-16:00" or "free weekdays 09:00-12:00
Europe/Paris".  Lines that are blank or start with # are ignored.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .timeparse import WEEKDAYS, check_tz

STATES = ("free", "busy", "maybe")
GROUPS = {"weekdays": WEEKDAYS[:5], "weekends": WEEKDAYS[5:]}
DAY_END = 24 * 60


@dataclass(frozen=True)
class Element:
    state: str
    days: tuple[str, ...] = ("all",)
    times: tuple[tuple[int, int], ...] = ()   # minutes of the day; () for whole days
    tz: str = ""

    def __str__(self):
        parts = [self.state, ",".join(self.days)]
        if self.times:
            parts.append(",".join(f"{_hm(a)}-{_hm(b)}" for a, b in self.times))
        if self.tz:
            parts.append(self.tz)
        return " ".join(parts)

    @property
    def breadth(self) -> int:
        """How much the element covers, roughly: 3 every day, 2 some
        weekdays, 1 dates; less one when it gives times.  Statements
        apply broad ones first, so that specific ones override them."""
        kinds = {_kind(d) for d in self.days}
        rank = 3 if "all" in kinds else 2 if "weekday" in kinds else 1
        return 2 * rank - bool(self.times)


def _hm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _kind(day: str) -> str:
    if day == "all":
        return "all"
    if day in WEEKDAYS or day in GROUPS:
        return "weekday"
    return "date"


def parse_minutes(text: str) -> int:
    hours, _, minutes = text.partition(":")
    if not (hours.isdigit() and minutes.isdigit() and len(minutes) == 2):
        raise ValueError(f"bad time {text!r}: give HH:MM")
    value = int(hours) * 60 + int(minutes)
    if int(minutes) > 59 or value > DAY_END:
        raise ValueError(f"bad time {text!r}")
    return value


def _check_day(day: str) -> str:
    if _kind(day) != "date":
        return day
    lo, dots, hi = day.partition("..")
    try:
        first = date.fromisoformat(lo)
        if dots and date.fromisoformat(hi) < first:
            raise ValueError(f"range {day!r} ends before it starts")
    except ValueError as err:
        if "ends before" in str(err):
            raise
        raise ValueError(f"bad day {day!r}: give all, a weekday, weekdays, weekends, "
                         f"YYYY-MM-DD or YYYY-MM-DD..YYYY-MM-DD") from err
    return day


def parse(line: str) -> Element:
    """An element from its text (see the module doc)."""
    words = line.split()
    if not words or words[0].lower() not in STATES:
        raise ValueError(f"bad constraint {line!r}: start with {', '.join(STATES)}")
    state, rest = words[0].lower(), words[1:]
    tz = ""
    if rest and ("/" in rest[-1] or rest[-1].upper() == "UTC"):
        zone = rest.pop()
        tz = check_tz("UTC" if zone.upper() == "UTC" else zone)
    days: tuple[str, ...] = ("all",)
    if rest and ":" not in rest[0]:   # times have colons, days don't
        days = tuple(_check_day(d.lower()) for d in rest.pop(0).split(",") if d)
    times = []
    for word in rest:
        for span in word.split(","):
            if not span:
                continue
            lo, dash, hi = span.partition("-")
            if not dash:
                raise ValueError(f"bad time range {span!r}: give HH:MM-HH:MM")
            times.append((parse_minutes(lo), parse_minutes(hi)))
    return Element(state, days, tuple(times), tz)


def parse_all(text: str) -> list[Element]:
    """The elements of text, one a line."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(parse(line))
    return out


def format_all(elements: list[Element]) -> str:
    return "\n".join(str(e) for e in elements)


def days_of(element: Element, first: date, last: date) -> list[date]:
    """The days from first to last that the element names."""
    out = []
    day = first
    while day <= last:
        if any(_names(d, day) for d in element.days):
            out.append(day)
        day += timedelta(days=1)
    return out


def _names(spec: str, day: date) -> bool:
    if spec == "all":
        return True
    if spec in GROUPS:
        return WEEKDAYS[day.weekday()] in GROUPS[spec]
    if spec in WEEKDAYS:
        return WEEKDAYS[day.weekday()] == spec
    lo, dots, hi = spec.partition("..")
    return date.fromisoformat(lo) <= day <= date.fromisoformat(hi if dots else lo)


def intervals(element: Element, tz: str, first: date, last: date
              ) -> list[tuple[datetime, datetime]]:
    """Aware [start, end) spans the element covers on days first to last
    of its zone (its own, else tz)."""
    zone = ZoneInfo(element.tz or tz)
    out = []
    for day in days_of(element, first, last):
        midnight = datetime.combine(day, time())
        for lo, hi in element.times or ((0, DAY_END),):
            end = hi if hi > lo else hi + DAY_END
            out.append(((midnight + timedelta(minutes=lo)).replace(tzinfo=zone),
                        (midnight + timedelta(minutes=end)).replace(tzinfo=zone)))
    return out
