from datetime import datetime, timedelta

import pytest

from timeless.model import Event


def make(store, title, **kw):
    return store.save(Event(title=title, start=datetime(2027, 1, 1, 9), tz="UTC", **kw))


def test_roundtrip(store):
    ev = make(store, "Meeting", meta={"zoom.id": "123"}, rrule="FREQ=DAILY",
              exdates={datetime(2027, 1, 2, 9)}, duration=timedelta(minutes=30))
    got = store.get(ev.uid)
    assert got == ev
    assert got.created and got.updated


def test_resolve(store):
    a = make(store, "Group meeting")
    make(store, "Dentist")
    assert store.resolve(a.uid[:6]).uid == a.uid
    assert store.resolve("group").uid == a.uid
    assert store.resolve("DENTIST").title == "Dentist"
    make(store, "Group lunch")
    with pytest.raises(LookupError, match="ambiguous"):
        store.resolve("group")
    assert store.resolve("group meeting").uid == a.uid
    with pytest.raises(LookupError):
        store.resolve("nothing")


def test_resolve_prefers_series(store):
    series = make(store, "Standup", rrule="FREQ=DAILY")
    make(store, "Standup", meta={"timeless.parent": series.uid})
    assert store.resolve("standup").uid == series.uid


def test_delete_restore_purge(store):
    ev = make(store, "Gone")
    store.delete(ev.uid)
    assert store.events() == []
    assert store.resolve("gone", deleted=True).uid == ev.uid
    store.undelete(ev.uid)
    assert len(store.events()) == 1
    store.delete(ev.uid)
    assert store.purge() == 1
    assert store.get(ev.uid) is None


def test_links(store):
    ev = make(store, "Linked")
    store.set_link("org", ev.uid, "r1", "e1")
    store.set_link("org", ev.uid, "r2", "e2")
    [link] = store.links("org")
    assert (link.remote_id, link.etag) == ("r2", "e2")
    store.drop_link("org", ev.uid)
    assert store.links("org") == []


def test_forget_endpoint(store):
    mine = make(store, "From gcal", origin="gcal")
    other = make(store, "From cli")
    gone = make(store, "Removed from gcal", origin="gcal")
    store.delete(gone.uid)
    store.set_link("gcal", mine.uid, "r1")
    store.set_link("gcal", other.uid, "r2")
    store.set_link("org", mine.uid, "o1")
    store.set_state("gcal", "sync_token", "t")
    assert store.endpoint_usage("gcal") == {"links": 2, "events": 2, "state": 1}
    assert store.forget_endpoint("gcal") == {"links": 2, "events": 2, "state": 1}
    assert store.endpoint_usage("gcal") == {"links": 0, "events": 0, "state": 0}
    assert store.get(mine.uid) is None and store.get(gone.uid) is None
    assert store.get(other.uid) is not None
    assert [ln.remote_id for ln in store.links("org")] == ["o1"]
