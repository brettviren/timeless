"""Read when2meet polls and fill in availability from the store.

when2meet has no official API.  This reads the JavaScript arrays that
the poll page embeds (TimeOfSlot, PeopleNames, PeopleIDs,
AvailableAtSlot) and saves availability the way the page does (via
ProcessLogin.php and SaveTimes.php).  It is experimental: a change to
when2meet's page can break it.

Only polls over specific dates are supported, not "days of the week"
polls.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from . import attend
from .http import HTTP
from .model import Event
from .query import window

BASE = "https://www.when2meet.com"


@dataclass
class Poll:
    url: str
    event_id: str
    title: str = ""
    slots: list[int] = field(default_factory=list)          # unix times of slot starts
    people: dict[str, str] = field(default_factory=dict)    # person id -> name
    available: dict[int, set[str]] = field(default_factory=dict)  # slot -> person ids

    @property
    def slot_seconds(self) -> int:
        gaps = [b - a for a, b in zip(self.slots, self.slots[1:]) if b > a]
        return min(gaps) if gaps else 900

    def start(self, slot: int) -> datetime:
        return datetime.fromtimestamp(slot, timezone.utc)


def event_id(url: str) -> str:
    """The poll id from a URL like https://www.when2meet.com/?12345678-AbCdE."""
    m = re.match(r"^(\d+)", urlparse(url).query or "")
    if not m:
        raise ValueError(f"not a when2meet poll URL: {url}")
    return m[1]


def parse(text: str, url: str) -> Poll:
    poll = Poll(url=url, event_id=event_id(url))
    m = re.search(r"<title>\s*(.*?)\s*(?:-\s*When2meet)?\s*</title>", text, re.I | re.S)
    if m:
        poll.title = m[1].strip()
    by_index = {}
    for idx, val in re.findall(r"TimeOfSlot\[(\d+)\]\s*=\s*(\d+)", text):
        by_index[int(idx)] = int(val)
    poll.slots = [by_index[i] for i in sorted(by_index)]
    if not poll.slots:
        raise ValueError("no time slots found in the when2meet page (format changed?)")
    if poll.slots[0] < 946684800:  # before 2000: a days-of-the-week poll
        raise ValueError("days-of-the-week when2meet polls are not supported")
    names = dict(re.findall(r"PeopleNames\[(\d+)\]\s*=\s*'((?:[^'\\]|\\.)*)'", text))
    ids = dict(re.findall(r"PeopleIDs\[(\d+)\]\s*=\s*(\d+)", text))
    poll.people = {ids[i]: names[i].replace("\\'", "'") for i in ids if i in names}
    poll.available = {slot: set() for slot in poll.slots}
    for idx, pid in re.findall(r"AvailableAtSlot\[(\d+)\]\.push\((\d+)\)", text):
        idx = int(idx)
        if idx in by_index:
            poll.available[by_index[idx]].add(pid)
    return poll


def fetch(url: str, http: HTTP | None = None) -> Poll:
    return parse((http or HTTP()).get(url), url)


@dataclass
class Span:
    start: datetime
    end: datetime
    names: list[str]


def best(poll: Poll, minimum: int = 1) -> list[Span]:
    """Runs of consecutive slots with the same, largest-first, set of people.

    Only runs with at least ``minimum`` people are given.
    """
    step = poll.slot_seconds
    spans: list[Span] = []
    prev, prev_slot = None, None
    for slot in poll.slots:
        who = frozenset(poll.available.get(slot, ()))
        if len(who) < minimum:
            prev = None
            continue
        if who == prev and prev_slot is not None and slot - prev_slot == step:
            spans[-1].end = poll.start(slot + step)
        else:
            names = sorted(poll.people.get(p, p) for p in who)
            spans.append(Span(poll.start(slot), poll.start(slot + step), names))
        prev, prev_slot = who, slot
    return sorted(spans, key=lambda s: (-len(s.names), s.start))


BUSY, SKIPPABLE, FREE = "#", "-", "."


def slot_states(poll: Poll, events: list[Event], threshold: int = 0) -> list[str]:
    """For each poll slot: BUSY if an occurrence you attend with importance
    at least threshold overlaps it, else SKIPPABLE if an occurrence you
    attend overlaps it, else FREE.  Events you don't attend are ignored."""
    step = timedelta(seconds=poll.slot_seconds)
    lo, hi = poll.start(poll.slots[0]), poll.start(poll.slots[-1]) + step
    occs = [(o, attend.of(o)) for o in window(events, lo, hi)]
    out = []
    for slot in poll.slots:
        s = poll.start(slot)
        here = [a for o, a in occs if a.attending and o.start < s + step and o.end > s]
        out.append(BUSY if any(a.blocks(threshold) for a in here)
                   else SKIPPABLE if here else FREE)
    return out


def free_slots(poll: Poll, events: list[Event], threshold: int = 0) -> list[bool]:
    """For each poll slot, whether nothing you must attend overlaps it
    (see slot_states)."""
    return [s != BUSY for s in slot_states(poll, events, threshold)]


def login(poll: Poll, name: str, password: str = "", http: HTTP | None = None) -> str:
    """Sign in to the poll as name and return the person id."""
    text = (http or HTTP()).post(f"{BASE}/ProcessLogin.php",
                                 {"id": poll.event_id, "name": name, "password": password,
                                  "_id": ""})
    pid = text.strip()
    if not pid.isdigit():
        raise ValueError(f"when2meet sign in failed: {pid[:80]!r}")
    return pid


def save(poll: Poll, person: str, free: list[bool], http: HTTP | None = None):
    """Set person's availability for every slot of the poll."""
    (http or HTTP()).post(f"{BASE}/SaveTimes.php", {
        "person": person, "event": poll.event_id,
        "slots": ",".join(str(s) for s in poll.slots),
        "availability": "".join("1" if f else "0" for f in free),
        "ChangeToAvailable": "true",
    })


def by_day(poll: Poll, states: list[str], zone) -> list[tuple]:
    """Per local day, a strip like "##.-###" of slot_states."""
    days: dict = {}
    for slot, state in zip(poll.slots, states):
        day = poll.start(slot).astimezone(zone).date()
        days[day] = days.get(day, "") + state
    return sorted(days.items())
