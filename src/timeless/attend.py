"""Attendance: whether you will be at an event and how much it matters.

An attendance marker is a short string such as "yes", "no", "yes 8" or
"3".  Its status says whether you attend ("yes", the default) or the
event is for information only ("no").  Its importance, 0 to 9 (default
5), says which of two overlapping meetings you would skip: the less
important one.

A marker for a whole event, or a repeating series, is kept in the meta
key "attend".  One occurrence of a series may override it under
"attend.YYYYMMDDTHHMM" (its original start in the event's zone); what
the override leaves out comes from the series marker.

An occurrence "blocks" time (makes you unavailable, e.g. when filling a
when2meet poll) when you attend it and its importance is at least a
threshold.
"""

from dataclasses import dataclass
from datetime import datetime

from .model import Event, Occurrence

KEY = "attend"
STATUSES = ("yes", "no")
DEFAULT_IMPORTANCE = 5


@dataclass(frozen=True)
class Attendance:
    status: str = "yes"
    importance: int = DEFAULT_IMPORTANCE

    @property
    def attending(self) -> bool:
        return self.status == "yes"

    def blocks(self, threshold: int = 0) -> bool:
        return self.attending and self.importance >= threshold

    def __str__(self):
        return f"{self.status} {self.importance}"


def parse(text: str) -> tuple[str | None, int | None]:
    """The status and importance a marker gives (None for left out)."""
    status = importance = None
    for word in text.replace(",", " ").split():
        low = word.lower()
        if low in STATUSES:
            status = low
        elif word.isdigit() and 0 <= int(word) <= 9:
            importance = int(word)
        else:
            raise ValueError(f"bad attendance {text!r}: give yes or no and/or "
                             f"an importance 0-9")
    return status, importance


def format_marker(status: str | None, importance: int | None) -> str:
    return " ".join(str(p) for p in (status, importance) if p is not None)


def occurrence_key(rid: datetime) -> str:
    """The meta key overriding attendance of the occurrence with this recurrence id."""
    return f"{KEY}.{rid:%Y%m%dT%H%M}"


def _merge(base: Attendance, marker: str | None) -> Attendance:
    if not marker:
        return base
    status, importance = parse(marker)
    return Attendance(status or base.status,
                      base.importance if importance is None else importance)


def of_event(event: Event) -> Attendance:
    """The event's own (series) attendance."""
    return _merge(Attendance(), event.meta.get(KEY))


def of(occ: Occurrence) -> Attendance:
    """Attendance of one occurrence: the series marker, then any override."""
    base = of_event(occ.event)
    if not occ.event.rrule:
        return base
    return _merge(base, occ.event.meta.get(occurrence_key(occ.recurrence_id)))


def mark(event: Event, status: str | None = None, importance: int | None = None,
         rid: datetime | None = None):
    """Set attendance of the event, or of the occurrence with recurrence id rid.

    Given parts are merged with what the marker already says.
    """
    if status is not None and status not in STATUSES:
        raise ValueError(f"attendance status must be one of {', '.join(STATUSES)}")
    if importance is not None and not 0 <= importance <= 9:
        raise ValueError("importance must be 0 to 9")
    key = KEY if rid is None else occurrence_key(rid)
    old_status, old_importance = parse(event.meta.get(key, ""))
    marker = format_marker(old_status if status is None else status,
                           old_importance if importance is None else importance)
    if marker:
        event.meta[key] = marker


def set_status(event: Event, status: str | None, rid: datetime | None = None):
    """Set (or with None, drop) just the status of a marker, keeping its
    importance."""
    if status is not None and status not in STATUSES:
        raise ValueError(f"attendance status must be one of {', '.join(STATUSES)}")
    key = KEY if rid is None else occurrence_key(rid)
    _, importance = parse(event.meta.get(key, ""))
    marker = format_marker(status, importance)
    if marker:
        event.meta[key] = marker
    else:
        event.meta.pop(key, None)


def _rid(occ: Occurrence) -> datetime | None:
    return occ.recurrence_id if occ.event.rrule else None


