"""An event as a form of text fields, for interactive editors.

values() gives the fields for an event, save() applies an edited copy
of them: creating an event, changing one, or changing a single
occurrence of a repeating one (split off as with "change --on").
Only fields that differ from what the form started with are applied.
"""

from datetime import datetime

from . import attend, color, edit
from .model import Event
from .store import Store
from .timeparse import format_duration, parse_duration

FIELDS = [
    ("title", "Title"),
    ("start", "Start"),
    ("duration", "Duration"),
    ("location", "Location"),
    ("tags", "Tags"),
    ("attend", "Attend"),
    ("color", "Color"),
    ("zoom", "Zoom"),
    ("url", "URL"),
    ("rrule", "Repeat (RRULE)"),
    ("description", "Description"),
]

HINTS = {
    "start": "e.g. 2027-01-05 14:00, tue 9am; a date alone is all-day",
    "duration": "e.g. 45m, 1h30m, 3d, 2w; or the end: 5pm, fri, 2027-01-15 (the last day)",
    "tags": "space separated",
    "attend": "yes or no and/or importance 0-9",
    "color": "#rrggbb or a name like teal, tomato; empty for the source's color",
    "zoom": "meeting id or join URL",
    "rrule": "e.g. FREQ=WEEKLY;BYDAY=TU; empty for none",
}


def blank(start: datetime | None = None, all_day: bool = False) -> dict[str, str]:
    """Fields of a new event, optionally starting at start, all day
    (lasting days) if all_day."""
    out = {name: "" for name, _ in FIELDS}
    out["duration"] = "1d" if all_day else "1h"
    if start is not None:
        out["start"] = f"{start:%Y-%m-%d}" if all_day else f"{start:%Y-%m-%d %H:%M}"
    return out


def values(event: Event, start: datetime | None = None) -> dict[str, str]:
    """Fields of an event.  start (naive, in the event's zone) replaces
    the event's own, e.g. to edit one occurrence."""
    start = start or event.start
    zoom = event.meta.get("zoom.url") or event.meta.get("zoom.id", "")
    return {
        "title": event.title,
        "start": f"{start:%Y-%m-%d}" if event.all_day else f"{start:%Y-%m-%d %H:%M}",
        "duration": format_duration(event.duration),
        "location": event.location,
        "tags": " ".join(sorted(event.tags)),
        "attend": event.meta.get(attend.KEY, ""),
        "color": event.meta.get(color.KEY, ""),
        "zoom": zoom,
        "url": event.meta.get("url", ""),
        "rrule": event.rrule or "",
        "description": event.description,
    }


def changes(before: dict[str, str], after: dict[str, str]) -> edit.Changes:
    """Changes turning fields before into after (attend is left out)."""
    ch = edit.Changes()
    differs = {k for k in after if after[k].strip() != before.get(k, "").strip()}
    for name in ("title", "start", "location", "description"):
        if name in differs:
            setattr(ch, name, after[name].strip() if name != "description" else after[name])
    if "duration" in differs:
        text = after["duration"].strip()
        try:
            parse_duration(text)
            ch.duration = text
        except ValueError:  # an end instead
            ch.end = text
    if "tags" in differs:
        old, new = set(before.get("tags", "").split()), set(after["tags"].split())
        ch.tags, ch.untag = sorted(new - old), sorted(old - new)
    if "zoom" in differs:
        if after["zoom"].strip():
            ch.zoom = after["zoom"].strip()
        else:
            ch.unset.append("zoom")
    if "url" in differs:
        if after["url"].strip():
            ch.url = after["url"].strip()
        else:
            ch.unset.append("url")
    if "color" in differs:
        ch.color = after["color"].strip()
    if "rrule" in differs:
        ch.rrule = after["rrule"].strip()
    return ch


def _set_attend(event: Event, text: str):
    status, importance = attend.parse(text)
    attend.clear(event)
    if status or importance is not None:
        attend.mark(event, status, importance)


def save(store: Store, event: Event | None, before: dict[str, str], after: dict[str, str],
         now: datetime, tz: str, on: datetime | None = None) -> Event:
    """Apply edited fields and save.  event None creates a new event; with
    on (an occurrence's naive start in the event's zone), only that
    occurrence of a repeating event is changed.  Return the saved event.
    Raise ValueError or KeyError for bad input, saving nothing."""
    if not after.get("title", "").strip():
        raise ValueError("a title is required")
    if event is None:
        before = {}
    ch = changes(before, after)
    if event is None:
        target = edit.create(after["title"].strip(), ch, now, tz)
    elif on is not None:
        if ch.rrule is not None:
            raise ValueError("repetition can't be changed for a single occurrence")
        target = edit.detach(event, f"{on:%Y-%m-%d %H:%M}", now)
        edit.apply(target, ch, now)
    else:
        target = edit.apply(event, ch, now)
    if after.get("attend", "").strip() != before.get("attend", "").strip():
        _set_attend(target, after["attend"])
    if event is not None and on is not None:
        store.save(event)
    return store.save(target)
