"""Lay out a day's occurrences on a timeline of text lines.

A window of some hours of the day is cut into lines of a fixed number of
minutes (the scale).  Each timed occurrence becomes a block spanning the
lines its time covers (at least one), in a lane of its own where blocks
would overlap.  All-day occurrences are kept apart, and those wholly
before or after the window are counted.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .model import Occurrence

SCALES = (15, 30, 60)          # minutes per line, finest first
HOURS = 8                      # the window
DEFAULT_START = 8 * 60         # minutes after midnight


def scale_for(lines: int, hours: int = HOURS) -> int | None:
    """The finest scale showing the window in at most lines, None if even
    the coarsest needs more."""
    for minutes in SCALES:
        if hours * 60 // minutes <= lines:
            return minutes
    return None


def clamp_start(start: int, hours: int = HOURS) -> int:
    """A window start (minutes after midnight) kept within the day."""
    return max(0, min(start, 24 * 60 - hours * 60))


def follow(start: int, occ: Occurrence, tz: str, hours: int = HOURS) -> int:
    """The window start, moved by whole hours if needed so that occ starts
    inside the window."""
    local = occ.start.astimezone(ZoneInfo(tz))
    minute = local.hour * 60 + local.minute
    if occ.event.all_day or start <= minute < start + hours * 60:
        return start
    if minute < start:
        return clamp_start(minute // 60 * 60, hours)
    return clamp_start((minute - hours * 60) // 60 * 60 + 60, hours)


@dataclass
class Block:
    occ: Occurrence
    top: int                   # first line
    height: int                # lines
    lane: int = 0
    lanes: int = 1             # lanes of the group of blocks overlapping it
    clipped_top: bool = False  # began before the window
    clipped_bottom: bool = False


@dataclass
class Day:
    day: date
    lines: int
    scale: int
    start: int                 # window start, minutes after midnight
    blocks: list[Block] = field(default_factory=list)
    all_day: list[Occurrence] = field(default_factory=list)
    before: int = 0            # occurrences ending at or before the window
    after: int = 0             # occurrences starting at or after its end

    def lanes_at(self, line: int) -> int:
        """How many lanes the line is split into."""
        return max((b.lanes for b in self.blocks if b.top <= line < b.top + b.height),
                   default=1)

    def label(self, line: int) -> str:
        """The time of day at the start of a line, as HH:MM."""
        minutes = self.start + line * self.scale
        return f"{minutes // 60:02d}:{minutes % 60:02d}"


def layout(occs: list[Occurrence], day: date, tz: str, scale: int,
           start: int = DEFAULT_START, hours: int = HOURS) -> Day:
    """Place the occurrences of day (in zone tz) on the window of hours
    starting start minutes after midnight, scale minutes per line."""
    zone = ZoneInfo(tz)
    lines = hours * 60 // scale
    lo = datetime.combine(day, time()).replace(tzinfo=zone) + timedelta(minutes=start)
    hi = lo + timedelta(hours=hours)
    out = Day(day, lines, scale, start)
    step = timedelta(minutes=scale)
    for occ in occs:
        if occ.event.all_day:
            out.all_day.append(occ)
        elif occ.end <= lo:
            out.before += 1
        elif occ.start >= hi:
            out.after += 1
        else:
            first = max(occ.start, lo)
            last = min(occ.end, hi)
            top = int((first - lo) / step)
            bottom = max(top + 1, -int(-(last - lo) // step))  # ceiling
            out.blocks.append(Block(occ, top, min(bottom, lines) - top,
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
