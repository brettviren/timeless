"""Create and modify events: times, repetition, cancellations, metadata."""

import copy
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import attend, color, recur
from .meta import parse_indico, parse_zoom
from .model import Event, new_uid
from .rules import check_tag
from .timeparse import check_tz, parse_duration, parse_time, parse_when


@dataclass
class Changes:
    """Requested changes to an event, as given by a user.

    Text fields hold unparsed user input.  None means "leave unchanged".
    """

    title: str | None = None
    start: str | None = None
    duration: str | None = None
    end: str | None = None
    all_day: bool | None = None
    tz: str | None = None
    repeat: str | None = None          # daily, weekly, ..., or "none"
    interval: int | None = None
    byday: list[str] | None = None
    count: int | None = None
    until: str | None = None
    rrule: str | None = None           # raw RRULE, overrides repeat
    location: str | None = None
    description: str | None = None
    tags: list[str] = field(default_factory=list)
    untag: list[str] = field(default_factory=list)
    zoom: str | None = None
    passcode: str | None = None
    url: str | None = None
    indico: str | None = None
    indico_password: str | None = None
    color: str | None = None           # "" for the source's color
    meta: dict[str, str] = field(default_factory=dict)
    unset: list[str] = field(default_factory=list)

    @property
    def repetition(self) -> bool:
        return any(v is not None for v in (self.repeat, self.interval, self.byday,
                                           self.count, self.until, self.rrule))


def wall_now(now: datetime, tz: str) -> datetime:
    """Naive wall-clock time in tz for an aware now."""
    return now.astimezone(ZoneInfo(tz)).replace(tzinfo=None)


def create(title: str, changes: Changes, now: datetime, tz: str) -> Event:
    """Make a new event from a title and changes (which must give start)."""
    if not changes.start:
        raise ValueError("a start date/time is required")
    event = Event(title=title, start=datetime.min, tz=check_tz(changes.tz or tz))
    changes.title = None
    return apply(event, changes, now)


def apply(event: Event, ch: Changes, now: datetime) -> Event:
    """Apply changes to an event in place and return it."""
    if ch.tz:
        event.tz = check_tz(ch.tz)
    local_now = wall_now(now, event.tz)
    if ch.title is not None:
        event.title = ch.title
    for name in ("location", "description"):
        val = getattr(ch, name)
        if val is not None:
            setattr(event, name, val)

    if ch.start is not None:
        start, has_time = parse_when(ch.start, local_now)
        if ch.all_day is None:
            event.all_day = not has_time
        event.start = start
    if ch.all_day is not None:
        event.all_day = ch.all_day
    if event.all_day:
        event.start = datetime.combine(event.start.date(), time())
    _apply_duration(event, ch, local_now)

    if ch.repetition:
        event.rrule = _repetition(event, ch, local_now)

    _apply_meta(event, ch)
    for tag in ch.untag:
        if tag not in event.tags:
            raise KeyError(f"{event.title!r} is not tagged {tag!r}")
        event.tags.discard(tag)
    event.tags.update(check_tag(t) for t in ch.tags)
    return event


def _apply_duration(event: Event, ch: Changes, local_now: datetime):
    if ch.duration and ch.end:
        raise ValueError("give at most one of duration and end")
    if ch.duration:
        event.duration = parse_duration(ch.duration)
    elif ch.end:
        end, _ = parse_when(ch.end, local_now)
        bare = parse_time(ch.end)
        if bare is not None:  # a time alone means on the start day
            end = datetime.combine(event.start.date(), bare)
        if event.all_day:
            end = datetime.combine(end.date(), time()) + timedelta(days=1)  # inclusive
        event.duration = end - event.start
    elif ch.all_day is not None or ch.start is not None:
        if event.all_day and event.duration % timedelta(days=1):
            event.duration = timedelta(days=1)
        elif not event.all_day and event.duration >= timedelta(days=1) \
                and not event.duration % timedelta(days=1):
            event.duration = timedelta(hours=1)
    if event.duration <= timedelta(0):
        raise ValueError("event must end after it starts")


def _repetition(event: Event, ch: Changes, local_now: datetime) -> str | None:
    if ch.rrule is not None:
        return recur.normalize_rrule(ch.rrule, event.tz) if ch.rrule.strip() else None
    if ch.repeat and ch.repeat.lower() in ("none", "no", "never"):
        return None
    if ch.repeat:
        freq = ch.repeat
    elif event.rrule:  # adjust the existing rule's frequency-independent parts
        parts = recur.parse_rrule(event.rrule)
        freq = {v: k for k, v in recur.FREQS.items()}.get(parts["FREQ"], "weekly")
        if ch.interval is None and "INTERVAL" in parts:
            ch.interval = int(parts["INTERVAL"])
        if ch.byday is None and "BYDAY" in parts:
            ch.byday = parts["BYDAY"].split(",")
    else:
        raise ValueError("give a repeat frequency")
    until = None
    if ch.until:
        until, has_time = parse_when(ch.until, local_now)
        if not has_time:
            until = until.date()
    return recur.build_rrule(freq, event.tz, interval=ch.interval or 1, byday=ch.byday,
                             count=ch.count, until=until)


