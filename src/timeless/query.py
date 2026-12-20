"""Find occurrences of events in time windows."""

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


def day_bounds(day: date, tz: str) -> tuple[datetime, datetime]:
    zone = ZoneInfo(tz)
    start = datetime.combine(day, time()).replace(tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time()).replace(tzinfo=zone)
    return start, end


def week_bounds(day: date, tz: str, week_start: int = 0) -> tuple[datetime, datetime]:
    first = day - timedelta(days=(day.weekday() - week_start) % 7)
    start, _ = day_bounds(first, tz)
    end, _ = day_bounds(first + timedelta(days=7), tz)
    return start, end


def by_day(occs: list[Occurrence], tz: str, start: datetime,
           end: datetime) -> list[tuple[date, list[Occurrence]]]:
    """Group occurrences under each day in [start, end) of zone tz that
    they overlap.  Days with nothing are left out."""
    out = []
    day = start.astimezone(ZoneInfo(tz)).date()
    while True:
        lo, hi = day_bounds(day, tz)
        if lo >= end:
            return out
        todays = [o for o in occs if o.start < hi and o.end > lo]
        if todays:
            out.append((day, todays))
        day += timedelta(days=1)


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
