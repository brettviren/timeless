"""An interactive terminal calendar (needs the "tui" extra).

Day, week and month views of the store, an event view, forms to create
and edit events, and sync with the configured endpoints.  This module is
presentation only: what to show comes from query, attend and the
tui-day, tui-week, tui-month and detail templates, and changes go
through form, edit and sync.
"""

import textwrap
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from rich import box
from rich.color import Color
from rich.console import Group
from rich.style import Style
from rich.table import Table
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, Footer, Header, Input, Label, Static, TextArea

from . import attend, color, edit, form, query, sync, term, textedit, timeline
from .config import Settings
from .model import Occurrence
from .render import Renderer, context
from .store import Store

HELP = """\
Views          d day   w week   m month   enter open (event, or day from month)
Move           ← → (h l) day   [ ] week   { } month   t today
Select         ↑ ↓ (k j) event in the day (week rows in the month view)
Timeline       v list or timeline (day and week)   J K scroll an hour
Events         n new   N new all-day (one or more days)   e edit   x remove
               E edit this occurrence only
Attendance     a attend or not   + = more important   - less important
               (of one occurrence of a repeating event)
Reschedule     alt ↑ ↓ the event earlier, later   shift ↑ ↓ its end earlier, later
               by a line of the timeline (15 min in the list); one occurrence
               of a repeating event moves on its own
Sync           c check for remote changes   p pull   u push   s sync
Other          r reload (changes made elsewhere)   ? help   q quit (escape goes back)

In the event view
               ↑ ↓ (k j) previous, next event on any day
               ← → (h l) the day before, after: the event nearest in time
               d w m the day, week or month with the event
               e E x as above, escape back to the calendar at that event

In forms       tab shift+tab (↓ ↑ ctrl+n ctrl+p) next, previous field
               ctrl+f ctrl+b alt+f alt+b ctrl+a ctrl+e move, ctrl+d alt+d ctrl+k
               ctrl+w alt+backspace delete   ctrl+s save   escape cancel

Colors         each source has one (admin colors), an event may have its own
Marks          ⓩ Zoom meeting   ▪ all day   ①-⑨ importance of what you attend
               italic: you don't attend
               struck through: skipped for a more important meeting

Keys can be changed under [keys] in config.toml by these ids, e.g.
    "calendar.later" = "alt+down,ctrl+down"
"""

INFO_STYLE, SKIP_STYLE = "italic dim", "dim strike"


def _style(skip) -> str:
    if skip is None:
        return ""
    return INFO_STYLE if skip.winner is None else SKIP_STYLE


# ---- small modal screens


class TextScreen(ModalScreen):
    """Read-only text: help, sync reports."""

    BINDINGS = [Binding("escape,q,enter", "dismiss", "Close", id="text.close")]
    DEFAULT_CSS = """
    TextScreen { align: center middle; }
    TextScreen > VerticalScroll { width: 90%; height: auto; max-height: 80%;
        border: round $accent; padding: 0 1; background: $surface; }
    """

    def __init__(self, title: str, text: str):
        super().__init__()
        self.title_text, self.body = title, text

    def compose(self) -> ComposeResult:
        with VerticalScroll() as box_:
            box_.border_title = self.title_text
            yield Static(Text(self.body))

    def action_dismiss(self):
        self.dismiss()


class ChoiceScreen(ModalScreen[str | None]):
    """A question with buttons; dismissed with the chosen button's id."""

    BINDINGS = [Binding("escape", "cancel", "Cancel", id="choice.cancel")]
    DEFAULT_CSS = """
    ChoiceScreen { align: center middle; }
    ChoiceScreen > Vertical { width: auto; height: auto; border: round $warning;
        padding: 1 2; background: $surface; }
    ChoiceScreen Horizontal { height: auto; margin-top: 1; }
    ChoiceScreen Button { margin-right: 1; }
    """

    def __init__(self, question: str, choices: list[tuple[str, str]]):
        super().__init__()
        self.question, self.choices = question, choices

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(self.question)
            with Horizontal():
                for key, label in self.choices:
                    yield Button(label, id=key, variant="error" if key != "keep" else "default")

    def on_button_pressed(self, event: Button.Pressed):
        self.dismiss(None if event.button.id == "keep" else event.button.id)

    def action_cancel(self):
        self.dismiss(None)


