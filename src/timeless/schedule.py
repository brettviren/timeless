"""Find a time to meet: schedulings, what people say, the times that suit.

A scheduling looks for a meeting of some length between two dates.  Its
bounds, constraint elements in the scheduling's zone such as "free
weekdays 09:00-17:00", say which times are possible at all; "busy"
bounds take times out again.  Time is cut into slots (30 minutes by
default).

Each person (subject) says when they are free, busy or maybe through
entries: constraint elements (see timeless.constraint), given directly
or read from pasted text (see timeless.interpret), the text kept for
reading again.  An entry's times are in its zone, else its subject's,
else the scheduling's, unless an element names its own; so a wrong zone
is put right afterwards by setting the entry's or subject's zone.
Entries apply in order, each over those before, so that a follow-up
message corrects an earlier one.  Times nobody spoke of are unknown.

You take part as the subject the scheduling calls "me" (unless that is
empty): free, except while your calendar has an occurrence you attend,
which makes you busy when it is at least as important as the scheduling,
else maybe (you would skip it).  The calendar is read every time, so
this follows its changes.  Your own entries apply over it.
"""

import bisect
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from . import attend, constraint, interpret
from .model import Entry, Event, Occurrence, Scheduling, Subject
from .query import window

FREE, BUSY, MAYBE = "free", "busy", "maybe"
ORDER = {BUSY: 0, None: 1, MAYBE: 2, FREE: 3}   # worst first


# ---- reading what people say


