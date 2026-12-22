"""Core data model: events (possibly recurring), their occurrences, and
schedulings (finding a time to meet)."""

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo


def new_uid() -> str:
    return uuid.uuid4().hex


@dataclass
class Event:
    """A calendar entry, possibly repeating.

    ``start`` is a naive wall-clock time in zone ``tz``.  For all-day
    events it is midnight and ``duration`` is a whole number of days.
    ``rrule`` is an RFC 5545 RRULE value (without the "RRULE:" prefix and
    without DTSTART).  ``exdates`` holds the naive wall-clock starts of
    cancelled occurrences.  ``meta`` is free-form string key/value data
    with dotted keys such as "zoom.id" or "indico.url".
    """

    title: str
    start: datetime
    tz: str
    duration: timedelta = timedelta(hours=1)
    all_day: bool = False
    rrule: str | None = None
    location: str = ""
    description: str = ""
    tags: set[str] = field(default_factory=set)
    meta: dict[str, str] = field(default_factory=dict)
    exdates: set[datetime] = field(default_factory=set)
    uid: str = field(default_factory=new_uid)
    created: str = ""
    updated: str = ""
    deleted: bool = False
    origin: str = "cli"

    @property
    def short(self) -> str:
        return self.uid[:8]

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.tz)

    @property
    def aware_start(self) -> datetime:
        return self.start.replace(tzinfo=self.zone)

    @property
    def recurring(self) -> bool:
        return bool(self.rrule)

    def content_hash(self) -> str:
        """A digest of everything an endpoint might send out."""
        data = [self.title, self.start.isoformat(), self.tz,
                int(self.duration.total_seconds()), self.all_day, self.rrule or "",
                sorted(d.isoformat() for d in self.exdates), self.location,
                self.description, sorted(self.meta.items()), sorted(self.tags)]
        return hashlib.sha1(json.dumps(data).encode()).hexdigest()


@dataclass(frozen=True)
class Occurrence:
    """One concrete instance of an event.  ``start`` is time zone aware."""

    event: Event
    start: datetime

    @property
    def end(self) -> datetime:
        if self.event.all_day:
            # Add calendar days in the event zone, not elapsed time.
            naive = self.start.replace(tzinfo=None) + self.event.duration
            return naive.replace(tzinfo=self.start.tzinfo)
        return self.start + self.event.duration

    @property
    def recurrence_id(self) -> datetime:
        """Naive wall-clock start in the event zone (the exdate key)."""
        return self.start.astimezone(self.event.zone).replace(tzinfo=None)


# finding a time to meet (see timeless.schedule)

DEFAULT_BOUNDS = "free weekdays 09:00-17:00"


@dataclass
class Scheduling:
    title: str
    first: date
    last: date
    tz: str
    length: timedelta = timedelta(hours=1)
    slot: timedelta = timedelta(minutes=30)
    importance: int = 5
    bounds: str = DEFAULT_BOUNDS
    me: str = "me"
    uid: str = field(default_factory=new_uid)
    created: str = ""
    updated: str = ""
    deleted: bool = False

    @property
    def short(self) -> str:
        return self.uid[:8]

    def check(self):
        """Raise ValueError if the scheduling makes no sense (bounds are
        checked where they are read, see schedule)."""
        if self.last < self.first:
            raise ValueError("the scheduling ends before it starts")
        if self.slot <= timedelta(0) or self.length <= timedelta(0):
            raise ValueError("the meeting length and slot must be more than nothing")
        if not 0 <= self.importance <= 9:
            raise ValueError("importance must be 0 to 9")


@dataclass
class Subject:
    """A person taking part, and the zone their entries are in by default."""

    name: str
    tz: str = ""


@dataclass
class Entry:
    """Something a person said: constraint elements, from source text."""

    subject: str
    elements: str
    source: str = ""
    tz: str = ""                   # "" for the subject's zone
    written: date | None = None    # when, for "tomorrow" and the like in source
    seq: int = 0                   # order of application, 0 for last
    uid: str = field(default_factory=new_uid)
    created: str = ""
    updated: str = ""

    @property
    def short(self) -> str:
        return self.uid[:8]
