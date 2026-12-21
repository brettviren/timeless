"""The timeless command line interface.  No business logic lives here."""

import json
import sys
from dataclasses import asdict
from datetime import datetime
from functools import cached_property, wraps
from zoneinfo import ZoneInfo

import click

from . import attend, color, edit, query, rules, sync, term, when2meet
from .endpoints import indico
from .config import Settings, load_settings
from .endpoints import EndpointError, endpoint_types
from .meta import parse_assignments
from .render import Renderer, context
from .store import Store
from .timeparse import parse_when

CONTEXT = dict(help_option_names=["-h", "--help"], max_content_width=100)
ERRORS = (ValueError, LookupError, EndpointError, FileNotFoundError)


class App:
    """Lazily built resources shared by commands."""

    def __init__(self, settings: Settings, now: datetime):
        self.settings = settings
        self.now = now

    @cached_property
    def store(self) -> Store:
        return Store(self.settings.database)

    @cached_property
    def renderer(self) -> Renderer:
        return Renderer(self.settings.template_dirs, self.settings.templates)

    @cached_property
    def colors(self) -> dict[str, str]:
        return color.for_store(self.settings, self.store)

    @cached_property
    def display(self) -> term.Display:
        return term.detect(self.settings.display, tty=sys.stdout.isatty())

    @property
    def tz(self) -> str:
        return self.settings.timezone

    def render(self, template: str, item, skip=None) -> str:
        return self.renderer.render(template, context(item, self.tz, self.now, skip,
                                                      self.colors))

    def echo(self, template: str, item, indent: str = "", skip=None):
        """Print a rendering of item, unless it renders empty."""
        text = self.render(template, item, skip)
        if text.strip():
            click.echo(indent + text)

    def show(self, template: str, item, indent: str = "", skip=None):
        """Print a rendering of item in its color, after a swatch of it;
        only the first line is colored."""
        text = self.render(template, item, skip)
        if text.strip():
            click.echo(self.painted(text, item, indent), color=self.display.colored)

    def painted(self, text: str, item, indent: str = "") -> str:
        hex_ = context(item, self.tz, self.now, colors=self.colors)["color"]
        first, nl, rest = text.partition("\n")
        swatch = self.display.swatch(hex_)
        rest = "\n".join(indent + (" " * 2 if swatch else "") + ln if ln else ln
                         for ln in rest.split("\n")) if nl else ""
        return indent + swatch + self.display.paint(first, hex_) + nl + rest


class Group(click.Group):
    """A group that accepts command aliases and reports errors tidily."""

    aliases = {"today": "day", "rm": "remove", "edit": "change"}

    def get_command(self, ctx, name):
        return super().get_command(ctx, self.aliases.get(name, name))

    def invoke(self, ctx):
        try:
            return super().invoke(ctx)
        except KeyError as err:
            raise click.ClickException(str(err.args[0])) from err
        except ERRORS as err:
            raise click.ClickException(str(err)) from err


pass_app = click.make_pass_decorator(App)


@click.group(cls=Group, context_settings=CONTEXT)
@click.option("-c", "--config", type=click.Path(dir_okay=False),
              help="Config file [default: ~/.config/timeless/config.toml].")
@click.option("--db", type=click.Path(dir_okay=False), help="The sqlite3 database file.")
@click.option("--tz", help="Time zone for input and display (IANA name).")
@click.option("--color", "color_", type=click.Choice(["auto", "always", "never"]),
              help="Color event listings [default: auto, when output is a terminal].")
@click.option("--now", hidden=True, help="Pretend it is this date/time (for testing).")
@click.version_option(package_name="timeless")
@click.pass_context
def cli(ctx, config, db, tz, color_, now):
    """Manage calendar entries in a central store and sync them with
    other calendars.

    EVENT arguments may be given as a uid prefix (as shown in listings)
    or by (part of) the title.  Dates and times accept forms like
    "2026-12-21 14:00", "tomorrow 9am", "fri", "next mon 10:30", "+2d".
    """
    settings = load_settings(config, db, tz)
    if color_:
        settings.display["color"] = color_
    zone = ZoneInfo(settings.timezone)
    when = datetime.now(zone)
    if now:
        when = parse_when(now, when.replace(tzinfo=None))[0].replace(tzinfo=zone)
    ctx.obj = App(settings, when)


