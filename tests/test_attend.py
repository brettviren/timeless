from datetime import datetime, timedelta

import pytest

from timeless import attend, edit, query, rules
from timeless.model import Event, Occurrence

TZ = "America/New_York"


def weekly():
    return Event(title="Group", start=datetime(2027, 1, 5, 14), tz=TZ,
                 rrule="FREQ=WEEKLY", meta={})


def occ(event, day):
    return Occurrence(event, datetime(2027, 1, day, 14).replace(tzinfo=event.zone))


def test_parse():
    assert attend.parse("yes 8") == ("yes", 8)
    assert attend.parse("NO") == ("no", None)
    assert attend.parse("3") == (None, 3)
    for bad in ("maybe", "10", "yes -1"):
        with pytest.raises(ValueError):
            attend.parse(bad)


def test_defaults_and_series_override():
    ev = weekly()
    assert attend.of(occ(ev, 5)) == attend.Attendance("yes", 5)
    attend.mark(ev, importance=8)
    attend.mark(ev, status="no", rid=datetime(2027, 1, 12, 14))
    attend.mark(ev, importance=2, rid=datetime(2027, 1, 19, 14))
    assert ev.meta == {"attend": "8", "attend.20270112T1400": "no",
                       "attend.20270119T1400": "2"}
    assert attend.of(occ(ev, 5)) == attend.Attendance("yes", 8)
    assert attend.of(occ(ev, 12)) == attend.Attendance("no", 8)
    assert attend.of(occ(ev, 19)) == attend.Attendance("yes", 2)
    attend.mark(ev, status="no")
    assert ev.meta["attend"] == "no 8"
    attend.clear(ev, datetime(2027, 1, 12, 14))
    assert "attend.20270112T1400" not in ev.meta
    attend.clear(ev, everything=True)
    assert ev.meta == {}


def test_detach_keeps_occurrence_attendance(now):
    ev = weekly()
    attend.mark(ev, importance=8)
    attend.mark(ev, importance=2, rid=datetime(2027, 1, 12, 14))
    single = edit.detach(ev, "2027-01-12", now)
    assert single.meta["attend"] == "yes 2"
    assert not attend.overrides(single)


def test_skipped_resolves_conflicts():
    hi = Event(title="Review", start=datetime(2027, 1, 5, 14, 30), tz=TZ, meta={"attend": "9"})
    info = Event(title="Seminar", start=datetime(2027, 1, 5, 14), tz=TZ, meta={"attend": "no"})
    ev = weekly()
    occs = query.window([ev, hi, info], datetime(2027, 1, 5, tzinfo=ev.zone),
                        datetime(2027, 1, 6, tzinfo=ev.zone))
    skips = {o.event.title: s for o, s in zip(occs, attend.skipped(occs))}
    assert skips["Group"].winner.event is hi
    assert skips["Seminar"] == attend.Skip()
    assert skips["Review"] is None


def test_info_pseudo_tag():
    ev = weekly()
    assert "is:info" not in rules.effective_tags(ev, {})
    attend.mark(ev, status="no")
    assert "is:info" in rules.effective_tags(ev, {})


def test_toggle_and_adjust():
    ev = Event(title="Talk", start=datetime(2027, 1, 5, 14), tz=TZ)
    one = Occurrence(ev, ev.aware_start)
    assert not attend.toggle(one).attending and ev.meta["attend"] == "no"
    assert attend.toggle(one).attending and ev.meta["attend"] == "yes"
    assert attend.adjust(one, 1).importance == 6 and ev.meta["attend"] == "yes 6"
    for _ in range(5):
        attend.adjust(one, 1)
    assert attend.of(one).importance == 9
    # a repeating event changes just the occurrence
    series = weekly()
    attend.toggle(occ(series, 12))
    attend.adjust(occ(series, 12), -2)
    assert series.meta == {"attend.20270112T1400": "no 3"}
    assert attend.of(occ(series, 19)).attending


def test_circled():
    assert [attend.circled(i) for i in (0, 1, 5, 9)] == ["⓪", "①", "⑤", "⑨"]
