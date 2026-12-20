"""The sqlite3 store of events.

The store is the hub between which calendar endpoints synchronize.  To
prepare for synchronizing stores across accounts, events are identified by
globally unique ids, carry created/updated stamps and are removed by
marking them deleted (a tombstone) rather than by dropping rows.
"""

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .model import Event

SCHEMA_VERSION = 1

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
    calendar TEXT NOT NULL DEFAULT 'default',
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0,
    origin TEXT NOT NULL DEFAULT ''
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
CREATE TABLE IF NOT EXISTS links (
    endpoint TEXT NOT NULL,          -- configured endpoint name
    uid TEXT NOT NULL,
    remote_id TEXT NOT NULL,         -- the endpoint's id for the entry
    etag TEXT NOT NULL DEFAULT '',   -- endpoint-defined change detector
    synced TEXT NOT NULL,
    PRIMARY KEY (endpoint, uid),
    UNIQUE (endpoint, remote_id)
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
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO info VALUES ('schema', ?)",
                            (str(SCHEMA_VERSION),))
            self.db.execute("INSERT OR IGNORE INTO info VALUES ('store_id', ?)",
                            (uuid.uuid4().hex,))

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
        """Insert or replace an event with its meta and exdates."""
        now = utcnow()
        event.created = event.created or now
        event.updated = now
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO events VALUES "
                "(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (event.uid, event.title, event.start.isoformat(), event.tz,
                 int(event.duration.total_seconds()), int(event.all_day),
                 event.rrule, event.location, event.description, event.calendar,
                 event.created, event.updated, int(event.deleted), event.origin))
            self.db.execute("DELETE FROM meta WHERE uid=?", (event.uid,))
            self.db.executemany("INSERT INTO meta VALUES (?,?,?)",
                                [(event.uid, k, v) for k, v in event.meta.items()])
            self.db.execute("DELETE FROM exdates WHERE uid=?", (event.uid,))
            self.db.executemany("INSERT INTO exdates VALUES (?,?)",
                                [(event.uid, d.isoformat()) for d in event.exdates])
        return event

    def get(self, uid: str) -> Event | None:
        found = self._load("WHERE uid=?", (uid,))
        return found[0] if found else None

    def events(self, calendar: str | None = None, deleted: bool = False) -> list[Event]:
        """All events, optionally of one calendar, excluding tombstones."""
        where, args = ["deleted=?"], [int(deleted)]
        if calendar:
            where.append("calendar=?")
            args.append(calendar)
        return self._load("WHERE " + " AND ".join(where), tuple(args))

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
        return [
            Event(uid=r["uid"], title=r["title"], start=datetime.fromisoformat(r["start"]),
                  tz=r["tz"], duration=timedelta(seconds=r["duration"]),
                  all_day=bool(r["all_day"]), rrule=r["rrule"], location=r["location"],
                  description=r["description"], calendar=r["calendar"],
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

    # endpoint links

    def links(self, endpoint: str) -> list[Link]:
        rows = self.db.execute("SELECT * FROM links WHERE endpoint=?", (endpoint,))
        return [Link(**dict(r)) for r in rows]

    def set_link(self, endpoint: str, uid: str, remote_id: str, etag: str = ""):
        with self.db:
            self.db.execute("DELETE FROM links WHERE endpoint=? AND (uid=? OR remote_id=?)",
                            (endpoint, uid, remote_id))
            self.db.execute("INSERT INTO links VALUES (?,?,?,?,?)",
                            (endpoint, uid, remote_id, etag, utcnow()))

    def drop_link(self, endpoint: str, uid: str):
        with self.db:
            self.db.execute("DELETE FROM links WHERE endpoint=? AND uid=?", (endpoint, uid))
