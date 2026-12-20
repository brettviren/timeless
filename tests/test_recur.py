from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from timeless import recur
from timeless.model import Event

TZ = "America/New_York"
Z = ZoneInfo(TZ)


def weekly(**kw):
    return Event(title="w", start=datetime(2027, 3, 1, 9), tz=TZ, rrule="FREQ=WEEKLY", **kw)


def test_build_rrule():
    assert recur.build_rrule("weekly", TZ, interval=2, byday=["mon", "th"]) == \
        "FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH"
    assert recur.build_rrule("weekdays", TZ) == "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"
    rule = recur.build_rrule("daily", TZ, until=datetime(2027, 1, 1).date())
    assert rule == "FREQ=DAILY;UNTIL=20270102T045959Z"
    with pytest.raises(ValueError):
        recur.build_rrule("hourly", TZ)


def test_normalize_until():
    assert recur.normalize_rrule("freq=daily;until=20270101", TZ) == \
        "FREQ=DAILY;UNTIL=20270102T045959Z"


def test_dst_keeps_wall_clock():
    ev = weekly()
    occs = recur.occurrences(ev, datetime(2027, 3, 1, tzinfo=Z), datetime(2027, 3, 22, tzinfo=Z))
    assert [o.start.hour for o in occs] == [9, 9, 9]
    assert occs[1].start.utcoffset() != occs[2].start.utcoffset()  # DST on 2027-03-14


def test_exdates_and_occurrence_on():
    ev = weekly(exdates={datetime(2027, 3, 8, 9)})
    occs = recur.occurrences(ev, datetime(2027, 3, 1, tzinfo=Z), datetime(2027, 3, 22, tzinfo=Z))
    assert [o.start.day for o in occs] == [1, 15]
    assert recur.occurrence_on(ev, datetime(2027, 3, 8), False).recurrence_id.day == 8
    with pytest.raises(LookupError):
        recur.occurrence_on(ev, datetime(2027, 3, 9), False)


def test_truncate():
    ev = weekly()
    ev.rrule = recur.truncate("FREQ=WEEKLY;COUNT=10", datetime(2027, 3, 15, tzinfo=Z))
    occs = recur.occurrences(ev, datetime(2027, 1, 1, tzinfo=Z), datetime(2028, 1, 1, tzinfo=Z))
    assert [o.start.day for o in occs] == [1, 8]


def test_in_progress_is_found():
    ev = Event(title="x", start=datetime(2027, 1, 1, 9), tz=TZ, duration=timedelta(hours=2))
    t = datetime(2027, 1, 1, 10, tzinfo=Z)
    assert recur.occurrences(ev, t, t + timedelta(hours=1))


def test_describe():
    assert recur.describe("FREQ=WEEKLY;INTERVAL=2;BYDAY=TU") == "every 2 weeks on TU"