def event_options(changing: bool):
    """Options shared by add and change."""
    def decorate(func):
        opts = [
            click.option("-d", "--duration", help="Length like 1h, 90m, 1h30m, 2d."),
            click.option("-e", "--end", help="End date/time (instead of --duration)."),
            click.option("--all-day/--timed", default=None,
                         help="All-day event [default: when START has no time]."),
            click.option("--tz", "zone", help="The event's own time zone."),
            click.option("-r", "--repeat",
                         type=click.Choice(["daily", "weekly", "weekdays", "monthly",
                                            "yearly", "none"], case_sensitive=False),
                         help="Repeat the event."),
            click.option("--every", "interval", type=int,
                         help="Repeat every N days/weeks/... (with --repeat)."),
            click.option("--days", "byday",
                         help="Weekdays to repeat on, e.g. mo,th (with --repeat)."),
            click.option("--count", type=int, help="Stop after N occurrences."),
            click.option("--until", help="Stop repeating after this date."),
            click.option("--rrule", help="A raw RFC 5545 RRULE (expert)."),
            click.option("-l", "--location", help="Where it happens."),
            click.option("--description", help="Free text notes."),
            click.option("-T", "--tag", "tags", multiple=True,
                         help="Add a tag (repeatable)."),
            click.option("-z", "--zoom", help="Zoom meeting id or join URL."),
            click.option("-p", "--passcode", help="Zoom passcode."),
            click.option("-u", "--url", help="URL of an agenda or meeting page."),
            click.option("-i", "--indico", help="Indico event URL."),
            click.option("--indico-password", help="Password protecting the Indico event."),
            click.option("--color", "color_", metavar="COLOR",
                         help="Color as #rrggbb or a name"
                              + (' ("" for the source\'s color)' if changing else "") + "."),
            click.option("-m", "--meta", multiple=True, metavar="KEY=VALUE",
                         help="Set any metadata (repeatable)."),
        ]
        if changing:
            opts += [
                click.option("-t", "--title", help="New title."),
                click.option("-s", "--start", help="New start date/time."),
                click.option("--unset", multiple=True, metavar="KEY",
                             help="Remove metadata KEY (and KEY.*) (repeatable)."),
                click.option("--untag", multiple=True, metavar="TAG",
                             help="Remove a tag (repeatable)."),
            ]
        for opt in reversed(opts):
            func = opt(func)
        return func
    return decorate


def make_changes(opts: dict) -> edit.Changes:
    byday = opts.pop("byday", None)
    zone = opts.pop("zone", None)
    meta = parse_assignments(opts.pop("meta", ()))
    unset = list(opts.pop("unset", ()))
    tags = list(opts.pop("tags", ()))
    untag = list(opts.pop("untag", ()))
    opts["color"] = opts.pop("color_", None)
    return edit.Changes(**opts, tz=zone, meta=meta, unset=unset, tags=tags, untag=untag,
                        byday=byday.split(",") if byday else None)


@cli.command(no_args_is_help=True)
@click.argument("title")
@click.argument("start")
@event_options(changing=False)
@pass_app
def add(app, title, start, **opts):
    """Add an event called TITLE starting at START.

    \b
    Examples:
      timeless add "Dentist" "2027-01-05 15:00" -d 45m -l "Main St"
      timeless add "Group meeting" "tue 14:00" -r weekly -T work -z https://zoom.us/j/123?pwd=x
      timeless add "Vacation" 2027-02-01 -e 2027-02-05
    """
    event = edit.create(title, make_changes(dict(opts, start=start)), app.now, app.tz)
    app.store.save(event)
    click.echo(app.render("detail", query.next_of(event, app.now)))


@cli.command(no_args_is_help=True)
@click.argument("event")
@click.option("--on", "on", metavar="WHEN",
              help="Change only the occurrence of a repeating event on this date.")
@event_options(changing=True)
@pass_app
def change(app, event, on, **opts):
    """Change an EVENT.

    With --on, the one occurrence is split from the series and changed
    alone (e.g. a weekly meeting moved for one week).

    \b
    Examples:
      timeless change dentist -s "2027-01-06 10:00"
      timeless change "group meeting" -z 987654321 -p secret
      timeless change "group meeting" --on 2027-01-12 -s "2027-01-13 14:00"
    """
    target = app.store.resolve(event)
    changes = make_changes(opts)
    if on:
        if changes.repetition:
            raise click.UsageError("repetition options can not be used with --on")
        single = edit.detach(target, on, app.now)
        edit.apply(single, changes, app.now)
        app.store.save(target)
        target = single
    else:
        edit.apply(target, changes, app.now)
    app.store.save(target)
    click.echo(app.render("detail", query.next_of(target, app.now)))


