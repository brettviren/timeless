"""What the shell can complete from the config file and the store.

Each completer is the ``shell_complete`` of parameters in timeless.cli.
They run while a command line is being typed, so whatever goes wrong they
say nothing, and they only ever read.
"""

import re
import sqlite3
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from functools import cached_property, wraps
from pathlib import Path
from zoneinfo import ZoneInfo, available_timezones

import click
from click.shell_completion import CompletionItem

from . import color, query, recur, rules, schedule
from .config import Settings, load_settings
from .endpoints import Endpoint, endpoint_types
from .model import Event, Scheduling
from .render import Renderer
from .store import Store
from .timeparse import parse_when

LIMIT = 200
_PLAIN = re.compile(r"[\w:./@+=,?-]*")  # what shells take as is


class ReadOnlyStore(Store):
    """A store that must exist and is neither migrated nor written."""

    def __init__(self, path: Path):
        self.path = path
        self.db = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=0.2)
        self.db.row_factory = sqlite3.Row


class View:
    """What to complete from, given the command line so far."""

    def __init__(self, ctx: click.Context):
        self.ctx = ctx
        self.options = ctx.find_root().params  # click does not run the group itself to complete

    @cached_property
    def settings(self) -> Settings:
        return load_settings(*(self.options.get(k) for k in ("config", "db", "tz")))

    @cached_property
    def store(self) -> Store:
        return ReadOnlyStore(self.settings.database)

    @cached_property
    def now(self) -> datetime:
        zone = ZoneInfo(self.settings.timezone)
        now = datetime.now(zone)
        if self.options.get("now"):
            now = parse_when(self.options["now"], now.replace(tzinfo=None))[0].replace(tzinfo=zone)
        return now

    def close(self):
        if "store" in self.__dict__:
            self.store.close()

    def argument(self, name: str) -> str | None:
        """The value given for a positional argument.  Click leaves them
        unassigned in ctx.args when completing the value of an option."""
        names = [p.name for p in self.ctx.command.params if isinstance(p, click.Argument)]
        return self.ctx.params.get(name) or dict(zip(names, self.ctx.args)).get(name)

    def event(self) -> Event | None:
        """The event the command is about, if it was given."""
        ref = self.argument("event")
        return self.store.resolve(ref) if ref else None

    def scheduling(self) -> Scheduling:
        ref = self.argument("scheduling")
        if not ref:  # which would match any
            raise LookupError("no scheduling given")
        return self.store.resolve_scheduling(ref)


def completer(find: Callable[[View, str], Iterable[tuple[str, str | None]]]):
    """Make a ``shell_complete`` of a function that finds values, best
    first, each with a help text."""

    @wraps(find)
    def shell_complete(ctx: click.Context, param: click.Parameter,
                       incomplete: str) -> list[CompletionItem]:
        view = View(ctx)
        try:
            found = dict(find(view, incomplete))
            many = param.nargs == -1 or getattr(param, "multiple", False)
            given = (ctx.params.get(param.name) or ()) if many else ()
            return [CompletionItem(v, help=" ".join(h.split()) if h else None)
                    for v, h in found.items()
                    if v.lower().startswith(incomplete.lower()) and v not in given
                    and _PLAIN.fullmatch(v[len(incomplete):]) and not v.startswith("-")]
        except Exception:  # a traceback would garble the command line being typed
            return []
        finally:
            view.close()

    return shell_complete


# ---- events


def _find_events(v: View, incomplete: str, where: str):
    """Ids of events, those to come first and then the latest, and titles
    that are one word, once something is typed."""
    prefix, today = incomplete.lower(), v.now.date()
    # a COUNT is taken as ended: its end is not known without expanding it
    ended = "(instr(rrule, 'COUNT=') OR instr(rrule, 'UNTIL=') " \
        "AND substr(rrule, instr(rrule, 'UNTIL=') + 6, 8) < :day)"
    rows = v.store.db.execute(
        f"SELECT uid, title, start FROM events WHERE {where} AND substr(uid, 1, :n) = :prefix "
        f"ORDER BY CASE WHEN rrule IS NOT NULL AND NOT {ended} THEN 0 "
        "ELSE abs(julianday(start) - julianday(:today)) END LIMIT :limit",
        dict(n=len(prefix), prefix=prefix, day=f"{today:%Y%m%d}", today=today.isoformat(),
             limit=LIMIT))
    found = [(r["uid"][:8], f"{r['start'][:10]} {r['title']}") for r in rows]
    if prefix:
        found += [(r["title"], r["start"][:10]) for r in v.store.db.execute(
            f"SELECT title, start FROM events WHERE {where} AND substr(lower(title), 1, ?) = ? "
            "AND instr(title, ' ') = 0 GROUP BY lower(title) HAVING count(*) = 1 "
            "ORDER BY start DESC LIMIT ?", (len(prefix), prefix, LIMIT))]
    return found


