from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from timeless import query, timeline
from timeless.model import Event, Occurrence

TZ = "America/New_York"
DAY = date(2026, 12, 22)


def occ(title, hour, minute=0, minutes=60, all_day=False):
    ev = Event(title, datetime(2026, 12, 22, hour, minute), TZ, all_day=all_day,
               duration=timedelta(days=1) if all_day else timedelta(minutes=minutes))
    return Occurrence(ev, ev.aware_start)


def test_scale_for():
    assert timeline.scale_for(40) == 15
    assert timeline.scale_for(31) == 30
    assert timeline.scale_for(8) == 60
    assert timeline.scale_for(7) is None


def test_layout_blocks_and_counts():
    occs = [occ("Early", 6), occ("Straddle", 7, 30), occ("Standup", 9, 30, 15),
            occ("A", 14), occ("B", 14, 30), occ("C", 15, 0, 30), occ("Late", 18),
            occ("Holiday", 0, all_day=True)]
    day = timeline.layout(occs, DAY, TZ, 30)
    assert day.lines == 16 and day.label(0) == "08:00" and day.label(3) == "09:30"
    assert (day.before, day.after) == (1, 1)
    assert [o.event.title for o in day.all_day] == ["Holiday"]
    blocks = {b.occ.event.title: b for b in day.blocks}
    straddle = blocks["Straddle"]
    assert (straddle.top, straddle.height, straddle.clipped_top) == (0, 1, True)
    assert (blocks["Standup"].top, blocks["Standup"].height) == (3, 1)   # 15 min: one line
    a, b, c = blocks["A"], blocks["B"], blocks["C"]
    assert (a.top, a.height, a.lane) == (12, 2, 0)
    assert (b.top, b.height, b.lane) == (13, 2, 1)
    assert (c.top, c.lane) == (14, 0) and a.lanes == b.lanes == c.lanes == 2
    assert blocks["Standup"].lanes == 1
    assert day.lanes_at(3) == 1 and day.lanes_at(13) == 2


def test_window_moves():
    assert timeline.clamp_start(20 * 60) == 16 * 60
    assert timeline.clamp_start(-60) == 0
    assert timeline.follow(8 * 60, occ("x", 17, 30), TZ) == 10 * 60
    assert timeline.follow(8 * 60, occ("x", 6, 45), TZ) == 6 * 60
    assert timeline.follow(8 * 60, occ("x", 9), TZ) == 8 * 60
    day = timeline.layout([occ("Late", 18)], DAY, TZ, 60, start=12 * 60)
    assert day.blocks[0].top == 6 and day.after == 0