@cli.command(no_args_is_help=True)
@click.argument("event")
@click.argument("when", nargs=-1)
@click.option("-f", "--from", "from_", metavar="WHEN",
              help="End the series: cancel this and all later occurrences.")
@click.option("--undo", is_flag=True, help="Restore the given cancelled occurrences.")
@pass_app
def cancel(app, event, when, from_, undo):
    """Cancel occurrences of a repeating EVENT.

    WHEN is a date (or date and time if several occur that day).  To
    delete an event entirely use "remove".

    \b
    Examples:
      timeless cancel "group meeting" 2026-12-29 2027-01-05
      timeless cancel "group meeting" --from 2027-06-01
    """
    target = app.store.resolve(event)
    if not when and not from_:
        raise click.UsageError("give occurrence dates and/or --from")
    if from_ and undo:
        raise click.UsageError("--from can not be undone; use change --until")
    for dt in edit.cancel(target, list(when), app.now, undo=undo):
        click.echo(f"{'restored' if undo else 'cancelled'} {target.title!r} at {dt:%a %Y-%m-%d %H:%M}")
    if from_:
        dt = edit.end_series(target, from_, app.now)
        click.echo(f"ended {target.title!r} before {dt:%a %Y-%m-%d %H:%M}")
    app.store.save(target)


@cli.command(no_args_is_help=True)
@click.argument("events", nargs=-1, required=True)
@pass_app
def remove(app, events):
    """Remove EVENTS entirely (all occurrences).

    Removed events can be brought back with "admin restore".
    """
    for ref in events:
        target = app.store.resolve(ref)
        app.store.delete(target.uid)
        click.echo(f"removed {target.short} {target.title!r}")


# ---- attend


@cli.command("attend", no_args_is_help=True)
@click.argument("event")
@click.argument("status", required=False,
                type=click.Choice(attend.STATUSES, case_sensitive=False))
@click.option("-i", "--importance", type=click.IntRange(0, 9),
              help=f"How much it matters, 0-9 [default: {attend.DEFAULT_IMPORTANCE}].")
@click.option("--on", "on", multiple=True, metavar="WHEN",
              help="Only the occurrence of a repeating event on this date (repeatable).")
@click.option("--clear", is_flag=True,
              help="Forget the marker (with --on, the occurrence's override; "
                   "without, the series marker and all overrides).")
@pass_app
def attend_cmd(app, event, status, importance, on, clear):
    """Say whether you attend EVENT and how important it is.

    STATUS is "yes" (you will be there; the default for every event) or
    "no" (it is in the calendar for information only).  When meetings you
    attend overlap, the less important one is shown as skipped.  "poll
    fill --skip-below N" treats you as free during meetings of importance
    below N.  With neither STATUS nor --importance, show the markers.

    \b
    Examples:
      timeless attend "seminar" no
      timeless attend "group meeting" -i 8
      timeless attend "group meeting" --on 2027-01-12 -i 2
      timeless attend "group meeting" --on 2027-01-19 no
    """
    target = app.store.resolve(event)
    rids = [edit.find_occurrence(target, when, app.now).recurrence_id for when in on] or [None]
    if clear:
        if status or importance is not None:
            raise click.UsageError("--clear takes neither STATUS nor --importance")
        for rid in rids:
            attend.clear(target, rid, everything=rid is None)
    elif status or importance is not None:
        for rid in rids:
            attend.mark(target, status and status.lower(), importance, rid)
    if clear or status or importance is not None:
        app.store.save(target)
    click.echo(f"{target.short} {target.title!r}: {attend.of_event(target)}")
    for key, marker in sorted(attend.overrides(target).items()):
        click.echo(f"  {key.split('.', 1)[1]}: {marker}")


# ---- show


@cli.group(cls=Group, context_settings=CONTEXT)
@click.option("-t", "--template", help="Format entries with this template.")
@click.option("-w", "--where", metavar="RULE",
              help='Only events matching a tag rule, e.g. "work and not travel".')