# Emacs-like editing keys shared by a form's one-line and multi-line
# fields: (id, keys, Input action, TextArea action)
EDITING = [
    ("edit.forward-char", "ctrl+f,right", "cursor_right", "cursor_right"),
    ("edit.backward-char", "ctrl+b,left", "cursor_left", "cursor_left"),
    ("edit.forward-word", "alt+f,ctrl+right", "forward_word", "forward_word"),
    ("edit.backward-word", "alt+b,ctrl+left", "backward_word", "backward_word"),
    ("edit.line-start", "ctrl+a,home", "home", "cursor_line_start"),
    ("edit.line-end", "ctrl+e,end", "end", "cursor_line_end"),
    ("edit.next-line", "ctrl+n,down", "app.focus_next", "cursor_down"),
    ("edit.previous-line", "ctrl+p,up", "app.focus_previous", "cursor_up"),
    ("edit.delete-char", "ctrl+d,delete", "delete_right", "delete_right"),
    ("edit.kill-word", "alt+d", "kill_word", "kill_word"),
    ("edit.backward-kill-word", "alt+backspace,ctrl+w", "backward_kill_word",
     "backward_kill_word"),
    ("edit.kill-line", "ctrl+k", "delete_right_all", "delete_to_end_of_line_or_delete_line"),
]


class FieldInput(Input):
    """A one-line form field; up and down go to the field before and after."""

    BINDINGS = [Binding(keys, action, ident.partition(".")[2].replace("-", " "),
                        show=False, id=ident)
                for ident, keys, action, _ in EDITING]

    def action_forward_word(self):
        self.cursor_position = textedit.forward_word(self.value, self.cursor_position)

    def action_backward_word(self):
        self.cursor_position = textedit.backward_word(self.value, self.cursor_position)

    def action_kill_word(self):
        self.delete(self.cursor_position, textedit.forward_word(self.value, self.cursor_position))

    def action_backward_kill_word(self):
        self.delete(textedit.backward_word(self.value, self.cursor_position), self.cursor_position)


class FieldText(TextArea):
    """A multi-line form field."""

    BINDINGS = [Binding(keys, action, ident.partition(".")[2].replace("-", " "),
                        show=False, id=ident)
                for ident, keys, _, action in EDITING]

    def _word(self, find) -> tuple[int, int]:
        """(row, column) where find (a textedit function) goes from the cursor."""
        doc = self.document
        return doc.get_location_from_index(
            find(self.text, doc.get_index_from_location(self.cursor_location)))

    def action_forward_word(self):
        self.move_cursor(self._word(textedit.forward_word))

    def action_backward_word(self):
        self.move_cursor(self._word(textedit.backward_word))

    def action_kill_word(self):
        self.delete(self.cursor_location, self._word(textedit.forward_word))

    def action_backward_kill_word(self):
        self.delete(self._word(textedit.backward_word), self.cursor_location)


class FormScreen(ModalScreen):
    """Edit the fields of form.FIELDS.  save(fields) returns an error
    message, or None when saved."""

    BINDINGS = [
        Binding("ctrl+s", "save", "Save", id="form.save"),
        Binding("escape", "cancel", "Cancel", id="form.cancel"),
        Binding("tab", "app.focus_next", "Next field", show=False, id="form.next"),
        Binding("shift+tab", "app.focus_previous", "Previous field", show=False,
                id="form.previous"),
    ]
    DEFAULT_CSS = """
    FormScreen { align: center middle; }
    FormScreen > VerticalScroll { width: 90%; max-width: 110; height: auto; max-height: 95%;
        border: round $accent; padding: 0 1; background: $surface; }
    FormScreen .row { height: auto; margin-top: 1; }
    FormScreen .row Label { width: 16; }
    FormScreen Input { border: none; height: 1; width: 1fr; padding: 0 1; background: $boost; }
    FormScreen Input:focus { border: none; background: $primary 30%; }
    FormScreen TextArea:focus { border: none; }
    FormScreen TextArea { height: 4; width: 1fr; border: none; background: $boost; }
    FormScreen #hint { color: $text-muted; height: 1; margin-top: 1; }
    FormScreen #error { color: $error; height: auto; }
    FormScreen .buttons { height: auto; margin-top: 1; }
    FormScreen Button { margin-right: 1; }
    """

    def __init__(self, title: str, fields: dict[str, str], save: Callable[[dict], str | None]):
        super().__init__()
        self.title_text, self.fields, self.save = title, fields, save

    def compose(self) -> ComposeResult:
        with VerticalScroll() as box_:
            box_.border_title = self.title_text
            for name, label in form.FIELDS:
                with Horizontal(classes="row"):
                    yield Label(label)
                    if name == "description":
                        yield FieldText(self.fields.get(name, ""), id=f"f-{name}")
                    else:
                        yield FieldInput(self.fields.get(name, ""), id=f"f-{name}",
                                    placeholder=form.HINTS.get(name, ""))
            yield Label("", id="hint")
            yield Label("", id="error")
            with Horizontal(classes="buttons"):
                yield Button("Save (ctrl+s)", id="save", variant="primary")
                yield Button("Cancel (esc)", id="cancel")

    def values(self) -> dict[str, str]:
        out = {}
        for name, _ in form.FIELDS:
            widget = self.query_one(f"#f-{name}")
            out[name] = widget.text if isinstance(widget, TextArea) else widget.value
        return out

    def on_mount(self):
        self.query_one("#f-title").focus()

    def on_descendant_focus(self, event):
        name = (event.widget.id or "").removeprefix("f-")
        self.query_one("#hint", Label).update(form.HINTS.get(name, ""))

    def on_input_submitted(self, _event):
        self.action_save()

    def on_button_pressed(self, event: Button.Pressed):
        if event.button.id == "save":
            self.action_save()
        else:
            self.action_cancel()

    def action_save(self):
        error = self.save(self.values())
        if error:
            self.query_one("#error", Label).update(error)
        else:
            self.dismiss(True)

    def action_cancel(self):
        self.dismiss(False)