def toggle(occ: Occurrence) -> Attendance:
    """Flip whether you attend an occurrence (of a repeating event, just
    that one) and return its new attendance.  The status is kept
    explicit, so that endpoints send it (e.g. accept in Google)."""
    set_status(occ.event, "no" if of(occ).attending else "yes", _rid(occ))
    return of(occ)


def adjust(occ: Occurrence, step: int) -> Attendance:
    """Raise (or with a negative step, lower) an occurrence's importance,
    within 0-9, and return its new attendance."""
    mark(occ.event, importance=max(0, min(9, of(occ).importance + step)), rid=_rid(occ))
    return of(occ)


def circled(importance: int) -> str:
    """An importance as a circled digit: ⓪ to ⑨."""
    return "⓪" if importance == 0 else chr(ord("①") + importance - 1)


def explicit_status(occ: Occurrence) -> str | None:
    """The status markers give an occurrence, None if they leave it to
    the default."""
    status, _ = parse(occ.event.meta.get(KEY, ""))
    if occ.event.rrule:
        own, _ = parse(occ.event.meta.get(occurrence_key(occ.recurrence_id), ""))
        status = own or status
    return status


def clear(event: Event, rid: datetime | None = None, everything: bool = False):
    """Drop the event's marker (and with everything, all occurrence overrides),
    or only the override of the occurrence with recurrence id rid."""
    if rid is not None:
        event.meta.pop(occurrence_key(rid), None)
        return
    event.meta.pop(KEY, None)
    if everything:
        for key in overrides(event):
            del event.meta[key]


def overrides(event: Event) -> dict[str, str]:
    """The event's per-occurrence markers by meta key."""
    return {k: v for k, v in event.meta.items() if k.startswith(KEY + ".")}


def markers(meta: dict[str, str]) -> dict[str, str]:
    """The attendance part of event meta: series marker and overrides."""
    return {k: v for k, v in meta.items() if k == KEY or k.startswith(KEY + ".")}


def detached(event: Event, rid: datetime):
    """Fix the markers of an occurrence copied out of its series (see
    edit.detach): its override becomes its own marker."""
    marker = str(of(Occurrence(event, rid.replace(tzinfo=event.zone))))
    event.rrule = None
    for key in overrides(event):
        del event.meta[key]
    if event.meta.get(KEY) or marker != str(Attendance()):
        event.meta[KEY] = marker


@dataclass(frozen=True)
class Skip:
    """Why you would not be at an occurrence: you don't attend it, or a
    more important overlapping occurrence (winner) takes the time."""

    winner: Occurrence | None = None


def _rivals(occs: list[Occurrence], att: list[Attendance], i: int) -> list[int]:
    """Indices of attended occurrences overlapping occurrence i."""
    occ = occs[i]
    return [j for j, o in enumerate(occs) if j != i and att[j].attending
            and o.start < occ.end and o.end > occ.start]


def skipped(occs: list[Occurrence]) -> list[Skip | None]:
    """For each occurrence, why you would not be at it, or None if you
    would.  Occurrences of equal importance don't beat each other."""
    att = [of(o) for o in occs]
    out: list[Skip | None] = []
    for i in range(len(occs)):
        if not att[i].attending:
            out.append(Skip())
            continue
        rivals = [j for j in _rivals(occs, att, i) if att[j].importance > att[i].importance]
        best = max(rivals, key=lambda j: att[j].importance, default=None)
        out.append(None if best is None else Skip(occs[best]))
    return out


def contested(occs: list[Occurrence]) -> list[bool]:
    """For each occurrence, whether you attend it and it overlaps another
    you attend.  All-day occurrences contest only by winning (they are
    more important), so that a day-long entry doesn't put every meeting
    of the day in conflict."""
    att = [of(o) for o in occs]
    return [att[i].attending and any(
                not (occs[j].event.all_day or occs[i].event.all_day)
                or att[j].importance != att[i].importance
                for j in _rivals(occs, att, i))
            for i in range(len(occs))]
