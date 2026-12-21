"""Apply named Jinja2 templates to events and occurrences.

Templates are looked up by name in this order: inline templates from the
config file, then NAME.j2 in each user template directory, then the
templates shipped with timeless.
"""

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from jinja2 import ChainableUndefined, ChoiceLoader, DictLoader, Environment, FileSystemLoader

from . import attend, color, recur
from .meta import nest
from .model import Event, Occurrence
from .timeparse import format_duration

BUILTIN_DIR = Path(__file__).parent / "templates"
SUFFIX = ".j2"


class Renderer:
    def __init__(self, dirs: list[Path] | None = None, inline: dict[str, str] | None = None):
        self.dirs = [Path(d) for d in (dirs or [])] + [BUILTIN_DIR]
        self.inline = {name + SUFFIX: text for name, text in (inline or {}).items()}
        self.env = Environment(
            loader=ChoiceLoader([DictLoader(self.inline), FileSystemLoader(self.dirs)]),
            undefined=ChainableUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.env.filters["duration"] = format_duration

    def names(self) -> list[str]:
        return sorted({n.removesuffix(SUFFIX) for n in self.env.list_templates()
                       if n.endswith(SUFFIX)})

    def source(self, name: str) -> str:
        src, _, _ = self.env.loader.get_source(self.env, name + SUFFIX)
        return src

    def render(self, name: str, context: dict) -> str:
        return self.env.get_template(name + SUFFIX).render(context).rstrip("\n")


def context(item: Event | Occurrence, tz: str, now: datetime | None = None,
            skip: attend.Skip | None = None, colors: dict[str, str] | None = None) -> dict:
    """Template variables for an event or one of its occurrences.

    Times are shown in zone tz.  ``meta`` is nested (meta.zoom.id) and
    ``m`` is flat (m["zoom.id"]).  ``attend`` is "yes" or "no" and
    ``importance`` 0-9 (see timeless.attend).  Given skip (from
    attend.skipped), ``skipped`` is true and ``skipped_for`` is the
    title of the more important meeting, if any.  ``color`` is the
    event's color (#rrggbb), its own or, given the source colors (from
    color.for_store), its source's; ``own_color`` says which.
    ``cancelled`` lists the starts (in the event's zone) of cancelled
    occurrences, split into ``cancelled_past`` and ``cancelled_upcoming``
    at now.
    """
    occ = item if isinstance(item, Occurrence) else Occurrence(item, item.aware_start)
    ev = occ.event
    zone = ZoneInfo(tz)
    now = (now or datetime.now(zone)).astimezone(zone)
    cancelled = sorted(ev.exdates)
    past = [d for d in cancelled if d.replace(tzinfo=ev.zone) < now]
    att = attend.of(occ)
    return dict(
        uid=ev.uid, short=ev.short, title=ev.title,
        start=occ.start.astimezone(zone), end=occ.end.astimezone(zone),
        event_start=occ.start, event_tz=ev.tz, tz=tz,
        duration=ev.duration, minutes=int(ev.duration.total_seconds() // 60),
        all_day=ev.all_day, recurring=ev.recurring, rrule=ev.rrule or "",
        repeats=recur.describe(ev.rrule),
        cancelled=cancelled, cancelled_past=past, cancelled_upcoming=cancelled[len(past):],
        location=ev.location, description=ev.description, tags=sorted(ev.tags),
        origin=ev.origin,
        attend=att.status, importance=att.importance,
        skipped=skip is not None, skipped_for=skip.winner.event.title if skip and skip.winner else "",
        color=color.of(ev, colors or {}), own_color=color.own(ev),
        meta=nest(ev.meta), m=dict(ev.meta), event=ev,
        now=now,
    )
