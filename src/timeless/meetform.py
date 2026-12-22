"""A scheduling, and what someone said in it, as forms of text fields.

Like timeless.form for events: values give the fields, save applies an
edited copy of them, raising ValueError for what can't be read.
"""

from datetime import date, datetime

from . import constraint, schedule
from .model import Entry, Scheduling
from .store import Store
from .timeparse import check_tz, format_duration, parse_duration, parse_when

SCHEDULING_FIELDS = [
    ("title", "Title"),
    ("first", "From"),
    ("last", "To"),
    ("tz", "Time zone"),
    ("length", "Meeting length"),
    ("slot", "Slot"),
    ("importance", "Importance"),
    ("me", "Your name"),
    ("bounds", "Bounds"),
]

SCHEDULING_HINTS = {
    "first": "the first day it may be: 2027-01-11, mon, next mon",
    "last": "the last day it may be",
    "length": "how long the meeting lasts: 1h, 45m",
    "slot": "the steps it may start at: 30m, 15m",
    "importance": "your events this important (0-9) or more make you busy, less maybe",
    "me": "you among the people (from your calendar); empty to leave yourself out",
    "bounds": "when it may be, a line each: weekdays 9am-5pm, busy fri; or free weekdays 09:00-17:00",
}

ENTRY_FIELDS = [
    ("subject", "Who"),
    ("tz", "Time zone"),
    ("written", "Written on"),
    ("source", "Text"),
    ("elements", "Constraints"),
]

ENTRY_HINTS = {
    "subject": "who it is from or about (unless the text names them)",
    "tz": "the zone the times are in; empty for the person's (or what the text says)",
    "written": "when it was written, for tomorrow, next week and a lone Friday",
    "source": "paste what they wrote; ctrl+r reads it into constraints",
    "elements": "STATE DAYS [TIMES] [ZONE] a line each: free all, busy 2027-01-08 15:00-16:00",
}

MULTILINE = {"bounds", "source", "elements"}


def scheduling_values(sched: Scheduling) -> dict[str, str]:
    return {
        "title": sched.title, "first": f"{sched.first}", "last": f"{sched.last}",
        "tz": sched.tz, "length": format_duration(sched.length),
        "slot": format_duration(sched.slot), "importance": str(sched.importance),
        "me": sched.me, "bounds": sched.bounds,
    }


def blank_scheduling(first: date, last: date, tz: str) -> dict[str, str]:
    return scheduling_values(Scheduling("", first, last, tz))


def _day(text: str, now: datetime) -> date:
    return parse_when(text, now.replace(tzinfo=None))[0].date()


def save_scheduling(store: Store, sched: Scheduling | None, fields: dict[str, str],
                    now: datetime) -> Scheduling:
    """Create (sched None) or change a scheduling from its fields."""
    if not fields["title"].strip():
        raise ValueError("give a title")
    if not fields["importance"].strip().isdigit():
        raise ValueError("importance is a number 0 to 9")
    out = sched or Scheduling("", date.today(), date.today(), "UTC")
    out.title = fields["title"].strip()
    out.first, out.last = _day(fields["first"], now), _day(fields["last"], now)
    out.tz = check_tz(fields["tz"].strip())
    out.length, out.slot = parse_duration(fields["length"]), parse_duration(fields["slot"])
    out.importance = int(fields["importance"])
    out.me = fields["me"].strip()
    out.bounds = schedule.read_bounds(out, fields["bounds"])
    return store.save_scheduling(out)


def entry_values(entry: Entry) -> dict[str, str]:
    return {"subject": entry.subject, "tz": entry.tz,
            "written": f"{entry.written}" if entry.written else "",
            "source": entry.source, "elements": entry.elements}


def blank_entry(written: date, subject: str = "") -> dict[str, str]:
    return {"subject": subject, "tz": "", "written": f"{written}", "source": "", "elements": ""}


def read_fields(store: Store, sched: Scheduling, fields: dict[str, str], now: datetime,
                yours: str) -> tuple[str, str, list[str]]:
    """The constraints and zone the text field reads as, and notes."""
    found, notes = schedule.read(sched, fields["subject"].strip() or None, fields["source"],
                                 tz=fields["tz"].strip(), written=_day(fields["written"], now),
                                 names=schedule.names(store, sched), yours=yours)
    if len(found) > 1:
        notes.append("about " + ", ".join(e.subject for e in found)
                     + ": saved as one entry each when the constraints are left empty")
    return found[0].elements, found[0].tz, notes


def save_entry(store: Store, sched: Scheduling, entry: Entry | None, fields: dict[str, str],
               now: datetime, yours: str) -> tuple[list[Entry], list[str]]:
    """Add entries (entry None) or change one from the fields.  A new one
    is read from the text unless constraints are given (one entry for
    each person the text speaks of); a changed text is read again unless
    the constraints were changed too."""
    subject = fields["subject"].strip()
    written = _day(fields["written"], now) if fields["written"].strip() else None
    names = schedule.names(store, sched)
    if entry is None:
        found, notes = schedule.read(sched, subject or None, fields["source"], fields["elements"],
                                     fields["tz"].strip(), written or now.date(), names, yours)
        return [store.save_entry(sched.uid, e) for e in found], notes
    before = entry_values(entry)
    changed = {k for k in fields if fields[k].strip() != before[k].strip()}
    if not subject:
        raise ValueError("say who it is about")
    constraint.parse_all(fields["elements"])
    notes = schedule.revise(
        sched, entry, subject if "subject" in changed else None,
        fields["tz"].strip() if "tz" in changed else None,
        fields["elements"] if "elements" in changed else None,
        fields["source"] if "source" in changed and "elements" not in changed else None,
        written if "written" in changed else None, known=names, yours=yours)
    if "source" in changed and "elements" in changed:
        entry.source = fields["source"]
    return [store.save_entry(sched.uid, entry)], notes