@click.pass_context
def show(ctx, template, where):
    """Show upcoming meetings, a day, a week or event details."""
    ctx.meta["template"] = template
    ctx.meta["where"] = where


def _events(app):
    return query.filtered(app.store, click.get_current_context().meta["where"])


def _template(default):
    return click.get_current_context().meta["template"] or default


def _show_days(app, occs, bounds):
    template = _template("oneline")
    for day, group in query.by_day(occs, app.tz, *bounds):
        shown = [(occ, skip, app.render(template, occ, skip))
                 for occ, skip in zip(group, attend.skipped(group))]
        shown = [s for s in shown if s[2].strip()]
        if shown:
            click.secho(f"{day:%a %Y-%m-%d}", bold=True)
            for occ, skip, text in shown:
                click.echo(app.painted(text, occ, "  "), color=app.display.colored)


@show.command("next")
@click.option("-n", "--count", default=1, show_default=True, help="How many.")
@pass_app
def show_next(app, count):
    """The next meeting(s), including one in progress."""
    occs = query.upcoming(_events(app), app.now, count)
    if not occs:
        click.echo("nothing upcoming")
    for occ in occs:
        app.show(_template("brief"), occ)


@show.command("day")
@click.argument("date", default="today")
@pass_app
def show_day(app, date):
    """Meetings on DATE [default: today].  Alias: today."""
    day, _ = parse_when(date, app.now.replace(tzinfo=None))
    occs = query.window(_events(app), *query.day_bounds(day.date(), app.tz))
    click.secho(f"{day:%a %Y-%m-%d}", bold=True)
    for occ, skip in zip(occs, attend.skipped(occs)):
        app.show(_template("oneline"), occ, "  ", skip)
    if not occs:
        click.echo("  nothing scheduled")


@show.command("week")
@click.argument("date", default="today")
@pass_app
def show_week(app, date):
    """Meetings in the week containing DATE [default: today]."""
    day, _ = parse_when(date, app.now.replace(tzinfo=None))
    bounds = query.week_bounds(day.date(), app.tz, app.settings.week_start)
    occs = query.window(_events(app), *bounds)
    _show_days(app, occs, bounds)
    if not occs:
        click.echo(f"nothing scheduled in week of {bounds[0]:%Y-%m-%d}")


@show.command("event", no_args_is_help=True)
@click.argument("events", nargs=-1, required=True)
@pass_app
def show_event(app, events):
    """Full details of EVENTS, showing the next occurrence of each."""
    for i, ref in enumerate(events):
        if i:
            click.echo()
        app.show(_template("detail"), query.next_of(app.store.resolve(ref), app.now))


@show.command("list")
@pass_app
def show_list(app):
    """All events (each repeating event listed once)."""
    for event in _events(app):
        text = app.render(_template("brief"), event) \
            + (f"  {{{context(event, app.tz)['repeats']}}}" if event.rrule else "")
        click.echo(app.painted(text, event), color=app.display.colored)


# ---- render


@cli.command(no_args_is_help=True)
@click.argument("template")
@click.argument("targets", nargs=-1)
@click.option("-n", "--count", default=1, show_default=True,
              help="How many upcoming meetings for the target 'next'.")
@click.option("-w", "--where", metavar="RULE", help="Only events matching a tag rule.")
@pass_app
def render(app, template, targets, count, where):
    """Apply a named TEMPLATE to meetings.

    TARGETS are: next (the default), today, tomorrow, week, a date, or
    EVENT references (giving their next occurrence).  Meetings for which
    the template gives nothing are skipped, so "next" means the next
    meeting the template applies to (e.g. the next one with a Zoom link).
    See "admin templates" for the available templates.

    \b
    Examples:
      timeless render zoom-url              # link for the next meeting
      timeless render invite "group meeting"
      xdg-open "$(timeless render join)"
    """
    occs = query.select(app.store, list(targets), app.now, app.tz, count=count,
                        where=where, week_start=app.settings.week_start,
                        keep=lambda occ: bool(app.render(template, occ).strip()))
    for occ in occs:
        app.echo(template, occ)


# ---- tag