# ---- event details


class EventScreen(Screen):
    """Full details of the selected occurrence, moving to others in time
    order (up, down) or to the nearest in time on other days (left,
    right).  The calendar follows, so going back shows where you got to."""

    BINDINGS = [
        Binding("escape,q", "app.pop_screen", "Back", id="event.back"),
        Binding("d", "app.calendar('day')", "Day", id="event.day"),
        Binding("w", "app.calendar('week')", "Week", id="event.week"),
        Binding("m", "app.calendar('month')", "Month", id="event.month"),
        Binding("up,k", "app.neighbor(False)", "Previous", show=False, id="event.previous"),
        Binding("down,j", "app.neighbor(True)", "Next", show=False, id="event.next"),
        Binding("left,h", "app.nearest(-1)", "Day before", show=False, id="event.day-before"),
        Binding("right,l", "app.nearest(1)", "Day after", show=False, id="event.day-after"),
        Binding("e", "app.edit(False)", "Edit", id="event.edit"),
        Binding("E", "app.edit(True)", "Edit occurrence", id="event.edit-occurrence"),
        Binding("x", "app.remove", "Remove", id="event.remove"),
        Binding("a", "app.attend", "Attend", id="event.attend"),
        Binding("plus,equals_sign", "app.importance(1)", "More important", show=False,
                id="event.more-important"),
        Binding("minus", "app.importance(-1)", "Less important", show=False,
                id="event.less-important"),
    ]
    DEFAULT_CSS = """
    EventScreen VerticalScroll { height: 1fr; }
    EventScreen #around { height: auto; padding: 0 1;
        border-top: solid $primary; }
    EventScreen #detail { padding: 0 1; }
    """

    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll():
            yield Static(id="detail")
        yield Static(id="around")
        yield Footer()

    def on_screen_resume(self):
        self.refresh_detail()

    def on_mount(self):
        self.refresh_detail()

    def refresh_detail(self):
        app = self.app
        occ = app.selected()
        if occ is None:
            detail = Text.assemble((f"{app.day:%A %Y-%m-%d}\n\n", "bold"),
                                   ("no events", "dim"))
        else:
            title, _, rest = app.render_occ("detail", occ).partition("\n")
            detail = Text.assemble(app.swatch(occ),
                                   (title, Style(color=app.fg(occ), bold=True)), "\n", rest)
        self.query_one("#detail", Static).update(detail)
        lines = []
        for arrow, forward in (("↑", False), ("↓", True)):
            near = app.neighbor_of(forward)
            label = f"{arrow} {'next' if forward else 'previous':8}  "
            lines.append(Text.assemble((label, "dim"), app.line("brief", near, False)
                                       if near else ("none", "dim")))
        lines.append(Text("← →  the day before / after, nearest in time", style="dim"))
        self.query_one("#around", Static).update(Group(*lines))


# ---- the calendar


