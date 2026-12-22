from datetime import date, datetime, timedelta

import pytest

from timeless import form, query
from timeless.model import Event

TZ = "America/New_York"


def test_step_and_grids():
    assert query.step(date(2027, 1, 31), "month") == date(2027, 2, 28)
    assert query.step(date(2027, 1, 15), "month", -1) == date(2026, 12, 15)
    assert query.step(date(2027, 1, 1), "week", -1) == date(2026, 12, 25)
    with pytest.raises(ValueError):
        query.step(date(2027, 1, 1), "year")
    assert query.week_days(date(2026, 12, 23))[0] == date(2026, 12, 21)
    grid = query.month_grid(date(2026, 12, 23))
    assert grid[0][0] == date(2026, 11, 30) and grid[-1][-1] == date(2027, 1, 3)
    assert all(len(row) == 7 for row in grid)


def test_create(store, now):
    after = dict(form.blank(datetime(2026, 12, 22, 9)), title="Talk", tags="work talk",
                 attend="no", zoom="123456789", location="Rm 1")
    ev = form.save(store, None, form.blank(), after, now, TZ)
    ev = store.get(ev.uid)
    assert ev.start == datetime(2026, 12, 22, 9) and ev.duration == timedelta(hours=1)
    assert ev.tags == {"work", "talk"} and ev.meta["attend"] == "no"
    assert ev.meta["zoom.id"] == "123456789" and ev.location == "Rm 1"
    with pytest.raises(ValueError):
        form.save(store, None, form.blank(), form.blank(), now, TZ)


def test_edit_changes_only_what_differs(store, now):
    ev = store.save(Event("Group", datetime(2026, 12, 22, 14), TZ, tags={"work"},
                          meta={"zoom.id": "1", "custom": "x"}, rrule="FREQ=WEEKLY"))
    before = form.values(ev)
    assert before["start"] == "2026-12-22 14:00" and before["rrule"] == "FREQ=WEEKLY"
    after = dict(before, title="Group mtg", tags="work dune", zoom="", attend="8")
    form.save(store, ev, before, after, now, TZ)
    ev = store.get(ev.uid)
    assert ev.title == "Group mtg" and ev.tags == {"work", "dune"}
    assert ev.meta == {"custom": "x", "attend": "8"} and ev.rrule == "FREQ=WEEKLY"


def test_edit_one_occurrence(store, now):
    ev = store.save(Event("Group", datetime(2026, 12, 22, 14), TZ, rrule="FREQ=WEEKLY"))
    rid = datetime(2026, 12, 29, 14)
    before = form.values(ev, rid)
    assert before["start"] == "2026-12-29 14:00"
    one = form.save(store, ev, before, dict(before, start="2026-12-30 16:00"), now, TZ, rid)
    assert store.get(one.uid).start == datetime(2026, 12, 30, 16)
    assert rid in store.get(ev.uid).exdates
    with pytest.raises(ValueError):
        form.save(store, ev, before, dict(before, rrule="FREQ=DAILY"), now, TZ,
                  datetime(2027, 1, 5, 14))


def test_neighbor_and_nearest(now):
    from datetime import time
    from zoneinfo import ZoneInfo
    zone = ZoneInfo(TZ)
    weekly = Event("Weekly", datetime(2026, 12, 22, 14), TZ, rrule="FREQ=WEEKLY")
    a = Event("A", datetime(2026, 12, 22, 9), TZ)
    b = Event("B", datetime(2026, 12, 22, 14), TZ)      # same start as Weekly
    late = Event("Late", datetime(2026, 12, 31, 16), TZ)
    events = [weekly, a, b, late]
    first = query.neighbor(events, now)
    assert first.event is a
    second = query.neighbor(events, first)
    assert second.event is b                             # ties ordered by title
    third = query.neighbor(events, second)
    assert third.event is weekly and third.start.date() == date(2026, 12, 22)
    assert query.neighbor(events, third).start.date() == date(2026, 12, 29)
    assert query.neighbor(events, first, forward=False) is None
    assert query.neighbor(events, datetime(2026, 12, 23, tzinfo=zone), forward=False) == third
    assert query.nearest_on(events, date(2026, 12, 22), TZ, time(10)).event is a
    assert query.nearest_on(events, date(2026, 12, 22), TZ, time(13)).event is b
    assert query.nearest_on(events, date(2026, 12, 23), TZ, time(13)) is None
    assert query.nearest_on(events, date(2026, 12, 29), TZ, time(9)).event is weekly


def test_neighbor_in_known_window(now):
    from zoneinfo import ZoneInfo
    zone = ZoneInfo(TZ)
    weekly = Event("Weekly", datetime(2026, 12, 1, 14), TZ, rrule="FREQ=WEEKLY")
    early = Event("Early", datetime(2026, 11, 1, 9), TZ)
    events = [weekly, early, Event("Late", datetime(2027, 3, 1, 9), TZ)]
    lo, hi = datetime(2026, 12, 14, tzinfo=zone), datetime(2026, 12, 28, tzinfo=zone)
    known = (query.window(events, lo, hi), lo, hi)
    occs = query.window(events, datetime(2026, 10, 1, tzinfo=zone),
                        datetime(2027, 4, 1, tzinfo=zone))
    # from every occurrence, either way, the same answer as a full search
    for occ in occs:
        for forward in (True, False):
            assert query.neighbor(events, occ, forward, known=known) \
                == query.neighbor(events, occ, forward)


def test_days(store, now):
    fields = form.blank(datetime(2027, 1, 4, 9), all_day=True)
    assert fields["start"] == "2027-01-04" and fields["duration"] == "1d"
    ev = form.save(store, None, fields, dict(fields, title="Vacation", duration="2w"),
                   now, TZ)
    assert ev.all_day and ev.duration == timedelta(days=14)
    before = form.values(ev)
    ev = form.save(store, ev, before, dict(before, duration="2027-01-08"), now, TZ)
    assert ev.duration == timedelta(days=5)        # Mon to Fri, the last day included
    timed = form.save(store, None, {}, dict(form.blank(datetime(2027, 1, 4, 9)),
                                            title="Talk", duration="10:30am"), now, TZ)
    assert timed.duration == timedelta(minutes=90)