def reading_context(sched: Scheduling, written: date, names=(), yours: str = "",
                    state: str | None = None) -> interpret.Context:
    return interpret.Context(ref=written, first=sched.first, last=sched.last,
                             length=int(sched.length.total_seconds() // 60),
                             names=tuple(names), yours=yours, state=state)


def read(sched: Scheduling, subject: str | None, text: str = "", elements: str = "",
         tz: str = "", written: date | None = None, names=(), yours: str = ""
         ) -> tuple[list[Entry], list[str]]:
    """Entries from elements (about subject) or else from free-form text
    (about whoever it names, else subject), and notes on the reading.
    A zone given here wins over one the text gives."""
    written = written or sched.first
    if tz:
        tz = constraint.check_tz(tz)
    if elements.strip():
        if not subject:
            raise ValueError("say who the constraints are about")
        parsed = constraint.parse_all(elements)
        return [Entry(subject, constraint.format_all(parsed), text, tz, written)], []
    if not text.strip():
        raise ValueError("give some text or constraints")
    out, notes = [], []
    for reading in interpret.interpret(text, reading_context(sched, written, names, yours)):
        who = reading.subject or subject
        if not reading.elements:
            notes += [f"{who or 'writer'}: {n}" for n in reading.notes]
            continue
        if not who:
            raise ValueError("say who this is from (the text doesn't name anyone)")
        out.append(Entry(who, constraint.format_all(reading.elements), text,
                         tz or reading.tz, written))
        notes += [f"{who}: {n}" for n in reading.notes]
    if not out:
        raise ValueError("found no times in the text" + (f" ({'; '.join(notes)})" if notes else ""))
    return out, notes


def read_bounds(sched: Scheduling, text: str) -> str:
    """Bounds as constraint text, from lines of constraints or of free
    form (in which times are free unless said otherwise)."""
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            out.append(constraint.parse(line))
            continue
        except ValueError:
            pass
        readings = interpret.interpret(line, reading_context(sched, sched.first, state=FREE))
        found = [e for r in readings for e in r.elements]
        if not found:
            raise ValueError(f"can not read bounds {line.strip()!r}")
        zone = next((r.tz for r in readings if r.tz), "")
        out += [constraint.Element(e.state, e.days, e.times, e.tz or zone) for e in found]
    return constraint.format_all(out)


# ---- working it out


@dataclass
class Result:
    sched: Scheduling
    slots: list[datetime]                 # starts of slots within the bounds
    people: list[str]
    states: dict[str, list[str | None]]   # person -> state at each slot
    overlay: list[list[Occurrence]]       # your calendar at each slot
    zones: dict[str, str]                 # person -> their zone
    why: dict[str, list[str]]             # person -> what set their state at each slot

    def __post_init__(self):
        zone = ZoneInfo(self.sched.tz)
        self.at = {}
        for i, s in enumerate(self.slots):
            local = s.astimezone(zone)
            self.at[local.date(), local.time()] = i

    def local(self, i: int) -> datetime:
        return self.slots[i].astimezone(ZoneInfo(self.sched.tz))

    def current(self, when: datetime) -> int | None:
        """The slot the aware time when falls in, if any."""
        return next((i for i, s in enumerate(self.slots) if s <= when < s + self.sched.slot),
                    None)

    def attributed(self, i: int) -> list[tuple[str, str | None, str]]:
        """Each person's state at slot i and why: "#2" (the entry that
        said so) or, for you, the events that make you busy or maybe."""
        return [(p, self.states[p][i], self.why[p][i]) for p in self.people]

    def tally(self, i: int) -> dict[str | None, list[str]]:
        """Who is in which state at slot i."""
        out: dict[str | None, list[str]] = {FREE: [], MAYBE: [], BUSY: [], None: []}
        for person in self.people:
            out[self.states[person][i]].append(person)
        return out

    def days(self, among: list[date] | None = None) -> list[date]:
        """Days with slots (of those among)."""
        have = sorted({d for d, _ in self.at})
        return have if among is None else [d for d in among if d in set(have)]

    def times(self, days: list[date]) -> list[time]:
        """Times of day of the slots on days."""
        wanted = set(days)
        return sorted({t for d, t in self.at if d in wanted})


def _all_slots(sched: Scheduling) -> list[datetime]:
    zone = ZoneInfo(sched.tz)
    lo = datetime.combine(sched.first, time(), zone).astimezone(timezone.utc)
    hi = datetime.combine(sched.last + timedelta(days=1), time(), zone).astimezone(timezone.utc)
    out, s = [], lo
    while s < hi:
        out.append(s)
        s += sched.slot
    return out


def _paint(values: list, slots: list[datetime], spans, value):
    """Set values at the slots starting within spans."""
    for lo, hi in spans:
        for i in range(bisect.bisect_left(slots, lo), bisect.bisect_left(slots, hi)):
            values[i] = value


def _spans(element: constraint.Element, tz: str, sched: Scheduling):
    # a day either side, for zones away from the scheduling's
    return constraint.intervals(element, tz, sched.first - timedelta(days=1),
                                sched.last + timedelta(days=1))


def bounded(sched: Scheduling) -> list[datetime]:
    """The slots within the scheduling's bounds."""
    every = _all_slots(sched)
    inside = [False] * len(every)
    for el in constraint.parse_all(sched.bounds):
        _paint(inside, every, _spans(el, sched.tz, sched), el.state != BUSY)
    return [s for s, ok in zip(every, inside) if ok]


def people(sched: Scheduling, subjects: list[Subject], entries: list[Entry]) -> list[str]:
    """Who takes part: you first, then in order of what they said."""
    out = [sched.me] if sched.me else []
    for name in [e.subject for e in sorted(entries, key=lambda e: e.seq)] \
            + [s.name for s in subjects]:
        if name not in out:
            out.append(name)
    return out


def evaluate(sched: Scheduling, subjects: list[Subject], entries: list[Entry],
             events: list[Event]) -> Result:
    """Everyone's state at every slot within the bounds."""
    slots = bounded(sched)
    zones = {s.name: s.tz for s in subjects if s.tz}
    names = people(sched, subjects, entries)
    states: dict[str, list[str | None]] = {n: [None] * len(slots) for n in names}
    why: dict[str, list[str]] = {n: [""] * len(slots) for n in names}
    overlay: list[list[Occurrence]] = [[] for _ in slots]
    if slots:
        found = window(events, slots[0], slots[-1] + sched.slot)
        for occ in found:
            lo = bisect.bisect_right(slots, occ.start - sched.slot)
            for i in range(lo, bisect.bisect_left(slots, occ.end)):
                overlay[i].append(occ)
    if sched.me:
        mine, reasons = states[sched.me], why[sched.me]
        for i, occs in enumerate(overlay):
            marks = [(o, attend.of(o)) for o in occs]
            blocking = [(o, a) for o, a in marks if a.blocks(sched.importance)]
            attended = [(o, a) for o, a in marks if a.attending]
            mine[i] = BUSY if blocking else MAYBE if attended else FREE
            reasons[i] = ", ".join(f"{o.event.title} {attend.circled(a.importance)}"
                                   for o, a in blocking or attended)
    for entry in sorted(entries, key=lambda e: e.seq):
        tz = entry.tz or zones.get(entry.subject) or sched.tz
        for el in constraint.parse_all(entry.elements):
            spans = _spans(el, tz, sched)
            _paint(states[entry.subject], slots, spans, el.state)
            _paint(why[entry.subject], slots, spans, f"#{entry.seq}")
    return Result(sched, slots, names, states, overlay,
                  {n: zones.get(n, "") for n in names}, why)


@dataclass
class Option:
    """A span the meeting fits in, starting any slot from start until end
    less the meeting length, with the same people free throughout."""

    start: datetime
    end: datetime
    free: list[str]
    maybe: list[str]
    busy: list[str]
    unknown: list[str]
    why: dict[str, list[str]] = field(default_factory=dict)   # see Result.attributed

    def state_of(self, person: str) -> str | None:
        return FREE if person in self.free else MAYBE if person in self.maybe \
            else BUSY if person in self.busy else None

    def attributed(self) -> list[tuple[str, str | None, str]]:
        """Everyone not free, worst first, with why: (person, state, why)."""
        out = [(p, BUSY, ", ".join(self.why.get(p, ()))) for p in self.busy]
        out += [(p, None, "") for p in self.unknown]
        return out + [(p, MAYBE, ", ".join(self.why.get(p, ()))) for p in self.maybe]


def options(result: Result) -> list[Option]:
    """Where the meeting fits within the bounds, each start's people
    joined into spans where they stay the same.  A person is busy if
    busy at any slot of the meeting, else unknown if unknown at any, else
    maybe if maybe at any, else free."""
    sched, slots = result.sched, result.slots
    need = max(1, -(-sched.length // sched.slot))
    out: list[Option] = []
    for i in range(len(slots) - need + 1):
        if slots[i + need - 1] - slots[i] != (need - 1) * sched.slot:
            continue
        groups: dict[str | None, list[str]] = {FREE: [], MAYBE: [], BUSY: [], None: []}
        why: dict[str, list[str]] = {}
        for person in result.people:
            states = result.states[person][i:i + need]
            worst = min(states, key=lambda s: ORDER[s])
            groups[worst].append(person)
            if worst in (BUSY, MAYBE):
                why[person] = list(dict.fromkeys(
                    r for st, r in zip(states, result.why[person][i:i + need])
                    if st == worst and r))
        start = result.local(i)
        prev = out[-1] if out else None
        if prev and prev.end - sched.length == start - sched.slot \
                and (prev.free, prev.maybe, prev.busy, prev.unknown) \
                == (groups[FREE], groups[MAYBE], groups[BUSY], groups[None]):
            prev.end = start + sched.length
            for person, reasons in why.items():
                prev.why[person] = list(dict.fromkeys(prev.why.get(person, []) + reasons))
        else:
            out.append(Option(start, start + sched.length, groups[FREE], groups[MAYBE],
                              groups[BUSY], groups[None], why))
    return out


def best(result: Result, count: int = 5) -> list[Option]:
    """The options with fewest busy, then most free, then fewest maybe."""
    ranked = sorted(options(result), key=lambda o: (len(o.busy), -len(o.free), len(o.maybe),
                                                    o.start))
    return ranked[:count]


def standing(result: Result, opts: list[Option]) -> dict[str, dict[str | None, int]]:
    """For each person, in how many of opts they are free, maybe, busy
    or unknown: who would lose out, when no time suits everyone."""
    out = {p: {FREE: 0, MAYBE: 0, BUSY: 0, None: 0} for p in result.people}
    for opt in opts:
        for person in result.people:
            out[person][opt.state_of(person)] += 1
    return out


def unanimous(result: Result) -> bool:
    """Whether some time suits everyone."""
    return any(len(o.free) == len(result.people) for o in options(result))


def best_of_day(result: Result, day: date) -> Option | None:
    """The best option starting on day."""
    found = [o for o in options(result) if o.start.date() == day]
    return min(found, key=lambda o: (len(o.busy), -len(o.free), len(o.maybe), o.start),
               default=None)


SYMBOLS = {FREE: "✓", MAYBE: "~", BUSY: "✗", None: "?"}


def missing(attributed, why: bool = False) -> str:
    """Who is not free, from (person, state, why) triples, like
    "✗Bob ?Carol ~me" (with why: "✗Bob (#2)")."""
    order = sorted((a for a in attributed if a[1] != FREE), key=lambda a: ORDER[a[1]])
    return " ".join(SYMBOLS[state] + person + (f" ({reason})" if why and reason else "")
                    for person, state, reason in order)


STATE_NAMES = {FREE: "free", MAYBE: "maybe", BUSY: "busy", None: "unknown"}


def grouped(attributed) -> list[tuple[str | None, list[str]]]:
    """(state, ["Bob (#2)", ...]) from (person, state, why) triples, free
    first, the states nobody is in left out."""
    out = []
    for state in (FREE, MAYBE, BUSY, None):
        names = [p + (f" ({why})" if why and state != FREE else "")
                 for p, st, why in attributed if st == state]
        if names:
            out.append((state, names))
    return out


def label(tally: dict[str | None, list[str]]) -> str:
    """How many can make it, like "3/4", or "3+1/4" with one maybe."""
    total = sum(len(v) for v in tally.values())
    maybe = f"+{len(tally[MAYBE])}" if tally[MAYBE] else ""
    return f"{len(tally[FREE])}{maybe}/{total}"


def grade(tally: dict[str | None, list[str]]) -> str:
    """"all" free, "busy" if anyone is, else "open" (some maybe or unknown)."""
    if tally[BUSY]:
        return "busy"
    return "all" if not tally[MAYBE] and not tally[None] else "open"


# ---- changing what was said


def load(store, sched: Scheduling, events: list[Event] | None = None) -> Result:
    """Evaluate a scheduling as the store has it."""
    return evaluate(sched, store.subjects(sched.uid), store.entries(sched.uid),
                    store.events() if events is None else events)


def names(store, sched: Scheduling) -> list[str]:
    return people(sched, store.subjects(sched.uid), store.entries(sched.uid))


def revise(sched: Scheduling, entry: Entry, subject: str | None = None, tz: str | None = None,
           elements: str | None = None, text: str | None = None, written: date | None = None,
           reread: bool = False, known=(), yours: str = "") -> list[str]:
    """Change an entry: who it is about, its zone ("" for its subject's),
    its constraints, or its text (which is read again, as with reread),
    and when it was written.  Return notes on any reading."""
    if subject:
        entry.subject = subject
    if tz is not None:
        entry.tz = constraint.check_tz(tz) if tz else ""
    if written is not None:
        entry.written = written
    if elements is not None:
        entry.elements = constraint.format_all(constraint.parse_all(elements))
    if text is not None:
        entry.source, reread = text, True
    if not reread:
        return []
    if not entry.source.strip():
        raise ValueError("the entry has no text to read")
    ctx = reading_context(sched, entry.written or sched.first, known, yours)
    readings = interpret.interpret(entry.source, ctx)
    mine = [r for r in readings if r.subject in (None, entry.subject)] or readings
    found = [e for r in mine for e in r.elements]
    if not found:
        raise ValueError("found no times in the text")
    entry.elements = constraint.format_all(found)
    if tz is None and any(r.tz for r in mine):
        entry.tz = next(r.tz for r in mine if r.tz)
    return [n for r in mine for n in r.notes]
