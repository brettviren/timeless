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


ME = {"email": "me@example.org", "self": True, "responseStatus": "needsAction"}
BOSS = {"email": "boss@example.org", "organizer": True, "responseStatus": "accepted"}


def invite(remote, summary, start, end, response="needsAction", **more):
    return remote.remote_add(summary=summary, attendees=[BOSS, dict(ME, responseStatus=response)],
                             start={"dateTime": f"2026-12-22T{start}:00-05:00", "timeZone": TZ},
                             end={"dateTime": f"2026-12-22T{end}:00-05:00", "timeZone": TZ},
                             **more)


def my_response(item):
    return next(a["responseStatus"] for a in item["attendees"] if a.get("self"))


@pytest.fixture
def one(tmp_path, remotes, monkeypatch):
    monkeypatch.setattr(g.GoogleEndpoint, "api", property(lambda self: remotes[self.name]))
    return Settings(database=tmp_path / "t.db", timezone=TZ,
                    endpoints={"gwork": {"type": "google"}})


def test_pull_attendance(store, now, one, remotes):
    work = remotes["gwork"]
    invite(work, "Declined", "10:00", "11:00", "declined")
    invite(work, "Accepted", "12:00", "13:00", "accepted")
    invite(work, "Unanswered", "14:00", "15:00")
    work.remote_add(summary="Free time", transparency="transparent",
                    start={"dateTime": "2026-12-22T16:00:00-05:00"},
                    end={"dateTime": "2026-12-22T17:00:00-05:00"})
    run(store, one, now, push=False)
    meta = {e.title: e.meta.get("attend") for e in store.events()}
    assert meta == {"Declined": "no", "Accepted": "yes", "Unanswered": None,
                    "Free time": "no"}


def test_pull_only_ignores_attendance(store, now, one, remotes):
    one.endpoints["gwork"]["direction"] = "pull"
    invite(remotes["gwork"], "Declined", "10:00", "11:00", "declined")
    run(store, one, now)
    assert "attend" not in store.resolve("declined").meta


def test_push_resolves_conflicts(store, now, one, remotes):
    work = remotes["gwork"]
    low = invite(work, "Low", "10:00", "11:00", conferenceData={"entryPoints": []})
    high = invite(work, "High", "10:30", "11:30", "accepted")
    alone = invite(work, "Alone", "14:00", "15:00")
    own = work.remote_add(summary="Own", start={"dateTime": "2026-12-22T10:00:00-05:00"},
                          end={"dateTime": "2026-12-22T10:15:00-05:00"})
    run(store, one, now, push=False)
    for title, marker in (("low", "3"), ("high", "8"), ("own", "2")):
        ev = store.resolve(title)
        ev.meta["attend"] = marker
        store.save(ev)
    run(store, one, now)
    low_item, high_item = work.items[low["id"]], work.items[high["id"]]
    assert my_response(low_item) == "declined"
    assert low_item["extendedProperties"]["private"]["timeless_skip"] == "needsAction"
    assert low_item["attendees"][0] == BOSS and "conferenceData" in low_item
    assert my_response(high_item) == "accepted"
    assert my_response(work.items[alone["id"]]) == "needsAction"  # no conflict: left alone
    own_item = work.items[own["id"]]
    assert own_item["transparency"] == "transparent"
    assert own_item["extendedProperties"]["private"]["timeless_skip"] == "opaque"

    # pulling timeless's own decline back changes nothing; a second sync is quiet
    reports = run(store, one, now)
    assert store.resolve("low").meta["attend"] == "3"
    assert not any(r.created or r.updated or r.notes for r in reports)

    # a tie: both shown as attending, the conflict is yours
    ev = store.resolve("low")
    ev.meta["attend"] = "8"
    store.save(ev)
    run(store, one, now)
    assert my_response(work.items[low["id"]]) == "accepted"
    assert "timeless_skip" not in work.items[low["id"]]["extendedProperties"]["private"]
    assert work.items[own["id"]]["transparency"] == "transparent"  # still loses at 2

    # declined in Google: information only
    work.remote_edit(high["id"], attendees=[BOSS, dict(ME, responseStatus="declined")])
    run(store, one, now)
    assert store.resolve("high").meta["attend"] == "no 8"


