"""Org mode agenda files.

Push writes a file fully managed by timeless: one top level heading per
event with its UID and metadata in a properties drawer and active
timestamps that org-agenda shows.  Simple repetition becomes an org
repeater (e.g. +1w).  Rules org can not express (BYDAY lists, COUNT,
UNTIL, cancelled occurrences, a different time zone) are expanded into
one timestamp per occurrence over a window of days.

Pull reads headings with active timestamps from any org file.  Entries
written by push are recognized by their TIMELESS_UID property and only
those changed since the last sync are applied.  Removing such a heading
removes the event.  For expanded entries only the title, location,
description and metadata are taken back; their times are kept.

Config keys:
  path       the org file (required)
  direction  pull, push or both (default both)
  push, redact, tags   routing, see Endpoint in base.py
  timezone   zone of org timestamps (default: the timeless timezone)
  horizon    days ahead to expand complex repetition (default 90)
  past       days back to expand complex repetition (default 7)
"""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import attend, recur
from ..model import Event
from ..store import Store
from .base import Endpoint, EndpointError, SyncReport

DAYNAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
RESERVED = {"TIMELESS_UID", "TIMELESS_TZ", "TIMELESS_RRULE", "TIMELESS_EXPANDED",
            "TIMELESS_TAGS", "LOCATION"}
REPEAT_UNITS = {"DAILY": "d", "WEEKLY": "w", "MONTHLY": "m", "YEARLY": "y"}
TODO_WORDS = {"TODO", "DONE", "NEXT", "WAITING", "HOLD", "CANCELED", "CANCELLED"}

_TS = (r"<(?P<d{n}>\d{{4}}-\d{{2}}-\d{{2}})(?:\s+[^\s\d>]+)?"
       r"(?:\s+(?P<t{n}>\d{{1,2}}:\d{{2}})(?:-(?P<e{n}>\d{{1,2}}:\d{{2}}))?)?"
       r"(?:\s+[.+]?\+(?P<rn{n}>\d+)(?P<ru{n}>[hdwmy]))?(?:\s+-{{1,2}}\d+[hdwmy])?>")
STAMP_RE = re.compile(_TS.format(n=1) + "(?:--" + _TS.format(n=2) + ")?")
HEADING_RE = re.compile(r"^(\*+)\s+(.*?)\s*$")
PROP_RE = re.compile(r"^\s*:([^:\s]+):\s*(.*?)\s*$")


@dataclass
class Stamp:
    start: datetime
    end: datetime
    all_day: bool
    repeat: tuple[int, str] | None = None

    def rrule(self) -> str | None:
        if not self.repeat or self.repeat[1] == "h":
            return None
        n, unit = self.repeat
        freq = {v: k for k, v in REPEAT_UNITS.items()}[unit]
        return f"FREQ={freq}" + (f";INTERVAL={n}" if n != 1 else "")


@dataclass
class OrgEntry:
    title: str
    props: dict[str, str] = field(default_factory=dict)
    stamps: list[Stamp] = field(default_factory=list)
    body: str = ""
    raw: str = ""

    @property
    def etag(self) -> str:
        return etag(self.raw)


def etag(text: str) -> str:
    lines = [ln.rstrip() for ln in text.strip("\n").splitlines()]
    return hashlib.sha1("\n".join(lines).strip().encode()).hexdigest()


# ---- writing


def org_stamp(start: datetime, end: datetime, all_day: bool, repeat: str = "") -> str:
    """Org timestamp(s) for naive start/end; end is exclusive for all-day."""
    def day(d):
        return f"{d:%Y-%m-%d} {DAYNAMES[d.weekday()]}"
    rep = f" {repeat}" if repeat else ""
    if all_day:
        last = end - timedelta(days=1)
        if last.date() <= start.date():
            return f"<{day(start)}{rep}>"
        return f"<{day(start)}{rep}>--<{day(last)}>"
    if end.date() == start.date():
        return f"<{day(start)} {start:%H:%M}-{end:%H:%M}{rep}>"
    return f"<{day(start)} {start:%H:%M}{rep}>--<{day(end)} {end:%H:%M}>"


def org_repeater(event: Event, tz: str) -> str | None:
    """An org repeater like '+2w' if the event's rule is that simple."""
    if not event.rrule or event.exdates or event.tz != tz:
        return None
    parts = recur.parse_rrule(event.rrule)
    extra = set(parts) - {"FREQ", "INTERVAL", "BYDAY"}
    if extra or parts["FREQ"] not in REPEAT_UNITS:
        return None
    if "BYDAY" in parts and (parts["FREQ"] != "WEEKLY"
                             or parts["BYDAY"] != recur.DAYCODES[event.start.weekday()]):
        return None
    return f"+{parts.get('INTERVAL', '1')}{REPEAT_UNITS[parts['FREQ']]}"


