from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from timeless import schedule
from timeless.model import Entry, Event, Scheduling, Subject
from timeless.store import Store

NY = ZoneInfo("America/New_York")


def kickoff(**kw) -> Scheduling:
    return Scheduling("Kickoff", date(2027, 1, 4), date(2027, 1, 8), "America/New_York", **kw)


def entry(subject, elements, seq, tz=""):
    return Entry(subject, elements, tz=tz, seq=seq)


def at(result, day, hhmm):
    h, m = map(int, hhmm.split(":"))
    return result.at[date(2027, 1, day), datetime(2027, 1, day, h, m).time()]


def test_bounds():
    # later bounds over earlier ones
    sched = kickoff(bounds="free weekdays 09:00-12:00\nbusy fri\nfree 2027-01-08 10:00-11:00")
    result = schedule.evaluate(sched, [], [], [])
    assert len(result.slots) == 4 * 6 + 2
    assert result.days() == [date(2027, 1, d) for d in (4, 5, 6, 7, 8)]
    assert result.times([date(2027, 1, 8)]) == [datetime(1, 1, 1, 10).time(),
                                                datetime(1, 1, 1, 10, 30).time()]
    assert result.local(0) == datetime(2027, 1, 4, 9, tzinfo=NY)


def test_evaluate():
    sched = kickoff()
    entries = [entry("Alice", "free 2027-01-08 14:00-16:00", 1),
               entry("Bob", "free all\nbusy 2027-01-08 15:00-16:00", 2),
               entry("Carol", "free 2027-01-08 09:00-17:00", 3, tz="Europe/Paris"),
               entry("Bob", "busy 2027-01-08 09:00-10:00", 4)]   # later wins
    events = [Event("standup", datetime(2027, 1, 8, 14), "America/New_York",
                    timedelta(minutes=30), meta={"attend": "3"}),
              Event("review", datetime(2027, 1, 8, 16), "America/New_York"),
              Event("info", datetime(2027, 1, 8, 12), "America/New_York", meta={"attend": "no"})]
    result = schedule.evaluate(sched, [], entries, events)
    assert result.people == ["me", "Alice", "Bob", "Carol"]
    tally = result.tally(at(result, 8, "14:00"))
    assert tally == {"free": ["Alice", "Bob"], "maybe": ["me"], "busy": [], None: ["Carol"]}
    assert result.tally(at(result, 8, "16:00"))["busy"] == ["me"]
    assert result.tally(at(result, 8, "12:00"))["free"] == ["me", "Bob"]   # info doesn't count
    assert result.tally(at(result, 8, "09:00"))["busy"] == ["Bob"]
    # Paris 09:00-17:00 is New York 03:00-11:00
    assert result.states["Carol"][at(result, 8, "10:30")] == "free"
    assert result.states["Carol"][at(result, 8, "11:00")] is None
    assert [o.event.title for o in result.overlay[at(result, 8, "14:00")]] == ["standup"]

    # a person's zone for entries without their own
    moved = schedule.evaluate(sched, [Subject("Alice", "Europe/London")], entries, events)
    assert moved.states["Alice"][at(moved, 8, "14:00")] is None
    assert moved.states["Alice"][at(moved, 8, "09:00")] == "free"

    # less important than the scheduling: maybe; at least as important: busy
    assert schedule.evaluate(kickoff(importance=3), [], [], events).states["me"][
        at(result, 8, "14:00")] == "busy"
    assert schedule.evaluate(kickoff(me=""), [], entries, events).people[0] == "Alice"


def test_options():
    sched = kickoff(bounds="free 2027-01-08 09:00-12:00")
    entries = [entry("Alice", "free all\nbusy 2027-01-08 10:00-10:30", 1),
               entry("Bob", "free 2027-01-08 09:00-11:00", 2)]
    result = schedule.evaluate(sched, [], entries, [])
    spans = [(o.start.strftime("%H:%M"), o.end.strftime("%H:%M"), o.free, o.busy, o.unknown)
             for o in schedule.options(result)]
    assert spans == [
        ("09:00", "10:00", ["me", "Alice", "Bob"], [], []),
        ("09:30", "11:00", ["me", "Bob"], ["Alice"], []),    # starting 09:30 or 10:00
        ("10:30", "12:00", ["me", "Alice"], [], ["Bob"]),
    ]
    assert schedule.best(result, 1)[0].start.strftime("%H:%M") == "09:00"
    assert schedule.label(result.tally(0)) == "3/3"
    assert schedule.grade(result.tally(at(result, 8, "10:00"))) == "busy"
    assert schedule.best_of_day(result, date(2027, 1, 8)).free == ["me", "Alice", "Bob"]