@completer
def complete_event(v: View, incomplete):
    return _find_events(v, incomplete, "deleted=0")


@completer
def complete_series(v: View, incomplete):
    """Repeating events."""
    return _find_events(v, incomplete, "deleted=0 AND rrule IS NOT NULL")


@completer
def complete_removed(v: View, incomplete):
    """Events that `admin restore` can bring back."""
    return _find_events(v, incomplete, "deleted=1")


@completer
def complete_target(v: View, incomplete):
    """What `render` applies to: words for times, or events."""
    words = [("next", "the next meeting"), ("today", None), ("tomorrow", None),
             ("week", "this week")]
    return words + _find_events(v, incomplete, "deleted=0")


@completer
def complete_occurrence(v: View, incomplete):
    """Dates of the event's coming occurrences, or with --undo its cancelled ones."""
    event = v.event()
    if v.ctx.params.get("undo"):
        starts = sorted(event.exdates, reverse=True)
    elif event.rrule:
        starts = [o.recurrence_id for o in query.upcoming([event], v.now, 60)]
    else:
        starts = []
    return [(f"{s:%Y-%m-%d}", f"{s:%a %H:%M}") for s in starts]


@completer
def complete_series_end(v: View, incomplete):
    """Dates from which a series can end: not its first."""
    event = v.event()
    return [(f"{s:%Y-%m-%d}", f"{s:%a %H:%M}")
            for s in (o.recurrence_id for o in query.upcoming([event], v.now, 60))
            if event.rrule and s.date() > event.start.date()]


@completer
def complete_indico(v: View, incomplete):
    """Indico pages of events held, to import again."""
    return [(r["value"], r["title"]) for r in v.store.db.execute(
        "SELECT value, title FROM meta JOIN events USING (uid) WHERE key='indico.url' "
        "AND deleted=0 AND instr(value, '?') = 0 AND substr(value, 1, ?) = ? "
        "ORDER BY start DESC LIMIT ?", (len(incomplete), incomplete, LIMIT))]


# ---- tags and metadata


def _count(n: int) -> str:
    return f"{n} event{'' if n == 1 else 's'}"


@completer
def complete_tag(v: View, incomplete):
    """Known tags, but those the event has."""
    event = v.event()
    return [(t, _count(n)) for t, n in sorted(v.store.tag_counts().items())
            if not event or t not in event.tags]


@completer
def complete_event_tag(v: View, incomplete):
    """The tags of the event."""
    return [(t, None) for t in sorted(v.event().tags)]


@completer
def complete_parent(v: View, incomplete):
    """Tags that the tag CHILD can be nested in."""
    child, parents = v.argument("child"), v.store.tag_parents()
    return [(t, _count(n)) for t, n in sorted(v.store.tag_counts().items())
            if t not in parents.get(child, ()) and not rules.would_cycle(child, t, parents)]


@completer
def complete_nested(v: View, incomplete):
    """Tags that are nested in others."""
    return [(t, f"in {' '.join(sorted(ps))}") for t, ps in sorted(v.store.tag_parents().items())]


@completer
def complete_nested_parent(v: View, incomplete):
    """The tags that the tag CHILD is nested in."""
    return [(t, None) for t in sorted(v.store.tag_parents().get(v.argument("child"), ()))]


@completer
def complete_rule(v: View, incomplete):
    """The last term of a tag rule: a tag or a pseudo tag."""
    before = re.match(r"(?:.*[^\w:./@+*?-])?", incomplete, re.DOTALL)[0]
    terms = {t: _count(n) for t, n in sorted(v.store.tag_counts().items())}
    terms |= {f"from:{n}": "where it came from"
              for n in dict.fromkeys([color.LOCAL, *v.settings.endpoints, *v.store.origins()])}
    terms |= {"is:all-day": "all-day events", "is:repeating": "repeating events",
              "is:info": "events you don't attend"}
    return [(before + t, text) for t, text in terms.items()]