def render_entry(event: Event, tz: str, start: datetime, end: datetime,
                 redact: str | None = None) -> str:
    """The org text for one event; complex rules expand in [start, end).

    If redact is given it is the title shown in place of all details.
    """
    zone = ZoneInfo(tz)
    props = {"TIMELESS_UID": event.uid}
    if redact:
        pass
    elif event.location:
        props["LOCATION"] = event.location
    if event.tz != tz and not redact:
        props["TIMELESS_TZ"] = event.tz
    repeat = org_repeater(event, tz)
    if event.rrule and not redact:
        props["TIMELESS_RRULE"] = event.rrule
    if event.rrule and not repeat:
        props["TIMELESS_EXPANDED"] = "t"
    if event.tags and not redact:
        props["TIMELESS_TAGS"] = " ".join(sorted(event.tags))
    for key, val in ({} if redact else event.meta).items():
        props[key] = " ".join(val.split())

    if event.rrule and not repeat:
        occs = recur.occurrences(event, start, end)
    else:
        occs = recur.occurrences(event, event.aware_start, event.aware_start + timedelta(seconds=1))
    stamps = []
    for occ in occs:
        s = occ.start.astimezone(zone).replace(tzinfo=None)
        e = occ.end.astimezone(zone).replace(tzinfo=None)
        stamps.append(org_stamp(s, e, event.all_day, repeat or ""))

    lines = [f"* {redact or event.title}", ":PROPERTIES:"]
    lines += [f":{k}: {v}" for k, v in props.items()]
    lines.append(":END:")
    lines += stamps
    if event.description and not redact:
        lines.append(event.description.rstrip())
    return "\n".join(lines)


# ---- reading


def parse_stamp(m: re.Match) -> Stamp:
    d1 = datetime.fromisoformat(m["d1"])
    if not m["t1"]:
        last = datetime.fromisoformat(m["d2"]) if m["d2"] else d1
        rep = (int(m["rn1"]), m["ru1"]) if m["rn1"] else None
        return Stamp(d1, last + timedelta(days=1), True, rep)
    start = datetime.combine(d1.date(), time.fromisoformat(_pad(m["t1"])))
    if m["e1"]:
        end = datetime.combine(d1.date(), time.fromisoformat(_pad(m["e1"])))
    elif m["d2"]:
        end = datetime.fromisoformat(m["d2"])
        if m["t2"]:
            end = datetime.combine(end.date(), time.fromisoformat(_pad(m["t2"])))
    else:
        end = start + timedelta(hours=1)
    if end <= start:
        end = start + timedelta(hours=1)
    rep = (int(m["rn1"]), m["ru1"]) if m["rn1"] else None
    return Stamp(start, end, False, rep)


def _pad(t: str) -> str:
    return t if len(t) == 5 else "0" + t


def clean_title(text: str) -> str:
    text = STAMP_RE.sub("", text)
    text = re.sub(r"\s+:[\w@#%:]+:\s*$", "", text)
    words = text.split()
    if words and words[0] in TODO_WORDS:
        words = words[1:]
    if words and re.match(r"^\[#\w\]$", words[0]):
        words = words[1:]
    return " ".join(words)


def parse_org(text: str) -> list[OrgEntry]:
    """Every heading of an org document as an OrgEntry."""
    entries: list[OrgEntry] = []
    chunks: list[list[str]] = []
    for line in text.splitlines():
        if HEADING_RE.match(line):
            chunks.append([line])
        elif chunks:
            chunks[-1].append(line)
    for chunk in chunks:
        entry = OrgEntry(title=clean_title(HEADING_RE.match(chunk[0])[2]),
                         raw="\n".join(chunk))
        entry.stamps += [parse_stamp(m) for m in STAMP_RE.finditer(chunk[0])]
        body, drawer = [], None
        for line in chunk[1:]:
            stripped = line.strip()
            if drawer:
                if stripped.upper() == ":END:":
                    drawer = None
                elif drawer == "PROPERTIES":
                    pm = PROP_RE.match(line)
                    if pm:
                        entry.props[pm[1]] = pm[2]
                continue
            dm = re.match(r"^:([\w-]+):$", stripped)
            if dm:
                drawer = dm[1].upper()
                continue
            if re.match(r"^(DEADLINE|CLOSED):", stripped):
                continue
            entry.stamps += [parse_stamp(m) for m in STAMP_RE.finditer(line)]
            rest = re.sub(r"\b(SCHEDULED|DEADLINE|CLOSED):", "", STAMP_RE.sub("", line))
            if rest.strip() or body:
                body.append(line if rest.strip() else "")
        entry.body = "\n".join(body).strip()
        entries.append(entry)
    return entries


# ---- the endpoint