@cli.group(cls=Group, context_settings=CONTEXT)
def tag():
    """Tag events and build a hierarchy of tags.

    Tags route events to endpoints and filter listings (see "show -w").
    A tag may itself be tagged: after "tag nest dune work", every event
    tagged dune also counts as tagged work.
    """


@tag.command("add", no_args_is_help=True)
@click.argument("event")
@click.argument("tags", nargs=-1, required=True)
@pass_app
def tag_add(app, event, tags):
    """Add TAGS to EVENT."""
    target = app.store.resolve(event)
    edit.apply(target, edit.Changes(tags=list(tags)), app.now)
    app.store.save(target)
    click.echo(f"{target.short} {target.title!r}: {' '.join(sorted(target.tags))}")


@tag.command("remove", no_args_is_help=True)
@click.argument("event")
@click.argument("tags", nargs=-1, required=True)
@pass_app
def tag_remove(app, event, tags):
    """Remove TAGS from EVENT."""
    target = app.store.resolve(event)
    edit.apply(target, edit.Changes(untag=list(tags)), app.now)
    app.store.save(target)
    click.echo(f"{target.short} {target.title!r}: {' '.join(sorted(target.tags))}")


@tag.command("nest", no_args_is_help=True)
@click.argument("child")
@click.argument("parents", nargs=-1, required=True)
@pass_app
def tag_nest(app, child, parents):
    """Tag the tag CHILD with PARENTS."""
    for parent in parents:
        app.store.nest_tag(child, parent)


@tag.command("unnest", no_args_is_help=True)
@click.argument("child")
@click.argument("parents", nargs=-1, required=True)
@pass_app
def tag_unnest(app, child, parents):
    """Remove PARENTS from the tag CHILD."""
    for parent in parents:
        app.store.unnest_tag(child, parent)


@tag.command("list")
@pass_app
def tag_list(app):
    """Show the tag hierarchy with event counts."""
    for line in rules.tree(app.store.tag_counts(), app.store.tag_parents()):
        click.echo(line)


@tag.command("check", no_args_is_help=True)
@click.argument("rule")
@pass_app
def tag_check(app, rule):
    """List the events matching a tag RULE.

    \b
    Examples:
      timeless tag check "work and not private"
      timeless tag check "from:gwork | proj-*"
    """
    for event in query.filtered(app.store, rule):
        click.echo(app.render("brief", event))


# ---- import


@cli.command("import", no_args_is_help=True)
@click.argument("urls", nargs=-1, required=True)
@click.option("-T", "--tag", "tags", multiple=True, help="Tag imported events (repeatable).")
@pass_app
def import_cmd(app, urls, tags):
    """Import events from URLS (Indico event pages).

    A configured indico endpoint for the same server supplies the API
    token needed for protected events.  Importing again updates the event.

    \b
    Example:
      timeless import https://indico.cern.ch/event/1234567/ -T dune
    """
    for url in urls:
        event = indico.import_url(url, app.settings, app.store, set(tags))
        click.echo(app.render("brief", event))


# ---- poll


@cli.group(cls=Group, context_settings=CONTEXT)
def poll():
    """Read when2meet polls and fill in your availability."""


@poll.command("show", no_args_is_help=True)
@click.argument("url")
@click.option("-n", "--count", default=5, show_default=True, help="How many best times.")
@pass_app
def poll_show(app, url, count):
    """Show who is in the poll at URL and the times most can make."""
    found = when2meet.fetch(url)
    zone = ZoneInfo(app.tz)
    click.secho(f"{found.title}  ({len(found.people)} people: "
                f"{', '.join(sorted(found.people.values()))})", bold=True)
    for span in when2meet.best(found)[:count]:
        start, end = span.start.astimezone(zone), span.end.astimezone(zone)
        click.echo(f"{start:%a %Y-%m-%d %H:%M}-{end:%H:%M}  {len(span.names)}: "
                   f"{', '.join(span.names)}")


@poll.command("fill", no_args_is_help=True)
@click.argument("url")
@click.option("--name", required=True, help="Your name in the poll.")
@click.option("--password", default="", help="Your poll password, if any.")
@click.option("--busy", default="true", show_default=True, metavar="RULE",
              help='Tag rule of events that make you unavailable, e.g. "not is:all-day".')
@click.option("-s", "--skip-below", type=click.IntRange(0, 9), default=0, show_default=True,
              help="Count as free during meetings of importance below this.")