@completer
def complete_meta(v: View, incomplete):
    """Metadata keys in use, up to the "="."""
    return [(f"{r[0]}=", None) for r in v.store.db.execute(
        "SELECT DISTINCT key FROM meta WHERE key NOT LIKE 'timeless.%' ORDER BY key")]


@completer
def complete_event_meta(v: View, incomplete):
    """The metadata keys of the event, and their groups."""
    keys = v.event().meta
    groups = {k[:i] for k in keys for i, c in enumerate(k) if c == "."}
    return [(k, f"all of {k}.*" if k in groups else None) for k in sorted(groups | set(keys))]


# ---- fixed sets


@completer
def complete_tz(v: View, incomplete):
    return [(name, None) for name in sorted(available_timezones())]


@completer
def complete_color(v: View, incomplete):
    return sorted(color.NAMES.items())


@completer
def complete_weekdays(v: View, incomplete):
    """The last of a comma separated list of weekdays."""
    before = incomplete[:incomplete.rfind(",") + 1]
    given = before.lower().split(",")
    return [(before + d.lower(), None) for d in recur.DAYCODES if d.lower() not in given]


# ---- the config


@completer
def complete_template(v: View, incomplete):
    return [(name, None) for name in Renderer(v.settings.template_dirs,
                                              v.settings.templates).names()]


@completer
def complete_endpoint(v: View, incomplete):
    """Configured endpoints."""
    return [(name, cfg.get("type")) for name, cfg in v.settings.endpoints.items()]


def _endpoints_with(method: str):
    """Configured endpoints of a type that has its own method."""

    @completer
    def complete(v: View, incomplete):
        types = endpoint_types()
        return [(name, cfg["type"]) for name, cfg in v.settings.endpoints.items()
                if getattr(types.get(cfg.get("type"), Endpoint), method)
                is not getattr(Endpoint, method)]

    return complete


complete_authorizable = _endpoints_with("authorize")
complete_remote = _endpoints_with("remote_info")


@completer
def complete_held_endpoint(v: View, incomplete):
    """Endpoints the store holds anything of, configured or not."""
    names = [r[0] for r in v.store.db.execute(
        "SELECT endpoint FROM links UNION SELECT endpoint FROM endpoint_state "
        "UNION SELECT origin FROM events")]
    return [(n, v.settings.endpoints.get(n, {}).get("type", "not configured"))
            for n in names if n != color.LOCAL]


def _polls(v: View) -> dict[str, dict]:
    return {n: c for n, c in v.settings.endpoints.items() if c.get("type") == "when2meet"}


@completer
def complete_poll(v: View, incomplete):
    """The polls of configured endpoints."""
    return [(cfg["url"], name) for name, cfg in _polls(v).items() if "url" in cfg]


@completer
def complete_poll_name(v: View, incomplete):
    """Your name in the polls of configured endpoints."""
    return [(cfg["name"], name) for name, cfg in _polls(v).items() if "name" in cfg]


# ---- meet


@completer
def complete_scheduling(v: View, incomplete):
    """Ids of schedulings, and titles that are one word."""
    found = v.store.schedulings()
    titles = [s.title.lower() for s in found]
    return [(s.short, f"{s.first} {s.title}") for s in found] \
        + [(s.title, f"{s.first}") for s in found if titles.count(s.title.lower()) == 1]


@completer
def complete_person(v: View, incomplete):
    """The people of the scheduling."""
    sched = v.scheduling()
    zones = {s.name: s.tz for s in v.store.subjects(sched.uid)}
    return [(name, zones.get(name)) for name in schedule.names(v.store, sched)]


@completer
def complete_entry(v: View, incomplete):
    """The numbers of the scheduling's entries."""
    return [(str(e.seq), f"{e.subject}: {e.elements}")
            for e in v.store.entries(v.scheduling().uid)]


@completer
def complete_sched_day(v: View, incomplete):
    """The days of the scheduling."""
    sched = v.scheduling()
    days = [sched.first + timedelta(days=i)
            for i in range(min((sched.last - sched.first).days + 1, LIMIT))]
    return [(d.isoformat(), f"{d:%a}") for d in days]
