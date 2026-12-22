from datetime import datetime, timedelta

import pytest

from timeless import edit
from timeless.edit import Changes

TZ = "America/New_York"


def test_create_timed(now):
    ev = edit.create("x", Changes(start="tue 14:00", end="15:30"), now, TZ)
    assert ev.start == datetime(2026, 12, 22, 14)
    assert ev.duration == timedelta(minutes=90)
    assert not ev.all_day


def test_create_all_day(now):
    ev = edit.create("x", Changes(start="2026-12-24", end="2026-12-26"), now, TZ)
    assert ev.all_day and ev.duration == timedelta(days=3)


def test_create_repeating(now):
    ev = edit.create("x", Changes(start="mon 10:00", repeat="weekly", byday=["mo", "we"]),
                     now, TZ)
    assert ev.rrule == "FREQ=WEEKLY;BYDAY=MO,WE"
    edit.apply(ev, Changes(interval=2), now)
    assert ev.rrule == "FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE"
    edit.apply(ev, Changes(repeat="none"), now)
    assert ev.rrule is None


def test_meta(now):
    ev = edit.create("x", Changes(start="10:00", zoom="https://a.zoom.us/j/99?pwd=q",
                                  passcode="7", meta={"phone": "555"}), now, TZ)
    assert ev.meta == {"zoom.url": "https://a.zoom.us/j/99?pwd=q", "zoom.domain": "a.zoom.us",
                       "zoom.id": "99", "zoom.pwd": "q", "zoom.passcode": "7", "phone": "555"}
    edit.apply(ev, Changes(zoom="123 456 789"), now)
    assert ev.meta["zoom.id"] == "123456789" and "zoom.url" not in ev.meta
    assert ev.meta["zoom.passcode"] == "7"
    edit.apply(ev, Changes(unset=["zoom"]), now)
    assert ev.meta == {"phone": "555"}
    with pytest.raises(KeyError):
        edit.apply(ev, Changes(unset=["nope"]), now)


def test_cancel_end_detach(now):
    ev = edit.create("x", Changes(start="tue 14:00", repeat="weekly"), now, TZ)
    assert edit.cancel(ev, ["2026-12-29"], now) == [datetime(2026, 12, 29, 14)]
    edit.cancel(ev, ["2026-12-29"], now, undo=True)
    assert not ev.exdates
    single = edit.detach(ev, "2027-01-05", now)
    assert datetime(2027, 1, 5, 14) in ev.exdates
    assert single.rrule is None and single.start == datetime(2027, 1, 5, 14)
    assert single.meta["timeless.parent"] == ev.uid
    edit.end_series(ev, "2027-02-01", now)
    assert "UNTIL=" in ev.rrule
    with pytest.raises(ValueError):
        edit.end_series(ev, "2026-12-01", now)


def test_shift(now):
    ev = edit.create("x", Changes(start="tue 14:00", duration="1h"), now, TZ)
    assert edit.shift(ev, timedelta(minutes=15), timedelta(minutes=15), now) is ev
    assert ev.start == datetime(2026, 12, 22, 14, 15) and ev.duration == timedelta(hours=1)
    edit.shift(ev, timedelta(0), timedelta(minutes=-30), now)
    assert ev.duration == timedelta(minutes=30)
    with pytest.raises(ValueError):
        edit.shift(ev, timedelta(0), timedelta(minutes=-30), now)
    assert ev.duration == timedelta(minutes=30)


def test_shift_occurrence(now):
    ev = edit.create("x", Changes(start="tue 14:00", repeat="weekly"), now, TZ)
    with pytest.raises(ValueError):
        edit.shift(ev, timedelta(minutes=15), timedelta(minutes=15), now)
    on = datetime(2026, 12, 29, 14)
    single = edit.shift(ev, timedelta(minutes=-30), timedelta(0), now, on=on)
    assert single is not ev and not single.rrule and on in ev.exdates
    assert single.start == datetime(2026, 12, 29, 13, 30)
    assert single.duration == timedelta(minutes=90) and ev.duration == timedelta(hours=1)
    allday = edit.create("y", Changes(start="2026-12-24"), now, TZ)
    with pytest.raises(ValueError):
        edit.shift(allday, timedelta(minutes=15), timedelta(minutes=15), now)
    edit.shift(allday, timedelta(days=2), timedelta(days=2), now)
    assert allday.start == datetime(2026, 12, 26) and allday.duration == timedelta(days=1)