@click.option("-n", "--dry-run", is_flag=True, help="Show availability without saving it.")
@pass_app
def poll_fill(app, url, name, password, busy, skip_below, dry_run):
    """Mark yourself available in the poll at URL whenever the store
    has no busy event.

    Events you don't attend (see "attend") never make you busy.  The
    preview shows "#" for busy, "." for free and "-" for free during a
    meeting you would skip (importance below --skip-below).
    """
    found = when2meet.fetch(url)
    states = when2meet.slot_states(found, query.filtered(app.store, busy), skip_below)
    free = [s != when2meet.BUSY for s in states]
    zone = ZoneInfo(app.tz)
    for day, slots in when2meet.by_day(found, states, zone):
        click.echo(f"{day:%a %Y-%m-%d}  {slots}")
    if dry_run:
        return
    when2meet.save(found, when2meet.login(found, name, password), free)
    click.echo(f"saved: available in {sum(free)} of {len(free)} slots")


# ---- tui


@cli.command()
@click.argument("date", default="today")
@click.option("-v", "--view", type=click.Choice(query.UNITS), default="week",
              show_default=True, help="The view to start in.")
@pass_app
def tui(app, date, view):
    """Browse, edit and sync the calendar interactively, starting at DATE.

    Views of a day, week or month, independent moves by day, week or
    month, full event details, forms to add and edit events, and sync
    with the configured endpoints.  Press ? inside for the keys.

    Needs the "tui" extra: uv tool install 'timeless[tui] @ git+...'.
    How much each view shows of an event comes from the templates
    tui-day, tui-week and tui-month (see "admin templates").
    """
    try:
        from .tui import run
    except ImportError as err:
        raise click.ClickException(f"the TUI needs the tui extra ({err})") from err
    day, _ = parse_when(date, app.now.replace(tzinfo=None))
    run(app.settings, day.date(), view)


# ---- sync


@cli.command("sync")
@click.argument("endpoints", nargs=-1)
@click.option("-n", "--dry-run", is_flag=True, help="Report what would change only.")
@click.option("--pull-only", is_flag=True, help="Only bring changes into the store.")
@click.option("--push-only", is_flag=True, help="Only send the store out.")
@pass_app
def sync_cmd(app, endpoints, dry_run, pull_only, push_only):
    """Synchronize the store with configured ENDPOINTS [default: all].

    Endpoints are configured in the [endpoints.NAME] tables of the config
    file.  See "admin endpoints".
    """
    if pull_only and push_only:
        raise click.UsageError("give at most one of --pull-only and --push-only")
    if not app.settings.endpoints:
        raise click.ClickException("no endpoints configured")
    reports = sync.run(app.store, app.settings, app.now, list(endpoints), dry_run=dry_run,
                       pull=not push_only, push=not pull_only)
    for rep in reports:
        click.echo(("(dry run) " if dry_run else "") + rep.summary())
        for note in rep.notes:
            click.echo(f"  {note}")


# ---- admin (expert and rarely used)


@cli.group(cls=Group, context_settings=CONTEXT)
def admin():
    """Expert and rarely needed commands."""


@admin.command()
@pass_app
def info(app):
    """Show configuration, database and counts."""
    s = app.settings
    store_info = app.store.info()
    click.echo(f"config:    {s.config_path or '(none)'}")
    click.echo(f"database:  {s.database}")
    click.echo(f"store id:  {store_info.get('store_id')}")
    click.echo(f"timezone:  {s.timezone}")
    click.echo(f"templates: {', '.join(str(d) for d in app.renderer.dirs)}")
    click.echo(f"events:    {len(app.store.events())} ({len(app.store.events(deleted=True))} removed)")
    click.echo(f"endpoints: {', '.join(s.endpoints) or '(none)'}")


@admin.command()
@click.argument("name", required=False)
@pass_app
def templates(app, name):
    """List templates, or print the source of template NAME."""
    if name:
        click.echo(app.renderer.source(name).rstrip("\n"))
        return
    for tname in app.renderer.names():
        click.echo(tname)


@admin.command()
@pass_app
def colors(app):
    """Show the color of each source of events and where it comes from:
    the config file, the source itself (remote) or an automatic choice."""
    for name, (hex_, how) in color.described(app.settings, app.store).items():
        click.echo(f"{app.display.swatch(hex_)}{app.display.paint(f'{name:16} {hex_}', hex_)}"
                   f"  {how}", color=app.display.colored)


