from datetime import date, datetime, timedelta

from timeless import timeline
from timeless.model import Event, Occurrence

TZ = "America/New_York"
DAY = date(2026, 12, 22)


def occ(title, hour, minute=0, minutes=60, all_day=False, day=22):
    ev = Event(title, datetime(2026, 12, day, hour, minute), TZ, all_day=all_day,
               duration=timedelta(days=1) if all_day else timedelta(minutes=minutes))
    return Occurrence(ev, ev.aware_start)


def test_layout_whole_day():
    occs = [occ("Early", 6), occ("Overnight", 23, 0, 120, day=21), occ("Standup", 9, 30, 10),
            occ("A", 14), occ("B", 14, 30), occ("C", 15, 0, 30), occ("Late", 23, 30, 60),
            occ("Holiday", 0, all_day=True)]
    day = timeline.layout(occs, DAY, TZ)
    assert day.lines == 96 and day.label(0) == "00:00" and day.label(38) == "09:30"
    assert day.minute(38) == 9 * 60 + 30
    assert [o.event.title for o in day.all_day] == ["Holiday"]
    blocks = {b.occ.event.title: b for b in day.blocks}
    assert (blocks["Early"].top, blocks["Early"].height) == (24, 4)
    over = blocks["Overnight"]
    assert (over.top, over.height, over.clipped_top) == (0, 4, True)
    late = blocks["Late"]
    assert (late.top, late.height, late.clipped_bottom) == (94, 2, True)
    assert (blocks["Standup"].top, blocks["Standup"].height) == (38, 1)   # under a line
    a, b, c = blocks["A"], blocks["B"], blocks["C"]
    assert (a.top, a.height, a.lane) == (56, 4, 0)
    assert (b.top, b.height, b.lane) == (58, 4, 1)
    assert (c.top, c.lane) == (60, 0) and a.lanes == b.lanes == c.lanes == 2
    assert blocks["Standup"].lanes == 1
    assert day.lanes_at(38) == 1 and day.lanes_at(58) == 2


def test_first_line():
    days = [DAY, DAY + timedelta(days=1)]
    occs = [[occ("A", 14), occ("Holiday", 0, all_day=True)], [occ("B", 9, 45, day=23)]]
    assert timeline.first_line(occs, days, TZ) == 36        # 09:00
    assert timeline.first_line([[], []], days, TZ) == 32    # nothing timed: 08:00
    day = timeline.layout(occs[0], DAY, TZ, first=36)
    assert day.lines == 60 and day.label(0) == "09:00" and day.minute(1) == 9 * 60 + 15
    assert day.blocks[0].top == 20


def test_line_at():
    day = timeline.layout([], DAY, TZ, first=36)              # from 09:00
    assert day.line_at(datetime(2026, 12, 22, 9, 0)) == 0
    assert day.line_at(datetime(2026, 12, 22, 14, 44)) == 22   # 14:30
    assert day.line_at(datetime(2026, 12, 22, 8, 59)) is None  # before the first line
    assert day.line_at(datetime(2026, 12, 23, 14, 44)) is None  # another day


def test_line_of():
    assert timeline.line_of(occ("x", 17, 30), DAY, TZ) == 70
    assert timeline.line_of(occ("x", 23, 0, 120, day=21), DAY, TZ) == 0
    assert timeline.line_of(occ("x", 0, all_day=True), DAY, TZ) == 0
