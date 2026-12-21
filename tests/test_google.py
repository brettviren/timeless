from datetime import datetime, timedelta

import pytest

from fakegoogle import FakeGoogle
from timeless.config import Settings
from timeless.endpoints import google as g
from timeless.model import Event
from timeless.sync import run

TZ = "America/New_York"


@pytest.fixture
def remotes():
    return {"gwork": FakeGoogle(), "gpersonal": FakeGoogle()}


@pytest.fixture
def settings(tmp_path, remotes, monkeypatch):
    s = Settings(database=tmp_path / "t.db", timezone=TZ, endpoints={
        "gwork": {"type": "google", "tags": ["work"], "push": "work or personal",
                  "redact": "personal"},
        "gpersonal": {"type": "google", "tags": ["personal"], "push": "personal or work",
                      "redact": "work"},
    })
    # route each endpoint to its fake
    monkeypatch.setattr(g.GoogleEndpoint, "api",
                        property(lambda self: remotes[self.name]))
    return s


def test_from_google():
    item = {
        "id": "x", "summary": "Standup", "etag": "1",
        "start": {"dateTime": "2026-12-21T09:00:00-05:00", "timeZone": "Europe/Zurich"},
        "end": {"dateTime": "2026-12-21T09:15:00-05:00", "timeZone": "Europe/Zurich"},
        "recurrence": ["RRULE:FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20270301T000000Z",
                       "EXDATE;TZID=Europe/Zurich:20261223T150000,20261228T150000"],
        "description": "<p>Notes<br>more</p>\n── timeless ──\nJoin Zoom: x",
        "location": "https://cern.zoom.us/j/555?pwd=abc",
        "extendedProperties": {"private": {"timeless_tags": "a b", "m:phone": "5"}},
    }
    f = g.from_google(item, TZ)
    assert f["tz"] == "Europe/Zurich" and f["start"] == datetime(2026, 12, 21, 15)
    assert f["duration"] == timedelta(minutes=15)
    assert f["exdates"] == {datetime(2026, 12, 23, 15), datetime(2026, 12, 28, 15)}
    assert f["description"] == "Notes\nmore"
    assert f["meta"]["zoom.id"] == "555" and f["meta"]["phone"] == "5"
    assert f["tags"] == {"a", "b"}

    allday = g.from_google({"id": "y", "start": {"date": "2026-12-24"},
                            "end": {"date": "2026-12-27"}}, TZ)
    assert allday["all_day"] and allday["duration"] == timedelta(days=3)


def test_to_google_roundtrip():
    ev = Event(title="Sync", start=datetime(2026, 12, 22, 14), tz=TZ, rrule="FREQ=WEEKLY",
               exdates={datetime(2026, 12, 29, 14)}, tags={"work"},
               meta={"zoom.id": "1"}, description="hello")
    body = g.to_google(ev, extra="Join Zoom: z")
    assert body["recurrence"][1] == f"EXDATE;TZID={TZ}:20261229T140000"
    assert g.MARKER in body["description"]
    back = g.from_google(dict(body, id="i"), "UTC")
    for key in ("title", "start", "tz", "duration", "rrule", "exdates", "description"):
        assert back[key] == getattr(ev, key), key
    assert back["uid"] == ev.uid and back["tags"] == {"work"}

    busy = g.to_google(ev, redact_title="Busy")
    assert busy["summary"] == "Busy" and "description" not in busy
    assert busy["extendedProperties"]["private"] == {"timeless_uid": ev.uid}


def test_pull_google(store, now, settings, remotes):
    work = remotes["gwork"]
    master = work.remote_add(summary="Group meeting", recurrence=["RRULE:FREQ=WEEKLY"],
                             start={"dateTime": "2026-12-22T14:00:00-05:00", "timeZone": TZ},
                             end={"dateTime": "2026-12-22T15:00:00-05:00", "timeZone": TZ},
                             conferenceData={"entryPoints": [{
                                 "entryPointType": "video", "passcode": "42",
                                 "uri": "https://bnl.zoomgov.com/j/777?pwd=q"}]})
    work.remote_add(id=master["id"] + "_x", status="cancelled",
                    recurringEventId=master["id"],
                    originalStartTime={"dateTime": "2026-12-29T14:00:00-05:00"})
    work.remote_add(id=master["id"] + "_y", recurringEventId=master["id"],
                    summary="Group meeting (moved)",
                    originalStartTime={"dateTime": "2027-01-05T14:00:00-05:00"},
                    start={"dateTime": "2027-01-06T16:00:00-05:00"},
                    end={"dateTime": "2027-01-06T17:00:00-05:00"})
    run(store, settings, now, ["gwork"], push=False)
    ev = store.resolve("group meeting")
    assert ev.origin == "gwork" and ev.tags == {"work"}
    assert ev.meta["zoom.id"] == "777" and ev.meta["zoom.passcode"] == "42"
    assert ev.exdates == {datetime(2026, 12, 29, 14), datetime(2027, 1, 5, 14)}
    moved = store.resolve("moved")
    assert moved.start == datetime(2027, 1, 6, 16) and moved.meta["timeless.parent"] == ev.uid

    # nothing new: incremental pull is a no-op
    [rep] = run(store, settings, now, ["gwork"], push=False)
    assert not (rep.created or rep.updated or rep.deleted)