@admin.command()
@pass_app
def endpoints(app):
    """List endpoint types and configured endpoints."""
    click.secho("types:", bold=True)
    for name, cls in sorted(endpoint_types().items()):
        dirs = "/".join(sorted(cls.directions))
        click.echo(f"  {name:12} {dirs:10} {cls.description}")
    click.secho("configured:", bold=True)
    for name, cfg in app.settings.endpoints.items():
        ep = sync.configured(app.settings, [name])[0]
        click.echo(f"  {name:12} type={cfg.get('type')} "
                   f"direction={'/'.join(sorted(ep.wanted))} push={ep.push_rule} "
                   f"redact={ep.redact_rule} tags={','.join(sorted(ep.tags)) or '-'}")


@admin.command(no_args_is_help=True)
@click.argument("endpoint")
@pass_app
def auth(app, endpoint):
    """Authorize access for ENDPOINT (e.g. Google sign-in in a browser)."""
    [ep] = sync.configured(app.settings, [endpoint])
    ep.authorize()
    click.echo(f"{endpoint}: authorized")


@admin.command(no_args_is_help=True)
@click.argument("endpoint")
@pass_app
def remote(app, endpoint):
    """Show what ENDPOINT can see remotely (e.g. Google calendar ids)."""
    [ep] = sync.configured(app.settings, [endpoint])
    for line in ep.remote_info():
        click.echo(line)


@admin.command(no_args_is_help=True)
@click.argument("endpoint")
@click.option("-n", "--dry-run", is_flag=True, help="Only show what would be forgotten.")
@click.option("-y", "--yes", is_flag=True, help="Don't ask for confirmation.")
@pass_app
def reset(app, endpoint, dry_run, yes):
    """Forget everything the database knows about ENDPOINT.

    WARNING: this PERMANENTLY DELETES from the database every event that
    came from ENDPOINT (shown as "from: ENDPOINT"), including any tags,
    metadata or other changes you made to them in timeless.  It also
    forgets which remote entries match which events and where the last
    sync left off.  Nothing on the remote side is touched.

    The next sync of ENDPOINT then starts afresh.  Its pull reads
    everything again: entries that timeless put there are recognized and
    keep their tags, and all other entries come in as new events.  Its
    push then adds every event its push rule selects that the pull didn't
    find there.

    Use it after pointing ENDPOINT at another account or calendar, or
    when its sync is confused.  Back up the database file first if in
    doubt.  Other endpoints are not affected, except that copies they
    hold of deleted events are removed by their next push if those
    events don't come back.
    """
    usage = app.store.endpoint_usage(endpoint)
    if not any(usage.values()):
        raise click.ClickException(f"the database holds nothing for endpoint {endpoint!r}")
    summary = (f"{endpoint}: {usage['events']} events from it, {usage['links']} links, "
               f"{usage['state']} sync state entries")
    if dry_run:
        click.echo(f"would forget {summary}")
        return
    if not yes:
        click.confirm(f"Permanently forget {summary}?", abort=True)
    app.store.forget_endpoint(endpoint)
    click.echo(f"forgot {summary}")


@admin.command(no_args_is_help=True)
@click.argument("events", nargs=-1, required=True)
@pass_app
def restore(app, events):
    """Bring back removed EVENTS."""
    for ref in events:
        target = app.store.resolve(ref, deleted=True)
        app.store.undelete(target.uid)
        click.echo(f"restored {target.short} {target.title!r}")


@admin.command()
@pass_app
def purge(app):
    """Permanently drop removed events."""
    click.echo(f"purged {app.store.purge()} events")


@admin.command()
@click.option("--deleted", is_flag=True, help="Dump removed events instead.")
@pass_app
def dump(app, deleted):
    """Dump events as JSON."""
    out = []
    for event in app.store.events(deleted=deleted):
        rec = asdict(event)
        rec["start"] = event.start.isoformat()
        rec["duration"] = int(event.duration.total_seconds())
        rec["exdates"] = sorted(d.isoformat() for d in event.exdates)
        out.append(rec)
    click.echo(json.dumps(out, indent=2))


def main():
    cli()
