"""Find occurrences of events in time windows."""

import calendar
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import recur, rules
from .model import Event, Occurrence
from .store import Store
from .timeparse import parse_when


def window(events: list[Event], start: datetime, end: datetime) -> list[Occurrence]:
    """All occurrences overlapping aware [start, end), sorted by start."""
    found = [o for e in events for o in recur.occurrences(e, start, end)]
    return sorted(found, key=lambda o: (o.start, o.event.title))


def upcoming(events: list[Event], now: datetime, count: int = 1,
             horizon: timedelta = timedelta(days=400),
             keep: Callable[[Occurrence], bool] | None = None) -> list[Occurrence]:
    """The next ``count`` occurrences that have not yet ended at ``now``.

    A meeting in progress counts as upcoming.  If given, only occurrences
    for which keep(occurrence) is true are counted.
    """
    span = timedelta(days=7)
    while True:
        found = window(events, now, now + span)
        if keep:
            found = [o for o in found if keep(o)]
        if len(found) >= count or span >= horizon:
            return found[:count]
        span *= 4


def order(occ: Occurrence) -> tuple:
    """Sort key putting occurrences in time order, ties by title and uid."""
    return (occ.start, occ.event.title, occ.event.uid)


def neighbor(events: list[Event], ref: Occurrence | datetime, forward: bool = True,
             horizon: timedelta = timedelta(days=400),
             known: tuple[list[Occurrence], datetime, datetime] | None = None
             ) -> Occurrence | None:
    """The occurrence just after (or before) ref in time order, on any day.

    ref is an occurrence or an aware time: then the first occurrence
    starting at or after it, or the last starting before it.  None if
    there is none within horizon.  known is an already found window
    (its occurrences, start and end) to look in first.
    """
    key = order(ref) if isinstance(ref, Occurrence) else (ref, "", "")
    at, span = key[0], timedelta(days=7)
    if known is not None:
        occs, lo, hi = known
        if lo <= at < hi:
            inside = [o for o in occs if lo <= o.start < hi
                      and (order(o) > key if forward else order(o) < key)]
            if inside:
                return (min if forward else max)(inside, key=order)
    while True:
        if forward:
            lo, hi = at, at + span
            found = [o for o in window(events, lo, hi) if o.start >= lo and order(o) > key]
        else:
            lo, hi = at - span, at + timedelta(seconds=1)
            found = [o for o in window(events, lo, hi) if o.start >= lo and order(o) < key]
        if found:
            return (min if forward else max)(found, key=order)
        if span >= horizon:
            return None
        span *= 4


def nearest_on(events: list[Event], day: date, tz: str, when: time) -> Occurrence | None:
    """The occurrence on day (of zone tz) starting closest to time of day
    when, None if the day has none.  One that began the day before counts
    as starting at midnight."""
    lo, hi = day_bounds(day, tz)
    return nearest(window(events, lo, hi), day, tz, when)


def nearest(occs: list[Occurrence], day: date, tz: str, when: time) -> Occurrence | None:
    """Of occurrences on day (of zone tz), the one starting closest to
    time of day when (see nearest_on)."""
    lo, _ = day_bounds(day, tz)

    def distance(occ):
        start = max(occ.start, lo).astimezone(ZoneInfo(tz))
        minutes = start.hour * 60 + start.minute
        return abs(minutes - (when.hour * 60 + when.minute)), order(occ)

    return min(occs, key=distance, default=None)


def day_bounds(day: date, tz: str) -> tuple[datetime, datetime]:
    zone = ZoneInfo(tz)
    start = datetime.combine(day, time()).replace(tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time()).replace(tzinfo=zone)
    return start, end


def week_bounds(day: date, tz: str, week_start: int = 0) -> tuple[datetime, datetime]:
    return span_bounds(week_days(day, week_start), tz)


UNITS = ("day", "week", "month")


def step(day: date, unit: str, n: int = 1) -> date:
    """day moved by n days, weeks or months (keeping the day of the month
    where it exists, else the month's last day)."""
    if unit == "day":
        return day + timedelta(days=n)
    if unit == "week":
        return day + timedelta(weeks=n)
    if unit != "month":
        raise ValueError(f"unknown step {unit!r}: one of {', '.join(UNITS)}")
    months = day.year * 12 + day.month - 1 + n
    year, month = divmod(months, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return date(year, month + 1, min(day.day, last))


def week_days(day: date, week_start: int = 0) -> list[date]:
    """The seven days of the week containing day."""
    first = day - timedelta(days=(day.weekday() - week_start) % 7)
    return [first + timedelta(days=i) for i in range(7)]


def month_grid(day: date, week_start: int = 0) -> list[list[date]]:
    """Whole weeks covering the month of day, as rows of seven days."""
    first = day.replace(day=1)
    last = step(first, "month") - timedelta(days=1)
    rows = [week_days(first, week_start)]
    while rows[-1][-1] < last:
        rows.append([d + timedelta(days=7) for d in rows[-1]])
    return rows


def span_bounds(days: list[date], tz: str) -> tuple[datetime, datetime]:
    """Aware bounds from the start of the first day to the end of the last."""
    return day_bounds(days[0], tz)[0], day_bounds(days[-1], tz)[1]


def per_day(occs: list[Occurrence], tz: str, days: list[date]) -> list[list[Occurrence]]:
    """For each day of zone tz, the occurrences overlapping it."""
    out = []
    for day in days:
        lo, hi = day_bounds(day, tz)
        out.append([o for o in occs if o.start < hi and o.end > lo])
    return out


def by_day(occs: list[Occurrence], tz: str, start: datetime,
           end: datetime) -> list[tuple[date, list[Occurrence]]]:
    """Group occurrences under each day in [start, end) of zone tz that
    they overlap.  Days with nothing are left out."""
    days = []
    day = start.astimezone(ZoneInfo(tz)).date()
    while day_bounds(day, tz)[0] < end:
        days.append(day)
        day += timedelta(days=1)
    return [(d, group) for d, group in zip(days, per_day(occs, tz, days)) if group]


def filtered(store: Store, where: str | None = None) -> list[Event]:
    """Events matching a tag rule (all if where is None)."""
    events = store.events()
    if where is None:
        return events
    match = rules.matcher(where, store.tag_parents())
    return [e for e in events if match(e)]


def next_of(event: Event, now: datetime) -> Occurrence:
    """The event's next (or current) occurrence, else its first one."""
    found = upcoming([event], now)
    return found[0] if found else Occurrence(event, event.aware_start)


def select(store: Store, targets: list[str], now: datetime, tz: str, count: int = 1,
           where: str | None = None, week_start: int = 0,
           keep: Callable[[Occurrence], bool] | None = None) -> list[Occurrence]:
    """Occurrences named by targets.

    A target is one of: next, today, tomorrow, week, a date, or an event
    reference (uid prefix or title) which selects its next occurrence.
    With "next", only occurrences passing keep() are counted.
    """
    events = filtered(store, where)
    local_now = now.astimezone(ZoneInfo(tz)).replace(tzinfo=None)
    out: list[Occurrence] = []
    for target in targets or ["next"]:
        key = target.lower()
        if key == "next":
            out += upcoming(events, now, count, keep=keep)
        elif key == "week":
            out += window(events, *week_bounds(local_now.date(), tz, week_start))
        else:
            try:
                when, has_time = parse_when(target, local_now)
            except ValueError:
                when = None
            if when is not None and not has_time:
                out += window(events, *day_bounds(when.date(), tz))
            else:
                out.append(next_of(store.resolve(target), now))
    return out
