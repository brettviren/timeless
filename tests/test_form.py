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