def test_series_occurrence_attendance(store, now, one, remotes):
    work = remotes["gwork"]
    master = work.remote_add(summary="Weekly", recurrence=["RRULE:FREQ=WEEKLY"],
                             attendees=[BOSS, dict(ME, responseStatus="accepted")],
                             start={"dateTime": "2026-12-22T14:00:00-05:00", "timeZone": TZ},
                             end={"dateTime": "2026-12-22T15:00:00-05:00", "timeZone": TZ})
    run(store, one, now, push=False)
    ev = store.resolve("weekly")
    assert ev.meta["attend"] == "yes"
    ev.meta["attend.20261229T1400"] = "no"
    store.save(ev)
    run(store, one, now)
    inst = work.items[master["id"] + "_20261229T190000Z"]
    assert my_response(inst) == "declined"
    assert my_response(work.items[master["id"]]) == "accepted"

    # the instance comes back on pull: no split-off event
    run(store, one, now)
    assert [e.title for e in store.events()] == ["Weekly"]

    # declining one occurrence in Google overrides just that one
    item = work.instance(master["id"] + "_20270105T190000Z")
    item["attendees"] = [BOSS, dict(ME, responseStatus="declined")]
    work.remote_add(**item)
    run(store, one, now)
    ev = store.resolve("weekly")
    assert ev.meta["attend.20270105T1400"] == "no" and ev.meta["attend"] == "yes"
    assert [e.title for e in store.events()] == ["Weekly"]


def test_colors(store, now, one, remotes):
    work = remotes["gwork"]
    when = dict(start={"dateTime": "2026-12-22T10:00:00-05:00"},
                end={"dateTime": "2026-12-22T11:00:00-05:00"})
    work.remote_add(summary="Plain", **when)
    tomato = work.remote_add(summary="Tomato", colorId="11", **when)
    run(store, one, now)
    assert store.get_state("gwork", "color") == "#9fe1e7"   # the calendar's
    assert "color" not in store.resolve("plain").meta
    assert store.resolve("tomato").meta["color"] == "#d50000"

    # a color set in timeless is sent as the nearest Google color, and kept
    ev = store.resolve("plain")
    ev.meta["color"] = "#e15759"
    store.save(ev)
    run(store, one, now)
    sent = work.by_uid(ev.uid)
    assert sent["colorId"] == g.color.google_id("#e15759")
    work.remote_edit(sent["id"], location="Rm 2")   # an unrelated remote change
    run(store, one, now)
    assert store.get(ev.uid).meta["color"] == "#e15759"

    # changed and cleared in Google
    work.remote_edit(sent["id"], colorId="2")
    work.remote_edit(tomato["id"], colorId=None)
    run(store, one, now)
    assert store.get(ev.uid).meta["color"] == "#33b679"
    assert "color" not in store.resolve("tomato").meta

    # cleared in timeless: Google's is cleared too
    ev = store.get(ev.uid)
    del ev.meta["color"]
    store.save(ev)
    run(store, one, now)
    assert "colorId" not in work.by_uid(ev.uid)


def test_days_events(store, now, one, remotes):
    """Events of one or more days go both ways with their attendance."""
    work = remotes["gwork"]
    one.endpoints["gwork"]["push"] = "true"
    vacation = store.save(Event(title="Vacation", start=datetime(2026, 12, 21), tz=TZ,
                                all_day=True, duration=timedelta(days=12),
                                meta={"attend": "yes 8"}))
    holiday = store.save(Event(title="Holiday", start=datetime(2026, 12, 25), tz=TZ,
                               all_day=True, duration=timedelta(days=1),
                               meta={"attend": "no"}))
    meeting = invite(work, "Meeting", "10:00", "11:00")
    run(store, one, now)
    item = work.by_uid(vacation.uid)
    assert item["start"] == {"date": "2026-12-21"} and item["end"] == {"date": "2027-01-02"}
    assert item["extendedProperties"]["private"]["m:attend"] == "yes 8"
    assert item.get("transparency", "opaque") == "opaque"       # Google's default
    assert work.by_uid(holiday.uid)["transparency"] == "transparent"
    assert my_response(work.items[meeting["id"]]) == "declined"   # on vacation

    # a conference made in Google, shown free (not attending), comes back as days
    work.remote_add(summary="Conference", transparency="transparent",
                    start={"date": "2027-01-11"}, end={"date": "2027-01-14"})
    run(store, one, now)
    conf = store.resolve("conference")
    assert conf.all_day and conf.duration == timedelta(days=3)
    assert conf.start == datetime(2027, 1, 11) and conf.meta["attend"] == "no"
    # attending it at importance 7 is sent back
    conf.meta["attend"] = "yes 7"
    store.save(conf)
    run(store, one, now)
    item = next(i for i in work.live() if i["summary"] == "Conference")
    assert item["transparency"] == "opaque"
    assert item["extendedProperties"]["private"]["m:attend"] == "yes 7"
