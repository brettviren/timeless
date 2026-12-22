"""The sqlite3 store of events.

The store is the hub between which calendar endpoints synchronize.  It
holds the union of events from all endpoints.  Each event records its
origin ("cli" or the endpoint it was first pulled from) and carries tags
that rules use to route events to endpoints.

To prepare for synchronizing stores across accounts, events are
identified by globally unique ids, carry created/updated stamps and are
removed by marking them deleted (a tombstone) rather than by dropping
rows.
"""

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import constraint
from .model import Entry, Event, Scheduling, Subject
from .rules import check_tag, would_cycle

SCHEMA_VERSION = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS info (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS events (
    uid TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    start TEXT NOT NULL,             -- naive ISO wall-clock time in tz
    tz TEXT NOT NULL,
    duration INTEGER NOT NULL,       -- seconds
    all_day INTEGER NOT NULL DEFAULT 0,
    rrule TEXT,
    location TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    calendar TEXT NOT NULL DEFAULT 'default',   -- unused since schema 2
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0,
    origin TEXT NOT NULL DEFAULT 'cli'
);
CREATE TABLE IF NOT EXISTS exdates (
    uid TEXT NOT NULL REFERENCES events(uid) ON DELETE CASCADE,
    start TEXT NOT NULL,             -- naive ISO start of cancelled occurrence
    PRIMARY KEY (uid, start)
);
CREATE TABLE IF NOT EXISTS meta (
    uid TEXT NOT NULL REFERENCES events(uid) ON DELETE CASCADE,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (uid, key)
);
CREATE TABLE IF NOT EXISTS event_tags (
    uid TEXT NOT NULL REFERENCES events(uid) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    PRIMARY KEY (uid, tag)
);
CREATE TABLE IF NOT EXISTS tag_parents (
    tag TEXT NOT NULL,               -- tag "tag" is itself tagged "parent"
    parent TEXT NOT NULL,
    PRIMARY KEY (tag, parent)
);
CREATE TABLE IF NOT EXISTS links (
    endpoint TEXT NOT NULL,          -- configured endpoint name
    uid TEXT NOT NULL,
    remote_id TEXT NOT NULL,         -- the endpoint's id for the entry
    etag TEXT NOT NULL DEFAULT '',   -- remote change detector
    synced TEXT NOT NULL,
    hash TEXT NOT NULL DEFAULT '',   -- Event.content_hash() when last synced
    mode TEXT NOT NULL DEFAULT '',   -- how it was sent, e.g. "redacted"
    PRIMARY KEY (endpoint, uid),
    UNIQUE (endpoint, remote_id)
);
CREATE TABLE IF NOT EXISTS endpoint_state (
    endpoint TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (endpoint, key)
);
CREATE TABLE IF NOT EXISTS schedulings (
    uid TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    first TEXT NOT NULL,             -- ISO dates, inclusive
    last TEXT NOT NULL,
    tz TEXT NOT NULL,
    length INTEGER NOT NULL,         -- seconds
    slot INTEGER NOT NULL,           -- seconds
    importance INTEGER NOT NULL,
    bounds TEXT NOT NULL,            -- constraint elements
    me TEXT NOT NULL,                -- your name as a subject, '' for none
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sched_subjects (
    sched TEXT NOT NULL REFERENCES schedulings(uid) ON DELETE CASCADE,
    name TEXT NOT NULL,
    tz TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (sched, name)
);
CREATE TABLE IF NOT EXISTS sched_entries (
    uid TEXT PRIMARY KEY,
    sched TEXT NOT NULL REFERENCES schedulings(uid) ON DELETE CASCADE,
    subject TEXT NOT NULL,
    seq INTEGER NOT NULL,            -- order of application
    elements TEXT NOT NULL,          -- constraint elements
    source TEXT NOT NULL DEFAULT '', -- the text they were read from
    tz TEXT NOT NULL DEFAULT '',
    written TEXT,                    -- ISO date
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Link:
    endpoint: str
    uid: str
    remote_id: str
    etag: str
    synced: str
    hash: str = ""
    mode: str = ""


class Store:
    """Access to one sqlite3 timeless database."""

    def __init__(self, path: Path | str):
        self.path = Path(path) if str(path) != ":memory:" else path
        if isinstance(self.path, Path):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self._migrate()
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO info VALUES ('store_id', ?)",
                            (uuid.uuid4().hex,))

    def _migrate(self):
        row = self.db.execute("SELECT value FROM info WHERE key='schema'").fetchone()
        version = int(row[0]) if row else SCHEMA_VERSION
        with self.db:
            if version < 2:
                cols = {r[1] for r in self.db.execute("PRAGMA table_info(links)")}
                for col in ("hash", "mode"):
                    if col not in cols:
                        self.db.execute(f"ALTER TABLE links ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
                self.db.execute("INSERT OR IGNORE INTO event_tags SELECT uid, calendar "
                                "FROM events WHERE calendar != 'default'")
                self.db.execute("UPDATE events SET origin='cli' WHERE origin=''")
            self.db.execute("INSERT OR REPLACE INTO info VALUES ('schema', ?)",
                            (str(SCHEMA_VERSION),))

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def info(self) -> dict[str, str]:
        return {r["key"]: r["value"] for r in self.db.execute("SELECT * FROM info")}

    # events

    def save(self, event: Event) -> Event:
        """Insert or replace an event with its meta, tags and exdates."""
        for tag in event.tags:
            check_tag(tag)
        now = utcnow()
        event.created = event.created or now
        event.updated = now
        uid = event.uid
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO events VALUES "
                "(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (uid, event.title, event.start.isoformat(), event.tz,
                 int(event.duration.total_seconds()), int(event.all_day),
                 event.rrule, event.location, event.description, "default",
                 event.created, event.updated, int(event.deleted), event.origin or "cli"))
            for table, rows in (
                ("meta", [(uid, k, v) for k, v in event.meta.items()]),
                ("exdates", [(uid, d.isoformat()) for d in event.exdates]),
                ("event_tags", [(uid, t) for t in event.tags]),
            ):
                self.db.execute(f"DELETE FROM {table} WHERE uid=?", (uid,))
                if rows:
                    marks = ",".join("?" * len(rows[0]))
                    self.db.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
        return event

    def get(self, uid: str) -> Event | None:
        found = self._load("WHERE uid=?", (uid,))
        return found[0] if found else None

    def events(self, deleted: bool = False) -> list[Event]:
        """All events, excluding (or only) tombstones."""
        return self._load("WHERE deleted=?", (int(deleted),))

    def _load(self, where: str, args: tuple) -> list[Event]:
        rows = self.db.execute(f"SELECT * FROM events {where} ORDER BY start", args).fetchall()
        if not rows:
            return []
        uids = [r["uid"] for r in rows]
        marks = ",".join("?" * len(uids))
        meta: dict[str, dict] = {u: {} for u in uids}
        for r in self.db.execute(f"SELECT * FROM meta WHERE uid IN ({marks}) ORDER BY key", uids):
            meta[r["uid"]][r["key"]] = r["value"]
        exdates: dict[str, set] = {u: set() for u in uids}
        for r in self.db.execute(f"SELECT * FROM exdates WHERE uid IN ({marks})", uids):
            exdates[r["uid"]].add(datetime.fromisoformat(r["start"]))
        tags: dict[str, set] = {u: set() for u in uids}
        for r in self.db.execute(f"SELECT * FROM event_tags WHERE uid IN ({marks})", uids):
            tags[r["uid"]].add(r["tag"])
        return [
            Event(uid=r["uid"], title=r["title"], start=datetime.fromisoformat(r["start"]),
                  tz=r["tz"], duration=timedelta(seconds=r["duration"]),
                  all_day=bool(r["all_day"]), rrule=r["rrule"], location=r["location"],
                  description=r["description"], tags=tags[r["uid"]],
                  meta=meta[r["uid"]], exdates=exdates[r["uid"]], created=r["created"],
                  updated=r["updated"], deleted=bool(r["deleted"]), origin=r["origin"])
            for r in rows
        ]

    def resolve(self, ref: str, deleted: bool = False) -> Event:
        """Find one event by uid, uid prefix or title.

        Title matching is case-insensitive, exact first then substring.
        Raise LookupError if nothing or more than one event matches.
        """
        events = self.events(deleted=deleted)
        ref_l = ref.lower()
        for test in (
            lambda e: e.uid == ref_l,
            lambda e: len(ref_l) >= 4 and e.uid.startswith(ref_l),
            lambda e: e.title.lower() == ref_l,
            lambda e: ref_l in e.title.lower(),
        ):
            found = [e for e in events if test(e)]
            if len(found) > 1:  # prefer a series over occurrences split from it
                uids = {e.uid for e in found}
                found = [e for e in found if e.meta.get("timeless.parent") not in uids]
            if len(found) == 1:
                return found[0]
            if len(found) > 1:
                names = ", ".join(f"{e.short} {e.title!r}" for e in found[:5])
                raise LookupError(f"{ref!r} is ambiguous: {names}")
        raise LookupError(f"no event matches {ref!r}")

    def delete(self, uid: str):
        """Mark an event deleted (keeps a tombstone for synchronization)."""
        with self.db:
            self.db.execute("UPDATE events SET deleted=1, updated=? WHERE uid=?",
                            (utcnow(), uid))

    def undelete(self, uid: str):
        with self.db:
            self.db.execute("UPDATE events SET deleted=0, updated=? WHERE uid=?",
                            (utcnow(), uid))

    def purge(self) -> int:
        """Drop tombstones for good.  Return how many."""
        with self.db:
            cur = self.db.execute("DELETE FROM events WHERE deleted=1")
            self.db.execute("DELETE FROM links WHERE uid NOT IN (SELECT uid FROM events)")
        return cur.rowcount

    # tags

    def tag_parents(self) -> dict[str, set[str]]:
        """The tag hierarchy: tag -> the tags it is tagged with."""
        out: dict[str, set[str]] = {}
        for r in self.db.execute("SELECT * FROM tag_parents"):
            out.setdefault(r["tag"], set()).add(r["parent"])
        return out

    def nest_tag(self, tag: str, parent: str):
        """Tag the tag "tag" with "parent"."""
        check_tag(tag), check_tag(parent)
        if would_cycle(tag, parent, self.tag_parents()):
            raise ValueError(f"tagging {tag!r} with {parent!r} would make a cycle")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO tag_parents VALUES (?,?)", (tag, parent))

    def unnest_tag(self, tag: str, parent: str):
        with self.db:
            cur = self.db.execute("DELETE FROM tag_parents WHERE tag=? AND parent=?",
                                  (tag, parent))
        if not cur.rowcount:
            raise LookupError(f"{tag!r} is not tagged {parent!r}")

    def tag_counts(self) -> dict[str, int]:
        """Every known tag (on events or in the hierarchy) with its event count."""
        counts = {r[0]: r[1] for r in self.db.execute(
            "SELECT tag, count(*) FROM event_tags JOIN events USING (uid) "
            "WHERE deleted=0 GROUP BY tag")}
        for r in self.db.execute("SELECT tag, parent FROM tag_parents"):
            counts.setdefault(r[0], 0)
            counts.setdefault(r[1], 0)
        return counts

    # endpoint links and state

    def links(self, endpoint: str) -> list[Link]:
        rows = self.db.execute("SELECT * FROM links WHERE endpoint=?", (endpoint,))
        return [Link(**dict(r)) for r in rows]

    def link_by_remote(self, endpoint: str, remote_id: str) -> Link | None:
        row = self.db.execute("SELECT * FROM links WHERE endpoint=? AND remote_id=?",
                              (endpoint, remote_id)).fetchone()
        return Link(**dict(row)) if row else None

    def set_link(self, endpoint: str, uid: str, remote_id: str, etag: str = "",
                 hash: str = "", mode: str = ""):
        with self.db:
            self.db.execute("DELETE FROM links WHERE endpoint=? AND (uid=? OR remote_id=?)",
                            (endpoint, uid, remote_id))
            self.db.execute("INSERT INTO links VALUES (?,?,?,?,?,?,?)",
                            (endpoint, uid, remote_id, etag, utcnow(), hash, mode))

    def drop_link(self, endpoint: str, uid: str):
        with self.db:
            self.db.execute("DELETE FROM links WHERE endpoint=? AND uid=?", (endpoint, uid))

    def origins(self) -> list[str]:
        """The sources of the events held, sorted."""
        return [r[0] for r in self.db.execute(
            "SELECT DISTINCT origin FROM events WHERE deleted=0 ORDER BY origin")]

    def endpoint_usage(self, endpoint: str) -> dict[str, int]:
        """How much the store holds for an endpoint: links, events from it, state."""
        one = lambda sql: self.db.execute(sql, (endpoint,)).fetchone()[0]
        return {"links": one("SELECT count(*) FROM links WHERE endpoint=?"),
                "events": one("SELECT count(*) FROM events WHERE origin=?"),
                "state": one("SELECT count(*) FROM endpoint_state WHERE endpoint=?")}

    def forget_endpoint(self, endpoint: str) -> dict[str, int]:
        """Forget everything about an endpoint, as if it was never synced.

        Drops its links and sync state and permanently deletes the events
        that came from it (including removed ones).  Other endpoints' links
        to those events are kept, so their copies are updated if the events
        come back with the same uid, or removed by the next push if not.
        Return what was dropped, as endpoint_usage() counts it.
        """
        usage = self.endpoint_usage(endpoint)
        with self.db:
            self.db.execute("DELETE FROM links WHERE endpoint=?", (endpoint,))
            self.db.execute("DELETE FROM endpoint_state WHERE endpoint=?", (endpoint,))
            self.db.execute("DELETE FROM events WHERE origin=?", (endpoint,))
        return usage

    def get_state(self, endpoint: str, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM endpoint_state WHERE endpoint=? AND key=?",
                              (endpoint, key)).fetchone()
        return row[0] if row else None

    def set_state(self, endpoint: str, key: str, value: str | None):
        with self.db:
            if value is None:
                self.db.execute("DELETE FROM endpoint_state WHERE endpoint=? AND key=?",
                                (endpoint, key))
            else:
                self.db.execute("INSERT OR REPLACE INTO endpoint_state VALUES (?,?,?)",
                                (endpoint, key, value))

    # schedulings

    def save_scheduling(self, sched: Scheduling) -> Scheduling:
        sched.check()
        constraint.parse_all(sched.bounds)
        now = utcnow()
        sched.created = sched.created or now
        sched.updated = now
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO schedulings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (sched.uid, sched.title, sched.first.isoformat(), sched.last.isoformat(),
                 sched.tz, int(sched.length.total_seconds()), int(sched.slot.total_seconds()),
                 sched.importance, sched.bounds, sched.me, sched.created, sched.updated,
                 int(sched.deleted)))
        return sched

    def schedulings(self, deleted: bool = False) -> list[Scheduling]:
        rows = self.db.execute("SELECT * FROM schedulings WHERE deleted=? ORDER BY first, title",
                               (int(deleted),))
        return [Scheduling(
            title=r["title"], first=date.fromisoformat(r["first"]),
            last=date.fromisoformat(r["last"]), tz=r["tz"],
            length=timedelta(seconds=r["length"]), slot=timedelta(seconds=r["slot"]),
            importance=r["importance"], bounds=r["bounds"], me=r["me"], uid=r["uid"],
            created=r["created"], updated=r["updated"], deleted=bool(r["deleted"]))
            for r in rows]

    def resolve_scheduling(self, ref: str) -> Scheduling:
        """Find one scheduling by uid prefix or (part of) its title."""
        return _resolve(self.schedulings(), ref, "scheduling")

    def delete_scheduling(self, uid: str):
        with self.db:
            self.db.execute("UPDATE schedulings SET deleted=1, updated=? WHERE uid=?",
                            (utcnow(), uid))

    def subjects(self, sched: str) -> list[Subject]:
        rows = self.db.execute("SELECT * FROM sched_subjects WHERE sched=? ORDER BY name",
                               (sched,))
        return [Subject(r["name"], r["tz"]) for r in rows]

    def save_subject(self, sched: str, subject: Subject):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO sched_subjects VALUES (?,?,?)",
                            (sched, subject.name, subject.tz))

    def rename_subject(self, sched: str, old: str, new: str):
        """Call a subject by another name, in its entries too."""
        with self.db:
            self.db.execute("UPDATE sched_subjects SET name=? WHERE sched=? AND name=?",
                            (new, sched, old))
            self.db.execute("UPDATE sched_entries SET subject=?, updated=? "
                            "WHERE sched=? AND subject=?", (new, utcnow(), sched, old))

    def entries(self, sched: str) -> list[Entry]:
        rows = self.db.execute("SELECT * FROM sched_entries WHERE sched=? ORDER BY seq", (sched,))
        return [Entry(subject=r["subject"], elements=r["elements"], source=r["source"],
                      tz=r["tz"], written=date.fromisoformat(r["written"]) if r["written"]
                      else None, seq=r["seq"], uid=r["uid"], created=r["created"],
                      updated=r["updated"])
                for r in rows]

    def save_entry(self, sched: str, entry: Entry) -> Entry:
        """Insert or replace an entry; a new one (seq 0) goes last."""
        now = utcnow()
        entry.created = entry.created or now
        entry.updated = now
        with self.db:
            if not entry.seq:
                entry.seq = self.db.execute("SELECT coalesce(max(seq), 0) + 1 FROM "
                                            "sched_entries WHERE sched=?", (sched,)).fetchone()[0]
            self.db.execute(
                "INSERT OR REPLACE INTO sched_entries VALUES (?,?,?,?,?,?,?,?,?,?)",
                (entry.uid, sched, entry.subject, entry.seq, entry.elements, entry.source,
                 entry.tz, entry.written.isoformat() if entry.written else None,
                 entry.created, entry.updated))
        return entry

    def resolve_entry(self, sched: str, ref: str) -> Entry:
        """Find one entry of a scheduling by uid prefix or its number (seq)."""
        found = self.entries(sched)
        if ref.isdigit():
            for entry in found:
                if entry.seq == int(ref):
                    return entry
        hits = [e for e in found if len(ref) >= 4 and e.uid.startswith(ref.lower())]
        if len(hits) == 1:
            return hits[0]
        raise LookupError(f"no entry {ref!r}" if not hits else f"entry {ref!r} is ambiguous")

    def delete_entry(self, uid: str):
        with self.db:
            self.db.execute("DELETE FROM sched_entries WHERE uid=?", (uid,))


def _resolve(items: list, ref: str, what: str):
    """One of items (with uid and title) by uid, uid prefix or title."""
    ref_l = ref.lower()
    for test in (lambda i: i.uid == ref_l,
                 lambda i: len(ref_l) >= 4 and i.uid.startswith(ref_l),
                 lambda i: i.title.lower() == ref_l,
                 lambda i: ref_l in i.title.lower()):
        found = [i for i in items if test(i)]
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            names = ", ".join(f"{i.short} {i.title!r}" for i in found[:5])
            raise LookupError(f"{ref!r} is ambiguous: {names}")
    raise LookupError(f"no {what} matches {ref!r}")