def _apply_meta(event: Event, ch: Changes):
    meta = dict(ch.meta)
    if ch.zoom:
        for key in [k for k in event.meta if k.startswith("zoom.") and k != "zoom.passcode"]:
            del event.meta[key]
        meta.update(parse_zoom(ch.zoom))
    if ch.passcode is not None:
        meta["zoom.passcode"] = ch.passcode
    if ch.url is not None:
        meta["url"] = ch.url
    if ch.indico:
        for key in [k for k in event.meta if k.startswith("indico.") and k != "indico.password"]:
            del event.meta[key]
        meta.update(parse_indico(ch.indico))
    if ch.indico_password is not None:
        meta["indico.password"] = ch.indico_password
    if ch.color:
        meta[color.KEY] = color.parse(ch.color)
    elif ch.color is not None:
        event.meta.pop(color.KEY, None)
    event.meta.update(meta)
    for key in ch.unset:
        matched = [k for k in event.meta if k == key or k.startswith(key + ".")]
        if not matched:
            raise KeyError(f"no such metadata: {key!r}")
        for k in matched:
            del event.meta[k]


def find_occurrence(event: Event, when: str, now: datetime):
    """The occurrence of a recurring event given by a date or date-time."""
    if not event.rrule:
        raise ValueError(f"{event.title!r} does not repeat")
    dt, has_time = parse_when(when, wall_now(now, event.tz))
    return recur.occurrence_on(event, dt, has_time)


def cancel(event: Event, whens: list[str], now: datetime, undo: bool = False) -> list[datetime]:
    """Cancel (or restore) single occurrences.  Return their starts."""
    done = []
    for when in whens:
        occ = find_occurrence(event, when, now)
        if undo:
            event.exdates.discard(occ.recurrence_id)
        else:
            event.exdates.add(occ.recurrence_id)
        done.append(occ.recurrence_id)
    return done


def end_series(event: Event, when: str, now: datetime) -> datetime:
    """Stop a recurring event so nothing occurs on or after when."""
    if not event.rrule:
        raise ValueError(f"{event.title!r} does not repeat")
    dt, has_time = parse_when(when, wall_now(now, event.tz))
    if not has_time:
        dt = datetime.combine(dt.date(), time())
    if dt <= event.start:
        raise ValueError("that would remove every occurrence; use remove instead")
    event.rrule = recur.truncate(event.rrule, dt.replace(tzinfo=event.zone))
    return dt


def detach(event: Event, when: str, now: datetime) -> Event:
    """Split one occurrence off a recurring event as its own event.

    The occurrence is cancelled in the series and a non-repeating copy is
    returned for the caller to modify and save.
    """
    occ = find_occurrence(event, when, now)
    if occ.recurrence_id in event.exdates:
        raise ValueError(f"the occurrence at {occ.recurrence_id} is cancelled")
    event.exdates.add(occ.recurrence_id)
    single = copy.deepcopy(event)
    single.uid = new_uid()
    single.created = single.updated = ""
    attend.detached(single, occ.recurrence_id)
    single.exdates = set()
    single.start = occ.recurrence_id
    single.meta["timeless.parent"] = event.uid
    single.meta["timeless.recurrence-id"] = occ.recurrence_id.isoformat()
    return single


def shift(event: Event, start: timedelta, end: timedelta, now: datetime,
          on: datetime | None = None) -> Event:
    """Move an event's start and its end by wall-clock amounts.

    With on (an occurrence's naive start in the event's zone) only that
    occurrence of a repeating event moves: it is detached and the copy
    returned for the caller to save along with the series.  Otherwise the
    event itself is changed and returned.
    """
    if event.all_day and (start % timedelta(days=1) or end % timedelta(days=1)):
        raise ValueError("an all-day event moves by whole days")
    if event.rrule and on is None and start:
        raise ValueError("moving a whole series would orphan its cancellations; "
                         "move one occurrence")
    if event.duration + end - start <= timedelta(0):
        raise ValueError("event must end after it starts")
    target = detach(event, f"{on:%Y-%m-%d %H:%M}", now) if on is not None else event
    target.start += start
    target.duration += end - start
    return target
