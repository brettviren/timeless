"""Lay out a day's occurrences on a timeline of text lines.

The day, from the hour of its earliest event on, is cut into lines of
SCALE minutes.  Each timed occurrence
becomes a block spanning the lines its time covers (at least one), in a
lane of its own where blocks would overlap.  All-day occurrences are
kept apart.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .model import Occurrence

SCALE = 15                     # minutes a line
LINES = 24 * 60 // SCALE       # lines a day
DEFAULT_FIRST = 8 * 60 // SCALE  # first line of days without timed events


def line_of(occ: Occurrence, day: date, tz: str) -> int:
    """The line at which occ begins on day (0 if all day or from before)."""
    if occ.event.all_day:
        return 0
    lo = datetime.combine(day, time()).replace(tzinfo=ZoneInfo(tz))
    minutes = max(0, int((occ.start - lo).total_seconds()) // 60)
    return min(LINES - 1, minutes // SCALE)


def first_line(occs: list[Occurrence], days: list[date], tz: str) -> int:
    """The line of the hour in which the earliest timed occurrence on
    any of the days begins: where their timelines start."""
    lines = [line_of(o, d, tz) for d, day_occs in zip(days, occs)
             for o in day_occs if not o.event.all_day]
    if not lines:
        return DEFAULT_FIRST
    per_hour = 60 // SCALE
    return min(lines) // per_hour * per_hour


@dataclass
class Block:
    occ: Occurrence
    top: int                   # first line
    height: int                # lines
    lane: int = 0
    lanes: int = 1             # lanes of the group of blocks overlapping it
    clipped_top: bool = False  # began before the day's first line
    clipped_bottom: bool = False


@dataclass
class Day:
    day: date
    first: int = 0             # the day's line shown first (see first_line)
    blocks: list[Block] = field(default_factory=list)
    all_day: list[Occurrence] = field(default_factory=list)

    @property
    def lines(self) -> int:
        return LINES - self.first

    def lanes_at(self, line: int) -> int:
        """How many lanes the line is split into."""
        return max((b.lanes for b in self.blocks if b.top <= line < b.top + b.height),
                   default=1)

    def minute(self, line: int) -> int:
        """The minute of the day at which a line starts."""
        return (self.first + line) * SCALE

    def label(self, line: int) -> str:
        """The time of day at the start of a line, as HH:MM."""
        minutes = self.minute(line)
        return f"{minutes // 60:02d}:{minutes % 60:02d}"

    def line_at(self, when: datetime) -> int | None:
        """The line holding the wall-clock time when (in the day's zone),
        or None if when is on another day or before the first line."""
        if when.date() != self.day:
            return None
        line = (when.hour * 60 + when.minute) // SCALE - self.first
        return line if line >= 0 else None


def layout(occs: list[Occurrence], day: date, tz: str, first: int = 0) -> Day:
    """Place the occurrences of day (in zone tz) on the day's lines from
    the first on."""
    zone = ZoneInfo(tz)
    lo = datetime.combine(day, time()).replace(tzinfo=zone) + timedelta(minutes=first * SCALE)
    hi = datetime.combine(day + timedelta(days=1), time()).replace(tzinfo=zone)
    out = Day(day, first)
    step = timedelta(minutes=SCALE)
    for occ in occs:
        if occ.event.all_day:
            out.all_day.append(occ)
        elif occ.start < hi and occ.end > lo:
            begin, end = max(occ.start, lo), min(occ.end, hi)
            top = min(int((begin - lo) / step), out.lines - 1)
            bottom = max(top + 1, -int(-(end - lo) // step))  # ceiling
            out.blocks.append(Block(occ, top, min(bottom, out.lines) - top,
                                    clipped_top=occ.start < lo, clipped_bottom=occ.end > hi))
    _assign_lanes(out)
    return out


def _assign_lanes(day: Day):
    """Put each block in the lowest lane free over its lines.  Blocks that
    overlap, directly or through others, form a group sharing the width:
    each gets the group's lane count."""
    group: list[Block] = []
    ends: list[int] = []       # per lane, the line after its last block

    def close():
        for b in group:
            b.lanes = max(1, len(ends))

    for block in sorted(day.blocks, key=lambda b: (b.top, -b.height)):
        if ends and max(ends) <= block.top:   # nothing still open: a new group
            close()
            group, ends = [], []
        for lane, end in enumerate(ends):
            if end <= block.top:
                break
        else:
            lane = len(ends)
            ends.append(0)
        block.lane = lane
        ends[lane] = block.top + block.height
        group.append(block)
    close()
