"""Core data model: events (possibly recurring) and their occurrences."""

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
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