class OrgEndpoint(Endpoint):
    type_name = "org"
    description = "org-mode agenda file"

    def __init__(self, name, config, settings):
        super().__init__(name, config, settings)
        if "path" not in config:
            raise EndpointError(f"org endpoint {name!r} needs a path")
        self.path = Path(config["path"]).expanduser()
        self.tz = config.get("timezone", settings.timezone)
        self.horizon = timedelta(days=int(config.get("horizon", 90)))
        self.past = timedelta(days=int(config.get("past", 7)))

    def remote_id(self, entry: OrgEntry) -> str:
        if "TIMELESS_UID" in entry.props:
            return entry.props["TIMELESS_UID"]
        if "ID" in entry.props:
            return "id:" + entry.props["ID"]
        first = entry.stamps[0].start.isoformat() if entry.stamps else ""
        return "h:" + hashlib.sha1(f"{entry.title}\n{first}".encode()).hexdigest()[:16]

    def push(self, store: Store, now: datetime, dry_run: bool = False) -> SyncReport:
        report = SyncReport(self.name, "push")
        old = {ln.uid: ln for ln in store.links(self.name)}
        start, end = now - self.past, now + self.horizon
        blocks, written, modes = [], {}, {}
        for event, redacted in self.outgoing(store):
            block = render_entry(event, self.tz, start, end,
                                 self.redact_title if redacted else None)
            blocks.append(block)
            written[event.uid] = etag(block)
            modes[event.uid] = "redacted" if redacted else ""
            link = old.get(event.uid)
            if link is None:
                report.created.append(event.uid)
            elif link.etag != written[event.uid]:
                report.updated.append(event.uid)
            else:
                report.unchanged += 1
        report.deleted = [uid for uid in old if uid not in written]
        if dry_run:
            return report
        header = (f"# Written by timeless endpoint {self.name!r}.  Edit entries and "
                  "pull; text outside entries is not kept.\n\n")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(header + "\n\n".join(blocks) + "\n")
        for uid, tag in written.items():
            store.set_link(self.name, uid, uid, tag, mode=modes[uid])
        for uid in report.deleted:
            store.drop_link(self.name, uid)
        return report

    def pull(self, store: Store, now: datetime, dry_run: bool = False) -> SyncReport:
        report = SyncReport(self.name, "pull")
        if not self.path.exists():
            report.notes.append(f"{self.path} does not exist")
            return report
        links = {ln.remote_id: ln for ln in store.links(self.name)}
        seen = set()
        for entry in parse_org(self.path.read_text()):
            expanded = entry.props.get("TIMELESS_EXPANDED") == "t"
            if not entry.stamps and not expanded:
                continue
            rid = self.remote_id(entry)
            seen.add(rid)
            link = links.get(rid)
            if link and link.etag == entry.etag:
                report.unchanged += 1
                continue
            if link and link.mode == "redacted":
                report.notes.append(f"ignoring changes to redacted copy {entry.title!r}")
                continue
            uid = link.uid if link else entry.props.get("TIMELESS_UID")
            event = store.get(uid) if uid else None
            if event and event.deleted:
                report.notes.append(f"skipping {entry.title!r}: deleted in store")
                continue
            if event is None and expanded:
                report.notes.append(f"skipping {entry.title!r}: expanded entry of unknown event")
                continue
            is_new = event is None
            event = self._merge(entry, event, uid)
            (report.created if is_new else report.updated).append(event.uid)
            if not dry_run:
                store.save(event)
                store.set_link(self.name, event.uid, rid, entry.etag)
        for rid, link in links.items():
            if rid in seen or link.mode == "redacted":
                continue
            event = store.get(link.uid)
            if event and not event.deleted:
                report.deleted.append(link.uid)
            if not dry_run:
                if event and not event.deleted:
                    store.delete(link.uid)
                store.drop_link(self.name, link.uid)
        return report

    def _merge(self, entry: OrgEntry, event: Event | None, uid: str | None) -> Event:
        """Fold an org entry into an existing event or make a new one."""
        is_new = event is None
        if is_new:
            event = self.adopt(Event(title=entry.title, start=datetime.min, tz=self.tz))
            if uid:
                event.uid = uid
        if "TIMELESS_TAGS" in entry.props:
            event.tags = set(entry.props["TIMELESS_TAGS"].split()) | (
                self.tags if event.origin == self.name else set())
        event.title = entry.title
        event.location = entry.props.get("LOCATION", "")
        event.description = entry.body
        meta = {k: v for k, v in entry.props.items() if k.upper() not in RESERVED}
        # attendance is kept in the store unless the entry gives its own
        keep = event.meta if is_new else {} if attend.markers(meta) else attend.markers(event.meta)
        event.meta = keep | meta
        if entry.props.get("TIMELESS_EXPANDED") == "t":
            return event
        stamp = entry.stamps[0]
        org_zone, ev_zone = ZoneInfo(self.tz), event.zone
        event.all_day = stamp.all_day
        if stamp.all_day:
            event.start, event.duration = stamp.start, stamp.end - stamp.start
        else:
            start = stamp.start.replace(tzinfo=org_zone).astimezone(ev_zone)
            event.start = start.replace(tzinfo=None)
            event.duration = stamp.end - stamp.start
        rule = stamp.rrule()
        if rule and event.rrule and org_repeater(event, self.tz) == _repeat_text(stamp):
            rule = event.rrule  # unchanged repeater: keep the richer stored rule
        if rule != event.rrule:
            event.exdates = set()
        event.rrule = rule
        return event


def _repeat_text(stamp: Stamp) -> str | None:
    return f"+{stamp.repeat[0]}{stamp.repeat[1]}" if stamp.repeat else None