def test_routing(store, now, settings, remotes):
    work, personal = remotes["gwork"], remotes["gpersonal"]
    store.nest_tag("dune", "work")
    dune = store.save(Event(title="DUNE call", start=datetime(2026, 12, 22, 9), tz=TZ,
                            tags={"dune"}, meta={"zoom.id": "1"}))
    doc = store.save(Event(title="Doctor", start=datetime(2026, 12, 22, 11), tz=TZ,
                           tags={"personal"}, location="Clinic"))
    store.save(Event(title="Untagged", start=datetime(2026, 12, 22, 13), tz=TZ))
    run(store, settings, now)

    assert [i["summary"] for i in work.live()] == ["DUNE call", "Busy"]
    assert "Join Zoom: https://zoom.us/j/1" in work.by_uid(dune.uid)["description"]
    assert "location" not in work.by_uid(doc.uid)
    assert sorted(i["summary"] for i in personal.live()) == ["Busy", "Doctor"]

    # a second sync changes nothing anywhere
    calls = len(work.calls) + len(personal.calls)
    reports = run(store, settings, now)
    assert not any(r.created or r.updated or r.deleted for r in reports)
    assert len(work.calls) + len(personal.calls) == calls

    # editing the full copy in Google updates the store and the other copies
    work.remote_edit(work.by_uid(dune.uid)["id"], summary="DUNE collab call")
    run(store, settings, now)
    assert store.get(dune.uid).title == "DUNE collab call"
    assert personal.by_uid(dune.uid)["summary"] == "Busy"  # still redacted there

    # edits to redacted copies are ignored; a deleted redacted copy comes back
    busy = work.by_uid(doc.uid)
    work.remote_edit(busy["id"], summary="Hmm")
    run(store, settings, now)
    assert store.get(doc.uid).title == "Doctor"
    work.remote_delete(work.by_uid(doc.uid)["id"])
    run(store, settings, now)
    assert work.by_uid(doc.uid)["summary"] == "Busy"

    # an event that no longer matches a push rule is removed there
    ev = store.get(dune.uid)
    ev.tags = {"personal"}
    store.save(ev)
    run(store, settings, now)
    assert work.by_uid(dune.uid)["summary"] == "Busy"
    assert personal.by_uid(dune.uid)["summary"] == "DUNE collab call"


def test_remote_delete_of_origin(store, now, settings, remotes):
    work, personal = remotes["gwork"], remotes["gpersonal"]
    item = work.remote_add(summary="Review", start={"date": "2026-12-23"},
                           end={"date": "2026-12-24"})
    run(store, settings, now)
    ev = store.resolve("review")
    assert ev.origin == "gwork" and personal.by_uid(ev.uid)["summary"] == "Busy"
    work.remote_delete(item["id"])
    run(store, settings, now)
    assert store.get(ev.uid).deleted
    assert personal.by_uid(ev.uid) is None


def test_store_delete_and_local_edit(store, now, settings, remotes):
    work = remotes["gwork"]
    ev = store.save(Event(title="Talk", start=datetime(2026, 12, 22, 9), tz=TZ, tags={"work"}))
    run(store, settings, now)
    ev.title = "Talk (updated)"
    store.save(ev)
    run(store, settings, now)
    assert work.by_uid(ev.uid)["summary"] == "Talk (updated)"
    store.delete(ev.uid)
    run(store, settings, now)
    assert work.by_uid(ev.uid) is None


def test_reset_to_another_account(store, now, settings, remotes):
    old = remotes["gwork"]
    old.remote_add(summary="Old account meeting",
                   start={"dateTime": "2026-12-22T14:00:00-05:00", "timeZone": TZ},
                   end={"dateTime": "2026-12-22T15:00:00-05:00", "timeZone": TZ})
    store.save(Event(title="DUNE call", start=datetime(2026, 12, 22, 9), tz=TZ,
                     tags={"work"}))
    run(store, settings, now, ["gwork"])
    assert old.by_uid(store.resolve("dune").uid)

    # gwork now points at another account
    new = remotes["gwork"] = FakeGoogle()
    new.remote_add(summary="New account meeting",
                   start={"dateTime": "2026-12-23T10:00:00-05:00", "timeZone": TZ},
                   end={"dateTime": "2026-12-23T11:00:00-05:00", "timeZone": TZ})
    store.forget_endpoint("gwork")
    run(store, settings, now, ["gwork"])
    titles = {e.title for e in store.events()}
    assert titles == {"New account meeting", "DUNE call"}
    assert new.by_uid(store.resolve("dune").uid)