def test_read_and_revise():
    sched = kickoff()
    found, notes = schedule.read(sched, None, "Alice is free 2-4pm Friday EST. Bob: busy Monday",
                                 written=date(2027, 1, 4))
    assert [(e.subject, e.tz, e.elements) for e in found] == [
        ("Alice", "America/New_York", "free 2027-01-08 14:00-16:00"),
        ("Bob", "", "busy 2027-01-04")]
    with pytest.raises(ValueError, match="say who"):
        schedule.read(sched, None, "free Friday")
    with pytest.raises(ValueError, match="no times"):
        schedule.read(sched, "Dan", "Hello!")
    [given], _ = schedule.read(sched, "Dan", elements="FREE fri", tz="Europe/Paris")
    assert (given.elements, given.tz) == ("free fri", "Europe/Paris")

    alice = found[0]
    schedule.revise(sched, alice, tz="America/Chicago")
    assert alice.tz == "America/Chicago" and alice.elements == "free 2027-01-08 14:00-16:00"
    schedule.revise(sched, alice, tz="")
    assert alice.tz == ""
    schedule.revise(sched, alice, text="Alice is free Thursday morning", known=["Alice"])
    assert alice.elements == "free 2027-01-07 09:00-12:00"
    # read again as written a week earlier: "Thursday" is still within the scheduling
    schedule.revise(sched, alice, written=date(2026, 12, 28), reread=True, known=["Alice"])
    assert alice.elements == "free 2027-01-07 09:00-12:00"

    assert schedule.read_bounds(sched, "weekdays 9am-5pm") == "free weekdays 09:00-17:00"
    assert schedule.read_bounds(sched, "busy fri") == "busy fri"


def test_store(tmp_path):
    with Store(tmp_path / "s.db") as store:
        sched = store.save_scheduling(kickoff(bounds="free all 10:00-11:00"))
        with pytest.raises(ValueError):
            store.save_scheduling(kickoff(bounds="sometimes"))
        assert store.resolve_scheduling("kick").uid == sched.uid
        first = store.save_entry(sched.uid, Entry("Alice", "free all"))
        second = store.save_entry(sched.uid, Entry("Bob", "busy fri", "Bob: busy fri",
                                                    "Europe/Paris", date(2027, 1, 4)))
        assert (first.seq, second.seq) == (1, 2)
        assert store.entries(sched.uid)[1] == second
        assert store.resolve_entry(sched.uid, "2").uid == second.uid
        assert store.resolve_entry(sched.uid, first.uid[:6]).uid == first.uid
        store.save_subject(sched.uid, Subject("Bob", "Asia/Tokyo"))
        store.rename_subject(sched.uid, "Bob", "Robert")
        assert store.subjects(sched.uid) == [Subject("Robert", "Asia/Tokyo")]
        assert store.entries(sched.uid)[1].subject == "Robert"
        assert schedule.names(store, sched) == ["me", "Alice", "Robert"]
        store.delete_entry(first.uid)
        assert [e.subject for e in store.entries(sched.uid)] == ["Robert"]
        store.delete_scheduling(sched.uid)
        assert store.schedulings() == []
        with pytest.raises(LookupError):
            store.resolve_scheduling("kick")


def test_current_slot():
    result = schedule.evaluate(kickoff(), [], [], [])
    assert result.current(datetime(2027, 1, 5, 14, 40, tzinfo=NY)) == at(result, 5, "14:30")
    assert result.current(datetime(2027, 1, 5, 14, 30, tzinfo=NY)) == at(result, 5, "14:30")
    assert result.current(datetime(2027, 1, 5, 20, 0, tzinfo=NY)) is None   # out of bounds


def test_attribution():
    sched = kickoff(bounds="free 2027-01-08 14:00-16:00")
    entries = [entry("Alice", "free all", 1),
               entry("Bob", "free all\nbusy 2027-01-08 15:00-16:00", 2),
               entry("Bob", "maybe 2027-01-08 14:00-14:30", 3)]
    events = [Event("standup", datetime(2027, 1, 8, 14), "America/New_York",
                    timedelta(minutes=30), meta={"attend": "3"}),
              Event("review", datetime(2027, 1, 8, 15), "America/New_York", meta={"attend": "8"})]
    result = schedule.evaluate(sched, [], entries, events)
    assert result.attributed(at(result, 8, "14:00")) == [
        ("me", "maybe", "standup ③"), ("Alice", "free", "#1"), ("Bob", "maybe", "#3")]
    assert result.attributed(at(result, 8, "15:00")) == [
        ("me", "busy", "review ⑧"), ("Alice", "free", "#1"), ("Bob", "busy", "#2")]
    assert schedule.missing(result.attributed(at(result, 8, "15:00"))) == "✗me ✗Bob"
    assert schedule.missing(result.attributed(at(result, 8, "15:00")), why=True) \
        == "✗me (review ⑧) ✗Bob (#2)"
    assert schedule.grouped(result.attributed(at(result, 8, "14:00"))) == [
        ("free", ["Alice"]), ("maybe", ["me (standup ③)", "Bob (#3)"])]

    # an option names who misses it and why, over all its slots
    opts = schedule.options(result)
    assert [(o.start.strftime("%H:%M"), o.attributed()) for o in opts] == [
        ("14:00", [("me", "maybe", "standup ③"), ("Bob", "maybe", "#3")]),
        ("14:30", [("me", "busy", "review ⑧"), ("Bob", "busy", "#2")]),
    ]
    assert not schedule.unanimous(result)
    assert schedule.standing(result, opts) == {
        "me": {"free": 0, "maybe": 1, "busy": 1, None: 0},
        "Alice": {"free": 2, "maybe": 0, "busy": 0, None: 0},
        "Bob": {"free": 0, "maybe": 1, "busy": 1, None: 0}}