class TimelessTUI(App):
    TITLE = "timeless"
    COMMAND_PALETTE_BINDING = "ctrl+backslash"   # ctrl+p is previous line in forms
    CSS = """
    #heading { padding: 0 1; background: $boost; text-style: bold; }
    #body { padding: 0 1; }
    """
    BINDINGS = [
        Binding("d", "view('day')", "Day", id="calendar.day"),
        Binding("w", "view('week')", "Week", id="calendar.week"),
        Binding("m", "view('month')", "Month", id="calendar.month"),
        Binding("left,h", "move('day', -1)", "-day", show=False, id="calendar.previous-day"),
        Binding("right,l", "move('day', 1)", "+day", show=False, id="calendar.next-day"),
        Binding("left_square_bracket", "move('week', -1)", "-week", show=False,
                id="calendar.previous-week"),
        Binding("right_square_bracket", "move('week', 1)", "+week", show=False,
                id="calendar.next-week"),
        Binding("left_curly_bracket", "move('month', -1)", "-month", show=False,
                id="calendar.previous-month"),
        Binding("right_curly_bracket", "move('month', 1)", "+month", show=False,
                id="calendar.next-month"),
        Binding("up,k", "select(-1)", "Previous", show=False, id="calendar.previous"),
        Binding("down,j", "select(1)", "Next", show=False, id="calendar.next"),
        Binding("t", "today", "Today", id="calendar.today"),
        Binding("enter", "open", "Open", id="calendar.open"),
        Binding("n", "new", "New", id="calendar.new"),
        Binding("N", "new(True)", "New all-day", show=False, id="calendar.new-days"),
        Binding("e", "edit(False)", "Edit", id="calendar.edit"),
        Binding("E", "edit(True)", "Edit occ.", show=False, id="calendar.edit-occurrence"),
        Binding("x", "remove", "Remove", show=False, id="calendar.remove"),
        Binding("a", "attend", "Attend", id="calendar.attend"),
        Binding("plus,equals_sign", "importance(1)", "More important", show=False,
                id="calendar.more-important"),
        Binding("minus", "importance(-1)", "Less important", show=False,
                id="calendar.less-important"),
        Binding("alt+up", "shift(-1, -1)", "Earlier", show=False, id="calendar.earlier"),
        Binding("alt+down", "shift(1, 1)", "Later", show=False, id="calendar.later"),
        Binding("shift+up", "shift(0, -1)", "End earlier", show=False,
                id="calendar.end-earlier"),
        Binding("shift+down", "shift(0, 1)", "End later", show=False, id="calendar.end-later"),
        Binding("c", "sync(True, False, True)", "Check", id="sync.check"),
        Binding("p", "sync(True, False, False)", "Pull", show=False, id="sync.pull"),
        Binding("u", "sync(False, True, False)", "Push", show=False, id="sync.push"),
        Binding("s", "sync(True, True, False)", "Sync", id="sync.sync"),
        Binding("r", "reload", "Reload", show=False, id="calendar.reload"),
        Binding("v", "toggle_layout", "List/Timeline", id="calendar.layout"),
        Binding("J", "scroll_window(1)", "Scroll later", show=False, id="calendar.scroll-later"),
        Binding("K", "scroll_window(-1)", "Scroll earlier", show=False,
                id="calendar.scroll-earlier"),
        Binding("question_mark", "help", "Help", id="help"),
        Binding("q", "quit", "Quit", id="quit"),
    ]

    def __init__(self, settings: Settings, day: date, view: str = "week",
                 clock: Callable[[], datetime] | None = None,
                 display: term.Display | None = None):
        super().__init__()
        self.settings = settings
        self.terminal = display or term.Display()
        self.source_colors: dict[str, str] = {}
        self.readable: dict[str, str] = {}   # event color -> text color on our background
        self.tz = settings.timezone
        self.zone = ZoneInfo(self.tz)
        self.clock = clock or (lambda: datetime.now(self.zone))
        self.store = Store(settings.database)
        self.renderer = Renderer(settings.template_dirs, settings.templates)
        self.view, self.day, self.sel = view, day, 0
        self.ref_time = time(9)  # time of day the event view keeps to across days
        self.timeline = False    # day and week as a timeline rather than a list
        self.window = timeline.DEFAULT_START
        self.fits = True         # whether the last timeline asked for fit
        self.scale = 15          # minutes a line of the last timeline
        self.days: list[date] = []
        self._events = None          # see events()
        self._span = None            # bounds of _found
        self._found: list[Occurrence] = []
        self.occs: list[list[Occurrence]] = []
        self.skips: dict = {}
        self.set_keymap(settings.keys)

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(id="heading")
        with VerticalScroll():
            yield Static(id="body")
        yield Footer()

    def on_mount(self):
        self.theme = "textual-dark" if self.terminal.dark else "textual-light"
        unknown = sorted(set(self.settings.keys) - {i for i, _, _ in key_bindings({})})
        if unknown:
            self.notify(f"unknown key binding ids in [keys]: {', '.join(unknown)}",
                        severity="warning")
        self.reload()

    CALENDAR_ONLY = {"view", "move", "select", "today", "open", "new", "toggle_layout",
                     "scroll_window", "shift"}

    def check_action(self, action: str, parameters) -> bool | None:
        """Keep calendar keys from acting behind other screens (but let
        those screens use app actions such as moving the focus)."""
        if isinstance(self.screen, ModalScreen):
            return action not in OWN_ACTIONS
        if isinstance(self.screen, EventScreen) and action in self.CALENDAR_ONLY:
            return False
        return True

    def on_resize(self, _event):
        if self.days:
            self.draw()

    # data

    def events(self):
        """The store's events, loaded once until something changes them."""
        if self._events is None:
            self._events = self.store.events()
            self.source_colors = color.for_store(self.settings, self.store)
        return self._events

    def reload(self, fresh: bool = False):
        """Show the view's days, reading the store again if fresh (after
        changes).  Occurrences are found for the whole month grid around
        the day, so that moving within it needs no new search."""
        if fresh:
            self._events, self._span = None, None
        week_start = self.settings.week_start
        grid = [d for row in query.month_grid(self.day, week_start) for d in row]
        if self.view == "day":
            self.days = [self.day]
        elif self.view == "week":
            self.days = query.week_days(self.day, week_start)
        else:
            self.days = grid
        lo, hi = query.span_bounds(self.days, self.tz)
        if self._span is None or lo < self._span[0] or hi > self._span[1]:
            self._span = query.span_bounds(grid, self.tz)
            found = query.window(self.events(), *self._span)
            self._found = found
            self.skips = {(o.event.uid, o.start): s
                          for o, s in zip(found, attend.skipped(found))}
        self.occs = query.per_day(self._found, self.tz, self.days)
        self.sel = max(0, min(self.sel, len(self.todays()) - 1))
        self.draw()

    def todays(self) -> list[Occurrence]:
        return self.occs[self.days.index(self.day)] if self.day in self.days else []

    def selected(self) -> Occurrence | None:
        todays = self.todays()
        return todays[self.sel] if 0 <= self.sel < len(todays) else None

    def skip_of(self, occ: Occurrence):
        return self.skips.get((occ.event.uid, occ.start))

    def render_occ(self, template: str, occ: Occurrence, day: date | None = None) -> str:
        """The occurrence through a template, as shown on day."""
        return self.renderer.render(template, context(occ, self.tz, self.clock(),
                                                      self.skip_of(occ), self.source_colors,
                                                      day))

    # colors

    @property
    def background(self) -> color.RGB:
        """The background color text is drawn on (the theme's)."""
        try:
            return color.rgb(color.parse(self.get_css_variables()["background"]))
        except (KeyError, ValueError):
            return self.terminal.background

    def color_of(self, occ: Occurrence) -> str:
        return color.of(occ.event, self.source_colors)

    def fg(self, occ: Occurrence) -> str:
        """The occurrence's color, readable as text on the background."""
        hex_ = self.color_of(occ)
        if hex_ not in self.readable:
            self.readable[hex_] = color.readable(hex_, self.background)
        return self.readable[hex_]

    def swatch(self, occ: Occurrence) -> Text:
        """Two cells showing the occurrence's color: a kitty image or a dot."""
        hex_ = self.color_of(occ)
        if not self.terminal.kitty:
            return Text(term.SWATCH + " ", style=Style(color=self.fg(occ)))
        ident, send = self.terminal.image(hex_)
        if send and self._driver is not None:
            self._driver.write(send)
        return Text(term.placeholder(), style=Style(color=Color.from_rgb(
            ident >> 16 & 255, ident >> 8 & 255, ident & 255)))

    def watch_theme(self):
        self.readable = {}

    # drawing

    def draw(self):
        heading = {
            "day": f"Day  {self.day:%A %Y-%m-%d}",
            "week": f"Week  {self.days[0]:%a %Y-%m-%d} – {self.days[-1]:%a %Y-%m-%d}",
            "month": f"Month  {self.day:%B %Y}",
        }[self.view]
        draw = {"day": self.draw_day, "week": self.draw_week, "month": self.draw_month}
        self.fits = True
        self.query_one("#body", Static).update(draw[self.view]())
        if self.timeline and self.view != "month":
            heading += f"    [dim]{self.window_note}[/]" if self.fits \
                else "    [dim]list: too short for a timeline[/]"
        self.query_one("#heading", Static).update(f"{heading}    [dim]? for keys[/]")
        if isinstance(self.screen, EventScreen):
            self.screen.refresh_detail()

    def line(self, template: str, occ: Occurrence, selected: bool,
             swatch: bool = False, day: date | None = None) -> Text:
        """A rendering (as shown on day) in the occurrence's color, after a
        swatch if asked (left out of the selection's highlight, to keep
        its color)."""
        text = Text(self.render_occ(template, occ, day),
                    style=Style.parse(_style(self.skip_of(occ)) or "none")
                    + Style(color=self.fg(occ)))
        if selected:
            text.stylize("reverse")
        if not swatch:
            return text
        lead = self.swatch(occ)
        lines = text.split("\n")
        out = Text.assemble(lead, lines[0])
        for line in lines[1:]:
            out.append("\n" + " " * lead.cell_len)
            out.append_text(line)
        return out

    def draw_day(self):
        if self.timeline and (grid := self.draw_timeline("tui-day")) is not None:
            return grid
        todays = self.todays()
        if not todays:
            return Text("nothing scheduled  (n to add an event)", style="dim")
        lines = []
        for i, occ in enumerate(todays):
            lines.append(self.line("tui-day", occ, i == self.sel, swatch=True, day=self.day))
            lines.append(Text(""))
        return Group(*lines)

    def _day_header(self, day: date, fmt: str) -> Text:
        style = "bold reverse" if day == self.day else "bold"
        if day == self.clock().date():
            style += " underline"
        return Text(day.strftime(fmt), style=style)

    def draw_week(self):
        if self.timeline and (grid := self.draw_timeline("tui-week")) is not None:
            return grid
        table = Table(box=box.SIMPLE_HEAD, expand=True, padding=(0, 1))
        for day in self.days:
            table.add_column(self._day_header(day, "%a %d"), no_wrap=True,
                             overflow="ellipsis", ratio=1)
        cells = []
        for day, occs in zip(self.days, self.occs):
            lines = [self.line("tui-week", o, day == self.day and i == self.sel, day=day)
                     for i, o in enumerate(occs)]
            cells.append(Text("\n").join(lines) if lines else Text(""))
        table.add_row(*cells)
        return table

    def draw_timeline(self, template: str):
        """The days as columns of lines, one per scale minutes, each event a
        block as long as it lasts.  None if the window doesn't fit."""
        area = self.query_one(VerticalScroll).size
        height = area.height or self.size.height - 3
        width = (area.width or self.size.width) - 3
        week = len(self.days) > 1
        has_all_day = any(o.event.all_day for occs in self.occs for o in occs)
        reserved = 2 + has_all_day + 2 * week
        scale = timeline.scale_for(height - reserved)
        if scale is None:
            self.fits = False
            return None
        self.scale = scale
        days = [timeline.layout(occs, day, self.tz, scale, self.window)
                for day, occs in zip(self.days, self.occs)]
        end = self.window + timeline.HOURS * 60
        self.window_note = (f"{self.window // 60:02d}:00–{end // 60:02d}:00, "
                            f"{scale} min a line   J K scroll   v list")
        gutter, col = 8, (width - 8) // len(days)
        selected = self.selected()
        rows = []

        def row(label: Text | str, cells: list[Text]) -> Text:
            out = Text(label) if isinstance(label, str) else label
            out.truncate(gutter, pad=True)
            for cell in cells:
                cell.truncate(col, overflow="ellipsis", pad=True)
                out.append_text(cell)
            return out

        if week:
            rows.append(row("", [Text(" ") + self._day_header(d.day, "%a %d") for d in days]))
            rows.append(Text("─" * (gutter + col * len(days)), style="dim"))
        if has_all_day:
            rows.append(row(Text("all day", style="dim"),
                            [Text(" ") + self._all_day(d, selected) for d in days]))
        rows.append(row("", [Text(f" ↑ {d.before} earlier" if d.before else "", style="dim")
                             for d in days]))
        cells = [self._timeline_cells(d, col - 1, template, selected) for d in days]
        for line in range(days[0].lines):
            label = days[0].label(line)
            gut = Text(label, style="") if label.endswith(":00") \
                else Text("   " + label[2:], style="dim")
            rows.append(row(gut, [Text(" ") + c[line] for c in cells]))
        rows.append(row("", [Text(f" ↓ {d.after} later" if d.after else "", style="dim")
                             for d in days]))
        return Text("\n").join(rows)

    def _all_day(self, day: timeline.Day, selected: Occurrence | None) -> Text:
        """The day's all-day occurrences: the selected one or the first,
        and how many more."""
        if not day.all_day:
            return Text("")
        keys = [query.order(o) for o in day.all_day]
        chosen = selected is not None and query.order(selected) in keys \
            and day.day == self.day
        shown = selected if chosen else day.all_day[0]
        text = self.line("tui-week", shown, chosen, day=day.day)
        if len(day.all_day) > 1:
            text.append(f" +{len(day.all_day) - 1}", style="dim")
        return text

    def _timeline_cells(self, day: timeline.Day, width: int, template: str,
                        selected: Occurrence | None) -> list[Text]:
        """One Text of the given width per line of the day."""
        cells: dict[tuple[int, int], Text] = {}   # (line, lane) -> block text
        bg = self.background
        for n, block in enumerate(sorted(day.blocks, key=lambda b: (b.top, b.lane))):
            lane_width = max(1, width // block.lanes)
            occ = block.occ
            # a shade of the event's color, alternating so that neighbors part
            shade = color.tint(self.color_of(occ), bg, (0.3, 0.4)[n % 2])
            if selected is not None and query.order(occ) == query.order(selected):
                shade = self.fg(occ)
            style = Style.parse(_style(self.skip_of(occ)) or "none") \
                + Style(color=color.text_on(shade), bgcolor=shade)
            edge = Style(color=self.color_of(occ), bgcolor=shade)
            words = self.render_occ(template, occ).splitlines()
            if block.clipped_top:
                words[0] = "↑ " + words[0]
            content = [piece for line in words for piece in
                       (textwrap.wrap(line.strip(), lane_width - 1) or [""])]
            for i in range(block.height):
                text = Text.assemble(("▌", edge), (content[i] if i < len(content) else "",
                                                   style))
                text.truncate(lane_width, overflow="ellipsis", pad=True)
                text.stylize(style, 1)
                cells[block.top + i, block.lane] = text
        rule = color.to_hex(color.mix(bg, (128, 128, 128), 0.5))
        out = []
        for line in range(day.lines):
            fill = "┈" if day.label(line).endswith(":00") else " "
            lanes = day.lanes_at(line)
            text = Text()
            for lane in range(lanes):
                blank = Text(fill * max(1, width // lanes), style=rule)
                text.append_text(cells.get((line, lane), blank))
            out.append(text)
        return out

    def draw_month(self):
        rows = [self.days[i:i + 7] for i in range(0, len(self.days), 7)]
        # borders and heading take 3 lines, each row its lines plus a rule
        height = self.query_one(VerticalScroll).size.height or self.size.height - 3
        per_cell = max(1, (height - 3) // len(rows) - 2)
        table = Table(box=box.SQUARE, expand=True, show_lines=True, padding=(0, 1))
        for day in rows[0]:
            table.add_column(f"{day:%a}", no_wrap=True, overflow="ellipsis", ratio=1)
        for row in rows:
            cells = []
            for day in row:
                occs = self.occs[self.days.index(day)]
                head = self._day_header(day, "%d")
                if day.month != self.day.month:
                    head.stylize("dim")
                lines = [head]
                shown = occs if len(occs) <= per_cell else occs[:per_cell - 1]
                lines += [self.line("tui-month", o, False, day=day) for o in shown]
                if len(shown) < len(occs):
                    lines.append(Text(f"+{len(occs) - len(shown)} more", style="dim"))
                lines += [Text("")] * (per_cell + 1 - len(lines))
                cells.append(Text("\n").join(lines))
            table.add_row(*cells)
        return table

    # navigation

    def go(self, day: date, view: str | None = None):
        if day != self.day:
            self.sel = 0
        self.day = day
        self.view = view or self.view
        self.reload()

    def action_view(self, view: str):
        self.go(self.day, view)

    def action_move(self, unit: str, n: int):
        self.go(query.step(self.day, unit, n))

    def action_today(self):
        self.go(self.clock().date())

    def action_select(self, n: int):
        if self.view == "month":
            self.go(query.step(self.day, "week", n))
            return
        self.sel = max(0, min(self.sel + n, len(self.todays()) - 1))
        self.follow()
        self.draw()

    def follow(self):
        """Scroll the timeline window to the selected event."""
        if self.selected() is not None:
            self.window = timeline.follow(self.window, self.selected(), self.tz)

    def action_toggle_layout(self):
        self.timeline = not self.timeline
        self.follow()
        self.draw()

    def action_scroll_window(self, hours: int):
        if not self.timeline:
            return
        self.window = timeline.clamp_start(self.window + 60 * hours)
        self.draw()

    def action_open(self):
        if self.view == "month":
            self.go(self.day, "day")
        elif self.selected() is not None:
            self.ref_time = self.selected().start.astimezone(self.zone).time()
            self.push_screen(EventScreen())

    def show(self, occ: Occurrence | None, day: date):
        """Select occ, which is on day (or nothing there, if None)."""
        self.go(day)
        if occ is not None:
            self.ref_time = occ.start.astimezone(self.zone).time()
            keys = [query.order(o) for o in self.todays()]
            self.sel = keys.index(query.order(occ))
            self.follow()
        self.draw()

    def neighbor_of(self, forward: bool) -> Occurrence | None:
        """The occurrence after (or before) the selected one, or the
        selected day when it has none."""
        ref = self.selected() or datetime.combine(self.day, time(), self.zone)
        return query.neighbor(self.events(), ref, forward,
                              known=(self._found, *self._span))

    def action_calendar(self, view: str):
        """Leave the event view for a calendar view showing the event."""
        if isinstance(self.screen, EventScreen):
            self.pop_screen()
        self.go(self.day, view)

    def action_neighbor(self, forward: bool):
        occ = self.neighbor_of(forward)
        if occ is None:
            self.notify(f"no {'later' if forward else 'earlier'} events", severity="warning")
            return
        self.show(occ, occ.start.astimezone(self.zone).date())

    def action_nearest(self, n: int):
        day = query.step(self.day, "day", n)
        self.go(day)
        self.show(query.nearest(self.todays(), day, self.tz, self.ref_time), day)

    def action_reload(self):
        self.reload(fresh=True)

    def action_help(self):
        ids = "\n".join(f"    {ident:28} {keys:24} {what}"
                        for ident, keys, what in key_bindings(self._keymap))
        self.push_screen(TextScreen("keys", f"{HELP}\n{ids}"))

    # editing

    def _saver(self, event, before, on=None):
        def save(after):
            try:
                saved = form.save(self.store, event, before, after, self.clock(), self.tz, on)
            except (ValueError, KeyError, LookupError) as err:
                self.reload(fresh=True)  # drop half-applied changes to the loaded event
                return str(err.args[0]) if err.args else str(err)
            self.show_saved(saved)
            return None
        return save

    def show_saved(self, saved):
        """Read the store again and select an event just saved."""
        start = saved.start.replace(tzinfo=saved.zone).astimezone(self.zone)
        self.day = start.date()
        self.reload(fresh=True)
        for i, occ in enumerate(self.todays()):
            if occ.event.uid == saved.uid:
                self.sel = i
        self.follow()
        self.draw()

    def action_shift(self, start: int, end: int):
        """Move the selected event's start and end by steps: a line of the
        timeline, or 15 minutes.  A repeating event moves one occurrence."""
        occ = self.selected()
        if self.view == "month" or occ is None:
            return
        step = timedelta(minutes=self.scale if self.timeline and self.fits else 15)
        event = self.store.get(occ.event.uid)
        on = occ.recurrence_id if event.rrule else None
        try:
            moved = edit.shift(event, start * step, end * step, self.clock(), on)
        except ValueError as err:
            self.notify(str(err), severity="warning")
            return
        if on is not None:
            self.store.save(event)
        self.show_saved(self.store.save(moved))

    def action_new(self, all_day: bool = False):
        hour = self.clock().hour + 1 if self.day == self.clock().date() else 9
        start = datetime.combine(self.day, time(min(hour, 23)))
        fields = form.blank(start, all_day)
        title = "new all-day event" if all_day else "new event"
        self.push_screen(FormScreen(title, fields, self._saver(None, fields)))

    def _attendance(self, change: Callable[[Occurrence], attend.Attendance]):
        """Change the selected occurrence's attendance and save its event."""
        occ = self.selected()
        if occ is None:
            self.notify("no event selected", severity="warning")
            return
        att = change(occ)
        self.store.save(occ.event)
        self.reload(fresh=True)
        what = "attending" if att.attending else "not attending"
        self.notify(f"{occ.event.title}: {what}, importance {att.importance}", timeout=2)

    def action_attend(self):
        self._attendance(attend.toggle)

    def action_importance(self, step: int):
        self._attendance(lambda occ: attend.adjust(occ, step))

    def action_edit(self, occurrence: bool):
        occ = self.selected()
        if occ is None:
            self.notify("no event selected", severity="warning")
            return
        event = self.store.get(occ.event.uid)
        if occurrence and event.rrule:
            fields = form.values(event, occ.recurrence_id)
            title = f"edit {event.title!r} on {occ.recurrence_id:%a %Y-%m-%d} only"
            save = self._saver(event, fields, occ.recurrence_id)
        else:
            fields = form.values(event)
            title = f"edit {event.title!r}" + (" (whole series)" if event.rrule else "")
            save = self._saver(event, fields)
        self.push_screen(FormScreen(title, fields, save))

    def action_remove(self):
        occ = self.selected()
        if occ is None:
            self.notify("no event selected", severity="warning")
            return
        event = occ.event
        choices = [("series", "Whole series"), ("one", "This occurrence")] if event.rrule \
            else [("series", "Remove")]
        choices.append(("keep", "Keep"))

        def done(choice):
            if choice == "series":
                self.store.delete(event.uid)
            elif choice == "one":
                edit.cancel(event, [f"{occ.recurrence_id:%Y-%m-%d %H:%M}"], self.clock())
                self.store.save(event)
            if choice:
                self.notify(f"removed {event.title!r}" + (" on that day" if choice == "one" else ""))
                if isinstance(self.screen, EventScreen):
                    self.pop_screen()
                self.reload(fresh=True)

        self.push_screen(ChoiceScreen(f"Remove {event.title!r}?", choices), done)

    # sync

    def action_sync(self, pull: bool, push: bool, dry_run: bool):
        if not self.settings.endpoints:
            self.notify("no endpoints configured", severity="error")
            return
        what = "checking" if dry_run else "pulling" if not push else "pushing" if not pull \
            else "syncing"
        self.notify(f"{what} {', '.join(self.settings.endpoints)} …")
        self.run_sync(pull, push, dry_run)

    @work(thread=True, exclusive=True, group="sync")
    def run_sync(self, pull: bool, push: bool, dry_run: bool):
        lines = []
        try:
            with Store(self.settings.database) as store:
                reports = sync.run(store, self.settings, self.clock(), dry_run=dry_run,
                                   pull=pull, push=push)
            for rep in reports:
                lines.append(("(dry run) " if dry_run else "") + rep.summary())
                lines += [f"  {note}" for note in rep.notes]
        except Exception as err:  # any failure is reported, not fatal to the UI
            lines.append(f"error: {err}")
        self.call_from_thread(self.sync_done, "check" if dry_run else "sync", lines)

    def sync_done(self, title: str, lines: list[str]):
        self.reload(fresh=True)
        self.push_screen(TextScreen(title, "\n".join(lines) or "nothing to do"))

    def on_unmount(self):
        self.store.close()


OWN_ACTIONS = {b.action.partition("(")[0] for b in TimelessTUI.BINDINGS}
KEYED = [TimelessTUI, EventScreen, FormScreen, FieldInput, TextScreen, ChoiceScreen]


def key_bindings(keymap: dict[str, str]) -> list[tuple[str, str, str]]:
    """(id, keys, description) of every binding that can be changed, with
    keys from keymap where it has them."""
    return [(b.id, keymap.get(b.id, b.key), b.description)
            for cls in KEYED for b in cls.BINDINGS if b.id]


def run(settings: Settings, day: date, view: str = "week"):
    # ask the terminal about itself before the app takes it over
    display = term.detect(settings.display)
    TimelessTUI(settings, day, view, display=display).run()
