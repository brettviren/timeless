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
from rich.padding import Padding
from rich.style import Style
from rich.table import Table
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.geometry import Region
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, Footer, Header, Input, Label, Static, TextArea
from textual.widgets._header import HeaderClockSpace, HeaderIcon, HeaderTitle

from . import attend, color, edit, form, meetform, query, schedule, sync, term, textedit, timeline
from .config import Settings
from .model import Occurrence
from .render import Renderer, context
from .store import Store
from .timeparse import format_duration

HELP = """\
Views          d day   w week   m month   enter open (event, or day from month)
Move           ← → (h l) day   [ ] week   { } month   t today
Select         ↑ ↓ (k j) event in the day (week rows in the month view)
Timeline       v list or timeline (day and week, 15 min a line)
               J K (or the mouse wheel) scroll an hour
Events         n new   N new all-day (one or more days)   e edit   x remove
               E edit this occurrence only
Attendance     a attend or not   + = more important   - less important
               (of one occurrence of a repeating event)
Reschedule     alt ↑ ↓ the event earlier, later   shift ↑ ↓ its end earlier, later
               by a line of the timeline (15 min in the list); one occurrence
               of a repeating event moves on its own
Sync           c check for remote changes   p pull   u push   s sync
Mouse          click an event to open it, a day to go to it
               drag an event to another day (list, month) or time (timeline)
Meet           M find a time to meet: schedulings from what people say
Other          r reload (changes made elsewhere)   ? help   q quit (escape goes back)

In the event view
               ↑ ↓ (k j) previous, next event on any day
               ← → (h l) the day before, after: the event nearest in time
               d w m the day, week or month with the event
               e E x as above, escape back to the calendar at that event

In forms       tab shift+tab (↓ ↑ ctrl+n ctrl+p) next, previous field
               ctrl+f ctrl+b alt+f alt+b ctrl+a ctrl+e move, ctrl+d alt+d ctrl+k
               ctrl+w alt+backspace delete   ctrl+s save   escape cancel
Dialogs        arrows or tab choose a button, enter presses it

Colors         each source has one (admin colors), an event may have its own
Marks          ⓩ Zoom meeting   ▪ all day   ①-⑨ importance of what you attend
               italic: you don't attend
               struck through: skipped for a more important meeting

Keys can be changed under [keys] in config.toml by these ids, e.g.
    "calendar.later" = "alt+down,ctrl+down"
"""

INFO_STYLE, SKIP_STYLE = "italic dim", "dim strike"


def _at(day: date, minute: int | None = None) -> Style:
    """Style marking text as showing day (at minute of the day), for the mouse."""
    meta = {"day": day.toordinal()}
    if minute is not None:
        meta["minute"] = minute
    return Style.from_meta(meta)


def _style(skip) -> str:
    if skip is None:
        return ""
    return INFO_STYLE if skip.winner is None else SKIP_STYLE


# ---- the header


CLOCK_FORMAT = "%a %Y-%m-%d %H:%M"


class Clock(HeaderClockSpace):
    """The app's date and time, to the minute, at the header's right."""

    DEFAULT_CSS = """
    Clock { width: 22; background: $foreground-darken-1 5%; color: $foreground;
            text-opacity: 85%; content-align: center middle; }
    """

    def on_mount(self):
        self.set_interval(5, self.refresh, name="update clock")

    def render(self):
        return Text(self.app.clock().strftime(CLOCK_FORMAT))


class ClockHeader(Header):
    """Textual's header with the app's clock (which tests can set)."""

    def compose(self) -> ComposeResult:
        yield HeaderIcon().data_bind(Header.icon)
        yield HeaderTitle()
        yield Clock()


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

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", id="choice.cancel"),
        Binding("right,down", "app.focus_next", "Next choice", show=False, id="choice.next"),
        Binding("left,up", "app.focus_previous", "Previous choice", show=False,
                id="choice.previous"),
    ]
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
    """Edit fields (by default an event's, form.FIELDS: (name, label)
    pairs, with hints and those of several lines).  save(fields) returns
    an error message, or None when saved."""

    BINDINGS = [
        Binding("ctrl+s", "save", "Save", id="form.save"),
        Binding("escape", "cancel", "Cancel", id="form.cancel"),
        Binding("tab", "app.focus_next", "Next field", show=False, id="form.next"),
        Binding("shift+tab", "app.focus_previous", "Previous field", show=False,
                id="form.previous"),
        Binding("right,down", "app.focus_next", "Next button", show=False,
                id="form.next-button"),
        Binding("left,up", "app.focus_previous", "Previous button", show=False,
                id="form.previous-button"),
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

    def __init__(self, title: str, fields: dict[str, str], save: Callable[[dict], str | None],
                 spec: list[tuple[str, str]] | None = None, hints: dict[str, str] | None = None,
                 multiline: set[str] | frozenset = frozenset({"description"})):
        super().__init__()
        self.title_text, self.fields, self.save = title, fields, save
        self.spec = spec or form.FIELDS
        self.hints = form.HINTS if hints is None else hints
        self.multiline = multiline

    def compose(self) -> ComposeResult:
        with VerticalScroll() as box_:
            box_.border_title = self.title_text
            for name, label in self.spec:
                with Horizontal(classes="row"):
                    yield Label(label)
                    if name in self.multiline:
                        yield FieldText(self.fields.get(name, ""), id=f"f-{name}")
                    else:
                        yield FieldInput(self.fields.get(name, ""), id=f"f-{name}",
                                         placeholder=self.hints.get(name, ""))
            yield Label("", id="hint")
            yield Label("", id="error")
            with Horizontal(classes="buttons"):
                yield Button("Save (ctrl+s)", id="save", variant="primary")
                yield Button("Cancel (esc)", id="cancel")

    def values(self) -> dict[str, str]:
        out = {}
        for name, _ in self.spec:
            widget = self.query_one(f"#f-{name}")
            out[name] = widget.text if isinstance(widget, TextArea) else widget.value
        return out

    def on_mount(self):
        self.query_one(f"#f-{self.spec[0][0]}").focus()

    def on_descendant_focus(self, event):
        name = (event.widget.id or "").removeprefix("f-")
        self.query_one("#hint", Label).update(self.hints.get(name, ""))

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
        yield ClockHeader()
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


# ---- finding a time to meet

MEET_HELP = """\
A scheduling looks for a time to meet between two dates, within its
bounds.  Each slot shows how many can make it ("3+1/4": three, one maybe,
of four), green when everyone can, yellow when nobody is busy.  In the
day view, each person: ✓ free  ~ maybe  ✗ busy  ? unknown.

You take part from your calendar: events you attend make you busy when
at least as important as the scheduling, else maybe; it follows changes.

Views          d day   w week   m month
Move           ← → (h l) day   [ ] week   { } month   ↑ ↓ (k j) slot
Calendar       o your events in the slots, or not
What they say  n add (paste text, or constraints)   L list, edit, drop
Scheduling     b change its dates, bounds, length, importance
Book           enter make an event at the selected slot (month: open the day)
Back           escape
"""

SCHEDULINGS_HELP = """\
Schedulings: finding a time to meet from what people say.

    ↑ ↓ (k j) select   enter open   n new   e edit   x remove   escape back
"""

GRADES = {"all": "#2e9d4a", "open": "#d8a20a"}   # see schedule.grade
STATE_STYLES = {schedule.FREE: "bold green", schedule.MAYBE: "yellow",
                schedule.BUSY: "bold red", None: "dim"}


def _scheduling_form(app, title: str, fields: dict[str, str], sched) -> "FormScreen":
    def save(after):
        try:
            meetform.save_scheduling(app.store, sched, after, app.clock())
        except (ValueError, LookupError) as err:
            return str(err)
        return None
    return FormScreen(title, fields, save, meetform.SCHEDULING_FIELDS, meetform.SCHEDULING_HINTS,
                      meetform.MULTILINE)


class EntryFormScreen(FormScreen):
    """What someone said: pasted text, read into constraints with ctrl+r
    (or when saved without constraints)."""

    BINDINGS = [Binding("ctrl+r", "read", "Read text", id="entry.read")]

    def __init__(self, title: str, fields: dict[str, str], save, read):
        super().__init__(title, fields, save, meetform.ENTRY_FIELDS, meetform.ENTRY_HINTS,
                         meetform.MULTILINE)
        self.read = read

    def action_read(self):
        try:
            elements, tz, notes = self.read(self.values())
        except (ValueError, LookupError) as err:
            self.query_one("#error", Label).update(str(err))
            return
        self.query_one("#f-elements", TextArea).load_text(elements)
        if tz and not self.query_one("#f-tz", Input).value.strip():
            self.query_one("#f-tz", Input).value = tz
        self.query_one("#error", Label).update("\n".join(notes))


def _entry_form(app, sched, entry, fields) -> EntryFormScreen:
    yours = app.tz

    def save(after):
        try:
            _, notes = meetform.save_entry(app.store, sched, entry, after, app.clock(), yours)
        except (ValueError, LookupError) as err:
            return str(err)
        if notes:
            app.notify("\n".join(notes), timeout=6)
        return None

    def read(now):
        return meetform.read_fields(app.store, sched, now, app.clock(), yours)

    what = f"#{entry.seq} {entry.subject}" if entry else "what someone said"
    return EntryFormScreen(f"{sched.title}: {what}", fields, save, read)


class Picker(Screen):
    """A list of items, one selected, drawn by line(item, selected)."""

    DEFAULT_CSS = """
    Picker #heading { padding: 0 1; background: $boost; text-style: bold; }
    Picker #items { padding: 0 1; }
    """

    def __init__(self):
        super().__init__()
        self.items: list = []
        self.sel = 0

    def compose(self) -> ComposeResult:
        yield ClockHeader()
        yield Static(id="heading")
        with VerticalScroll(can_focus=False):
            yield Static(id="items")
        yield Footer()

    def on_screen_resume(self):
        self.reload()

    def on_mount(self):
        self.reload()

    def reload(self):
        self.items = self.load()
        self.sel = max(0, min(self.sel, len(self.items) - 1))
        lines = [self.line(item, i == self.sel) for i, item in enumerate(self.items)]
        self.query_one("#items", Static).update(Group(*lines) if lines else Text(self.empty,
                                                                                  style="dim"))

    def selected(self):
        return self.items[self.sel] if 0 <= self.sel < len(self.items) else None

    def action_select(self, n: int):
        self.sel = max(0, min(self.sel + n, len(self.items) - 1))
        self.reload()


class SchedulingsScreen(Picker):
    """The schedulings, to open one, add, change or remove them."""

    BINDINGS = [
        Binding("escape,q", "app.pop_screen", "Back", id="meets.back"),
        Binding("up,k", "select(-1)", "Previous", show=False, id="meets.previous"),
        Binding("down,j", "select(1)", "Next", show=False, id="meets.next"),
        Binding("enter", "open", "Open", id="meets.open"),
        Binding("n", "new", "New", id="meets.new"),
        Binding("e", "edit", "Edit", id="meets.edit"),
        Binding("x", "remove", "Remove", id="meets.remove"),
        Binding("question_mark", "help", "Help", id="meets.help"),
    ]
    empty = "no schedulings yet  (n to start one)"

    def load(self):
        self.query_one("#heading", Static).update("Finding a time to meet    [dim]? for keys[/]")
        return self.app.store.schedulings()

    def line(self, sched, selected: bool) -> Text:
        result = schedule.load(self.app.store, sched, self.app.events())
        top = schedule.best(result, 1)
        best = (f"best {top[0].start:%a %d %H:%M} {len(top[0].free)}/{len(result.people)} free"
                if top else "no time within its bounds")
        text = Text.assemble((sched.title, "bold"),
                             f"  {sched.first:%a %Y-%m-%d} – {sched.last:%a %Y-%m-%d}\n",
                             (f"  {', '.join(result.people) or 'nobody yet'}   {best}\n", "dim"))
        if selected:
            text.stylize("reverse", 0, len(text) - 1)
        return text

    def action_open(self):
        if self.selected() is not None:
            self.app.push_screen(MeetScreen(self.selected()))

    def action_new(self):
        today = self.app.clock().date()
        fields = meetform.blank_scheduling(today + timedelta(days=1), today + timedelta(days=7),
                                           self.app.tz)

        def done(saved):
            if saved:
                self.reload()
                self.sel = len(self.items) - 1
                newest = max(self.items, key=lambda s: s.created)
                self.sel = self.items.index(newest)
                self.action_open()
        self.app.push_screen(_scheduling_form(self.app, "new scheduling", fields, None), done)

    def action_edit(self):
        sched = self.selected()
        if sched is not None:
            self.app.push_screen(_scheduling_form(self.app, f"edit {sched.title!r}",
                                                  meetform.scheduling_values(sched), sched),
                                 lambda _: self.reload())

    def action_remove(self):
        sched = self.selected()
        if sched is None:
            return

        def done(choice):
            if choice:
                self.app.store.delete_scheduling(sched.uid)
                self.reload()
        self.app.push_screen(ChoiceScreen(f"Remove {sched.title!r}?",
                                          [("remove", "Remove"), ("keep", "Keep")]), done)

    def action_help(self):
        self.app.push_screen(TextScreen("keys", SCHEDULINGS_HELP))


class EntriesScreen(Picker):
    """What people said in a scheduling, in the order it applies."""

    BINDINGS = [
        Binding("escape,q", "app.pop_screen", "Back", id="entries.back"),
        Binding("up,k", "select(-1)", "Previous", show=False, id="entries.previous"),
        Binding("down,j", "select(1)", "Next", show=False, id="entries.next"),
        Binding("n", "new", "Add", id="entries.new"),
        Binding("e,enter", "edit", "Edit", id="entries.edit"),
        Binding("x", "drop", "Drop", id="entries.drop"),
    ]
    empty = "nothing said yet  (n to add what someone wrote)"

    def __init__(self, sched):
        super().__init__()
        self.sched = sched

    def load(self):
        sched = self.sched
        mine = (f"{sched.me}: from your calendar (busy for importance {sched.importance}+, "
                f"else maybe)" if sched.me else "you are left out")
        self.query_one("#heading", Static).update(
            f"{sched.title}: what people said, later over earlier    [dim]{mine}[/]")
        return self.app.store.entries(sched.uid)

    def line(self, entry, selected: bool) -> Text:
        zone = f"  {entry.tz}" if entry.tz else ""
        written = f"  written {entry.written:%a %Y-%m-%d}" if entry.written else ""
        text = Text.assemble((f"#{entry.seq} {entry.subject}", "bold"), (zone + written, "dim"))
        for el in entry.elements.splitlines():
            state = el.split()[0] if el.split() else None
            text.append("\n    ")
            text.append(el, style=STATE_STYLES.get(state, ""))
        source = " ".join(entry.source.split())
        if source:
            text.append(f"\n    “{source[:100]}{'…' if len(source) > 100 else ''}”", style="dim")
        text.append("\n")
        if selected:
            text.stylize("reverse", 0, len(text) - 1)
        return text

    def action_new(self):
        fields = meetform.blank_entry(self.app.clock().date())
        self.app.push_screen(_entry_form(self.app, self.sched, None, fields),
                             lambda _: self.reload())

    def action_edit(self):
        entry = self.selected()
        if entry is not None:
            self.app.push_screen(_entry_form(self.app, self.sched, entry,
                                             meetform.entry_values(entry)),
                                 lambda _: self.reload())

    def action_drop(self):
        entry = self.selected()
        if entry is None:
            return

        def done(choice):
            if choice:
                self.app.store.delete_entry(entry.uid)
                self.reload()
        self.app.push_screen(ChoiceScreen(f"Drop #{entry.seq} ({entry.subject})?",
                                          [("drop", "Drop"), ("keep", "Keep")]), done)


class MeetScreen(Screen):
    """A scheduling's day, week or month: who can make each slot."""

    BINDINGS = [
        Binding("escape,q", "app.pop_screen", "Back", id="meet.back"),
        Binding("d", "view('day')", "Day", id="meet.day"),
        Binding("w", "view('week')", "Week", id="meet.week"),
        Binding("m", "view('month')", "Month", id="meet.month"),
        Binding("left,h", "move('day', -1)", "-day", show=False, id="meet.previous-day"),
        Binding("right,l", "move('day', 1)", "+day", show=False, id="meet.next-day"),
        Binding("left_square_bracket", "move('week', -1)", "-week", show=False,
                id="meet.previous-week"),
        Binding("right_square_bracket", "move('week', 1)", "+week", show=False,
                id="meet.next-week"),
        Binding("left_curly_bracket", "move('month', -1)", "-month", show=False,
                id="meet.previous-month"),
        Binding("right_curly_bracket", "move('month', 1)", "+month", show=False,
                id="meet.next-month"),
        Binding("up,k", "slot(-1)", "Earlier", show=False, id="meet.earlier"),
        Binding("down,j", "slot(1)", "Later", show=False, id="meet.later"),
        Binding("o", "overlay", "Your events", id="meet.overlay"),
        Binding("n", "add", "Add", id="meet.add"),
        Binding("L", "entries", "List", id="meet.entries"),
        Binding("b", "edit", "Bounds", id="meet.edit"),
        Binding("enter", "book", "Book", id="meet.book"),
        Binding("question_mark", "help", "Help", id="meet.help"),
    ]
    DEFAULT_CSS = """
    MeetScreen #heading { padding: 0 1; background: $boost; text-style: bold; }
    MeetScreen #grid { padding: 0 1; }
    MeetScreen #slot { height: auto; padding: 0 1; border-top: solid $primary; }
    """

    def __init__(self, sched):
        super().__init__()
        self.sched = sched
        self.view = "week"
        self.overlay = False
        self.day = sched.first
        self.time: time | None = None    # the selected slot's time of day
        self.result = None

    def compose(self) -> ComposeResult:
        yield ClockHeader()
        yield Static(id="heading")
        with VerticalScroll(can_focus=False):
            yield Static(id="grid")
        yield Static(id="slot")
        yield Footer()

    def on_mount(self):
        self.reload()
        days = self.result.days()
        today = self.app.clock().date()
        self.day = today if today in days else days[0] if days else self.sched.first
        self.draw()

    def on_screen_resume(self):
        self.reload()

    def on_resize(self, _event):
        if self.result is not None:
            self.draw()

    def reload(self):
        """Work the scheduling out again, from the store as it is now."""
        sched = next((s for s in self.app.store.schedulings() if s.uid == self.sched.uid), None)
        self.sched = sched or self.sched
        self.result = schedule.load(self.app.store, self.sched, self.app.events())
        self.draw()

    # what is shown

    def shown_days(self) -> list[date]:
        if self.view == "day":
            return [self.day]
        return query.week_days(self.day, self.app.settings.week_start)

    def selected_slot(self) -> int | None:
        times = self.result.times([self.day])
        if not times:
            return None
        if self.time not in times:
            self.time = min(times, key=lambda t: abs(t.hour * 60 + t.minute - (
                self.time.hour * 60 + self.time.minute if self.time else 0)))
        return self.result.at[self.day, self.time]

    def draw(self):
        if self.result is None:
            return
        sched, view = self.sched, self.view
        people = ", ".join(self.result.people) or "nobody yet"
        span = {"day": f"{self.day:%A %Y-%m-%d}",
                "week": f"week of {self.shown_days()[0]:%a %Y-%m-%d}",
                "month": f"{self.day:%B %Y}"}[view]
        self.query_one("#heading", Static).update(
            f"{sched.title}  {span}    [dim]{people}   ? for keys[/]")
        grid = self.draw_month() if view == "month" else self.draw_slots()
        self.query_one("#grid", Static).update(grid)
        self.query_one("#slot", Static).update(self.detail())

    def _cell_style(self, tally) -> Style:
        hex_ = GRADES.get(schedule.grade(tally))
        if hex_ is None:
            return Style(dim=True)
        shade = color.tint(hex_, self.app.background, 0.35)
        return Style(color=color.text_on(shade), bgcolor=shade)

    def _mine(self, i: int) -> str:
        return ", ".join(o.event.title for o in self.result.overlay[i])

    def draw_slots(self):
        result = self.result
        days = result.days(self.shown_days())
        if not days:
            return Text("no times within the scheduling's bounds here  ([ ] other weeks)",
                        style="dim")
        selected = self.selected_slot()
        now = self.app.clock()
        current = result.current(now)
        today = now.astimezone(ZoneInfo(self.sched.tz)).date()
        width = max(20, self.size.width - 4)
        gutter = 7

        def label(t: time) -> Text:
            """The time of day on the left, marked if it is now."""
            out = Text(f"{t:%H:%M}")
            if current is not None and result.local(current).time() == t \
                    and today in days:
                out.stylize(self.app.now_style)
            return out + "  "
        if self.view == "day":
            names = result.people
            col = max(4, min(10, (width - gutter - (24 if self.overlay else 0))
                             // max(1, len(names))))
            head = Text(" " * gutter + "".join(n[:col - 1].ljust(col) for n in names),
                        style="bold")
            if self.overlay:
                head.append("yours", style="bold")
            lines = [head]
            for t in result.times(days):
                i = result.at.get((self.day, t))
                line = label(t)
                if i is None:
                    lines.append(line)
                    continue
                for name in names:
                    state = result.states[name][i]
                    line.append(schedule.SYMBOLS[state].ljust(col), style=STATE_STYLES[state])
                if self.overlay:
                    line.append(self._mine(i), style="italic")
                if i == selected:
                    line.stylize("reverse")
                lines.append(line)
            return Text("\n").join(lines)
        col = max(6, (width - gutter) // len(days))
        head = Text(" " * gutter)
        shade = {d: self.app.today_style(d, self.sched.tz) for d in days}
        for d in days:
            style = "bold reverse" if d == self.day else "bold"
            head.append(f"{d:%a %d}".ljust(col), style=shade[d] + Style.parse(style))
        lines = [head]
        for t in result.times(days):
            line = label(t)
            for d in days:
                i = result.at.get((d, t))
                if i is None:
                    line.append(" " * col, style=shade[d])
                    continue
                tally = result.tally(i)
                text = f"{schedule.label(tally)} {schedule.missing(result.attributed(i))}".rstrip() \
                    + (f" | {self._mine(i)}" if self.overlay and self._mine(i) else "")
                cell = Text(text[:col - 1].ljust(col - 1),
                            style=shade[d] + self._cell_style(tally))
                if i == selected:
                    cell.stylize("reverse")
                line.append_text(cell)
                line.append(" ", style=shade[d])
            lines.append(line)
        return Text("\n").join(lines)

    def draw_month(self):
        rows = query.month_grid(self.day, self.app.settings.week_start)
        table = Table(box=box.SQUARE, expand=True, show_lines=True, padding=(0, 1))
        for day in rows[0]:
            table.add_column(f"{day:%a}", no_wrap=True, overflow="ellipsis", ratio=1)
        n = len(self.result.people)
        have = set(self.result.days())
        tinted = self.app.tinted
        for row in rows:
            cells = []
            for day in row:
                head = Text(f"{day:%d}", style="bold reverse" if day == self.day else "bold")
                if day.month != self.day.month:
                    head.stylize("dim")
                opt = schedule.best_of_day(self.result, day) if day in have else None
                if opt is None:
                    cells.append(tinted(Text.assemble(head, "\n"), day, self.sched.tz))
                    continue
                tally = {schedule.FREE: opt.free, schedule.MAYBE: opt.maybe,
                         schedule.BUSY: opt.busy, None: opt.unknown}
                best = Text(f"{len(opt.free)}/{n} {opt.start:%H:%M}", style=self._cell_style(tally))
                cells.append(tinted(Text.assemble(head, "\n", best), day, self.sched.tz))
            table.add_row(*cells)
        return table

    def detail(self) -> Text:
        """Who can make the selected slot, and the best times overall."""
        out = Text()
        i = self.selected_slot() if self.view != "month" else None
        if i is not None:
            out.append(f"{self.result.local(i):%a %Y-%m-%d %H:%M}  ", style="bold")
            for state, names in schedule.grouped(self.result.attributed(i)):
                out.append(f"{schedule.STATE_NAMES[state]}: ", style=STATE_STYLES[state])
                out.append(", ".join(names) + "   ")
            mine = self._mine(i)
            if mine:
                out.append(f"yours: {mine}", style="italic")
            out.append("\n")
        top = schedule.best(self.result, 3)
        out.append("best: ", style="bold")
        out.append("   ".join(f"{o.start:%a %d %H:%M}-{o.end:%H:%M} "
                              f"{len(o.free)}/{len(self.result.people)}"
                              + (f" {schedule.missing(o.attributed())}" if o.attributed() else "")
                              for o in top)
                   or "no time within the bounds", style="dim" if not top else "")
        return out

    # actions

    def action_view(self, view: str):
        self.view = view
        self.draw()

    def action_move(self, unit: str, n: int):
        if unit == "day" and self.view != "month":
            days = self.result.days()
            later = [d for d in days if (d > self.day if n > 0 else d < self.day)]
            if later:
                self.day = later[0] if n > 0 else later[-1]
                self.draw()
                return
        self.day = query.step(self.day, unit, n)
        self.draw()

    def action_slot(self, n: int):
        if self.view == "month":
            self.action_move("week", n)
            return
        times = self.result.times([self.day])
        if not times:
            return
        if self.selected_slot() is None or self.time not in times:
            return
        self.time = times[max(0, min(times.index(self.time) + n, len(times) - 1))]
        self.draw()

    def action_overlay(self):
        self.overlay = not self.overlay
        self.draw()

    def action_add(self):
        fields = meetform.blank_entry(self.app.clock().date())
        self.app.push_screen(_entry_form(self.app, self.sched, None, fields),
                             lambda _: self.reload())

    def action_entries(self):
        self.app.push_screen(EntriesScreen(self.sched))

    def action_edit(self):
        self.app.push_screen(_scheduling_form(self.app, f"edit {self.sched.title!r}",
                                              meetform.scheduling_values(self.sched), self.sched),
                             lambda _: self.reload())

    def action_book(self):
        """Make an event at the selected slot, as long as the meeting."""
        if self.view == "month":
            self.action_view("day")
            return
        i = self.selected_slot()
        if i is None:
            return
        fields = form.blank(self.result.local(i).astimezone(self.app.zone).replace(tzinfo=None))
        fields["title"] = self.sched.title
        fields["duration"] = format_duration(self.sched.length)
        self.app.push_screen(FormScreen(f"book {self.sched.title!r}", fields,
                                        self.app._saver(None, fields)),
                             lambda _: self.reload())

    def action_help(self):
        self.app.push_screen(TextScreen("keys", MEET_HELP))


# ---- the calendar


class CalendarPane(Static):
    """Calendar text whose styles say what is drawn where (see _at and
    TimelessTUI.hit); presses and releases on it go to the app.  Its text
    can't be selected: dragging is for moving events."""

    ALLOW_SELECT = False

    def _meta(self, event) -> dict:
        return self.screen.get_style_at(event.screen_x, event.screen_y).meta

    def on_mouse_down(self, event):
        if event.button == 1:
            self.capture_mouse()
            self.app.press_at(self._meta(event))

    def on_mouse_move(self, event):
        if self.app.dragging is not None:
            self.app.drag_over(self._meta(event))

    def on_mouse_up(self, event):
        self.release_mouse()
        self.app.release_at(self._meta(event))


class TimelessTUI(App):
    TITLE = "timeless"
    COMMAND_PALETTE_BINDING = "ctrl+backslash"   # ctrl+p is previous line in forms
    CSS = """
    #heading { padding: 0 1; background: $boost; text-style: bold; }
    #body, #pinned { padding: 0 1; }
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
        Binding("x", "remove", "Remove", id="calendar.remove"),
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
        Binding("M", "meet", "Meet", id="calendar.meet"),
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
        self.hits: list[Occurrence] = []   # what the mouse can find, see hit()
        self.dragging: dict | None = None  # what a mouse press began on
        self.preview: tuple[Occurrence, Occurrence] | None = None  # dragged: from, to
        self.drawn: list[list[Occurrence]] = []  # occs as drawn, with the preview
        self.days: list[date] = []
        self._events = None          # see events()
        self._span = None            # bounds of _found
        self._found: list[Occurrence] = []
        self.occs: list[list[Occurrence]] = []
        self.skips: dict = {}
        self.set_keymap(settings.keys)

    def compose(self) -> ComposeResult:
        yield ClockHeader()
        yield Static(id="heading")
        yield CalendarPane(id="pinned")    # the timeline's day names and all-day row
        with VerticalScroll(can_focus=False):  # keys are the calendar's, not scrolling
            yield CalendarPane(id="body")
        yield Footer()

    def on_mount(self):
        self.theme = "textual-dark" if self.terminal.dark else "textual-light"
        unknown = sorted(set(self.settings.keys) - {i for i, _, _ in key_bindings({})})
        if unknown:
            self.notify(f"unknown key binding ids in [keys]: {', '.join(unknown)}",
                        severity="warning")
        self.reload()
        self._bin = self.now_bin()
        self.set_interval(5, self.tick, name="follow the time")

    def now_bin(self) -> tuple[date, int]:
        now = self.clock().astimezone(self.zone)
        return now.date(), (now.hour * 60 + now.minute) // timeline.SCALE

    def tick(self):
        """Draw again when the time moves to the next line or day."""
        now = self.now_bin()
        if now == self._bin:
            return
        self._bin = now
        if self.days:
            self.draw()
        if isinstance(self.screen, MeetScreen):
            self.screen.draw()

    CALENDAR_ONLY = {"view", "move", "select", "today", "open", "new", "toggle_layout",
                     "scroll_window", "shift"}

    def check_action(self, action: str, parameters) -> bool | None:
        """Keep calendar keys from acting behind other screens (but let
        those screens use app actions such as moving the focus)."""
        if isinstance(self.screen, (ModalScreen, Picker, MeetScreen)):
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

    @property
    def now_style(self) -> Style:
        """The time of day on the left that holds the present."""
        try:
            accent = color.parse(self.get_css_variables()["accent"])
        except (KeyError, ValueError):
            accent = "#ffa62b"
        return Style(color=color.text_on(accent), bgcolor=accent, bold=True)

    def today_style(self, day: date, tz: str | None = None) -> Style:
        """Today's background (today in zone tz, else ours), set apart
        from the other days'."""
        if day != self.clock().astimezone(ZoneInfo(tz) if tz else self.zone).date():
            return Style()
        return Style(bgcolor=color.raised(self.background))

    def tinted(self, cell: Text, day: date, tz: str | None = None) -> Padding:
        """A table cell for day, its background filled to the cell's width."""
        return Padding(cell, 0, style=self.today_style(day, tz) + _at(day), expand=True)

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
        self.hits = []
        self.drawn = self.occs
        if self.preview is not None:
            old, new = self.preview
            found = sorted((new if query.order(o) == query.order(old) else o
                            for o in self._found), key=query.order)
            self.drawn = query.per_day(found, self.tz, self.days)
        self.query_one("#body", Static).update(self.draw_body())
        self.query_one("#heading", Static).update(self.heading())
        if isinstance(self.screen, EventScreen):
            self.screen.refresh_detail()

    def draw_body(self):
        pinned = self.query_one("#pinned", Static)
        pinned.display = self.timeline and self.view != "month"
        if pinned.display:
            head, body = self.draw_timeline("tui-day" if self.view == "day" else "tui-week")
            pinned.update(head)
            return body
        return {"day": self.draw_day, "week": self.draw_week, "month": self.draw_month}[
            self.view]()

    def heading(self, note: str = "") -> str:
        heading = {
            "day": f"Day  {self.day:%A %Y-%m-%d}",
            "week": f"Week  {self.days[0]:%a %Y-%m-%d} – {self.days[-1]:%a %Y-%m-%d}",
            "month": f"Month  {self.day:%B %Y}",
        }[self.view]
        if note:
            return f"{heading}    [b]{note}[/]"
        if self.timeline and self.view != "month":
            heading += f"    [dim]{timeline.SCALE} min a line   J K scroll   v list[/]"
        return f"{heading}    [dim]? for keys[/]"

    def marked(self, day: date, i: int, occ: Occurrence) -> bool:
        """Whether to highlight occ, the i-th on day: the one being
        dragged, else the selected one."""
        if self.preview is not None:
            return occ is self.preview[1]
        return day == self.day and i == self.sel

    def hit(self, occ: Occurrence) -> Style:
        """Style marking text as showing occ, for the mouse."""
        self.hits.append(occ)
        return Style.from_meta({"occ": len(self.hits) - 1})

    def line(self, template: str, occ: Occurrence, selected: bool,
             swatch: bool = False, day: date | None = None) -> Text:
        """A rendering (as shown on day) in the occurrence's color, after a
        swatch if asked (left out of the selection's highlight, to keep
        its color)."""
        text = Text(self.render_occ(template, occ, day),
                    style=Style.parse(_style(self.skip_of(occ)) or "none")
                    + Style(color=self.fg(occ)))
        text.stylize(self.hit(occ))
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
        todays = self.drawn[self.days.index(self.day)]
        if not todays:
            return Text("nothing scheduled  (n to add an event)", style="dim")
        lines = []
        for i, occ in enumerate(todays):
            lines.append(self.line("tui-day", occ, self.marked(self.day, i, occ), swatch=True,
                                   day=self.day))
            lines.append(Text(""))
        return Group(*lines)

    def _day_header(self, day: date, fmt: str) -> Text:
        style = "bold reverse" if day == self.day else "bold"
        if day == self.clock().date():
            style += " underline"
        return Text(day.strftime(fmt), style=style)

    def list_height(self) -> int:
        """Lines for the list or month body: the screen less header,
        heading and footer.  (Not the scroll area's size, which is stale
        just after the timeline's pinned rows come or go.)"""
        return self.size.height - 3

    def draw_week(self):
        table = Table(box=box.SIMPLE_HEAD, expand=True, padding=(0, 1))
        for day in self.days:
            table.add_column(self._day_header(day, "%a %d"), no_wrap=True,
                             overflow="ellipsis", ratio=1)
        columns = [[self.line("tui-week", o, self.marked(day, i, o), day=day)
                    for i, o in enumerate(occs)] for day, occs in zip(self.days, self.drawn)]
        # as tall as the view, so that any of a day's column is the day
        # the table's top edge, head and its rule, and bottom edge take 4 lines
        tallest = max(self.list_height() - 4, *(len(c) for c in columns))
        cells = []
        for day, lines in zip(self.days, columns):
            cell = Text("\n").join(lines + [Text("")] * (tallest - len(lines)))
            cells.append(self.tinted(cell, day))
        table.add_row(*cells)
        return table

    def draw_timeline(self, template: str) -> tuple[Text, Text]:
        """The days as columns of lines, one per timeline.SCALE minutes,
        each event a block as long as it lasts: the day names and all-day
        row to pin above, and the lines of the whole day."""
        width = (self.query_one(VerticalScroll).size.width or self.size.width) - 3
        # from the hour of the earliest event (not moved by a drag, which
        # would shift the lines under the pointer)
        first = timeline.first_line(self.occs, self.days, self.tz)
        days = [timeline.layout(occs, day, self.tz, first)
                for day, occs in zip(self.days, self.drawn)]
        gutter, col = 8, (width - 8) // len(days)
        selected = self.preview[1] if self.preview else self.selected()

        # today set apart, when among other days
        shades = [self.today_style(d.day) if len(days) > 1 else Style() for d in days]

        def row(label: Text | str, cells: list[Text], meta: list[Style]) -> Text:
            out = Text(label) if isinstance(label, str) else label
            out.truncate(gutter, pad=True)
            for cell, at, shade in zip(cells, meta, shades):
                cell = Text(" ") + cell
                cell.truncate(col, overflow="ellipsis", pad=True)
                cell.style = shade
                cell.stylize(at)
                out.append_text(cell)
            return out

        whole = [_at(d.day) for d in days]
        head = []
        if len(days) > 1:
            head.append(row("", [self._day_header(d.day, "%a %d") for d in days], whole))
            head.append(Text("─" * (gutter + col * len(days)), style="dim"))
        head.append(row(Text("all day", style="dim"),
                        [self._all_day(d, selected) for d in days], whole))
        cells = [self._timeline_cells(d, col - 1, template, selected) for d in days]
        now = self.clock().astimezone(self.zone)
        at_now = next((d.line_at(now) for d in days if d.line_at(now) is not None), None)
        body = []
        for line in range(days[0].lines):
            label = days[0].label(line)
            gut = Text(label, style="") if label.endswith(":00") \
                else Text("   " + label[2:], style="dim")
            if line == at_now:
                gut.stylize(self.now_style)
            minute = days[0].minute(line)
            body.append(row(gut, [c[line] for c in cells], [_at(d.day, minute) for d in days]))
        return Text("\n").join(head), Text("\n").join(body)

    def _all_day(self, day: timeline.Day, selected: Occurrence | None) -> Text:
        """The day's all-day occurrences: the selected one or the first,
        and how many more."""
        if not day.all_day:
            return Text("")
        keys = [query.order(o) for o in day.all_day]
        chosen = selected is not None and query.order(selected) in keys \
            and (self.preview is not None or day.day == self.day)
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
            at = self.hit(occ)
            style = Style.parse(_style(self.skip_of(occ)) or "none") \
                + Style(color=color.text_on(shade), bgcolor=shade) + at
            edge = Style(color=self.color_of(occ), bgcolor=shade) + at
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
        height = self.list_height()
        per_cell = max(1, (height - 3) // len(rows) - 2)
        table = Table(box=box.SQUARE, expand=True, show_lines=True, padding=(0, 1))
        for day in rows[0]:
            table.add_column(f"{day:%a}", no_wrap=True, overflow="ellipsis", ratio=1)
        for row in rows:
            cells = []
            for day in row:
                occs = self.drawn[self.days.index(day)]
                head = self._day_header(day, "%d")
                if day.month != self.day.month:
                    head.stylize("dim")
                lines = [head]
                shown = occs if len(occs) <= per_cell else occs[:per_cell - 1]
                lines += [self.line("tui-month", o, self.preview is not None
                                    and o is self.preview[1], day=day) for o in shown]
                if len(shown) < len(occs):
                    lines.append(Text(f"+{len(occs) - len(shown)} more", style="dim"))
                lines += [Text("")] * (per_cell + 1 - len(lines))
                cells.append(self.tinted(Text("\n").join(lines), day))
            table.add_row(*cells)
        return table

    # navigation

    def go(self, day: date, view: str | None = None):
        if day != self.day:
            self.sel = 0
        self.day = day
        changed = view not in (None, self.view)
        self.view = view or self.view
        self.reload()
        if changed:
            self.follow(top=True)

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

    def follow(self, top: bool = False):
        """Scroll the timeline to show the selected event, from its top if
        top (where the earliest event is), else as little as will do."""
        scroll = self.query_one(VerticalScroll)
        if top:
            scroll.scroll_home(animate=False)
        occ = self.selected()
        if not self.timeline or self.view == "month" or occ is None:
            return
        line = timeline.line_of(occ, self.day, self.tz) \
            - timeline.first_line(self.occs, self.days, self.tz)
        self.call_after_refresh(scroll.scroll_to_region, Region(0, max(0, line - 1), 1, 3),
                                animate=False)

    def action_toggle_layout(self):
        self.timeline = not self.timeline
        self.draw()
        self.follow(top=True)

    def action_scroll_window(self, hours: int):
        if self.timeline:
            self.query_one(VerticalScroll).scroll_relative(
                y=hours * 60 // timeline.SCALE, animate=False)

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

    # the mouse: a click on an event opens it, on a day goes there; an event
    # dragged moves by the days (and in the timeline the time) it was dragged

    def press_at(self, meta: dict):
        self.dragging = dict(meta) if "day" in meta else None
        if self.dragging and "occ" in meta:
            self.dragging["occ"] = self.hits[meta["occ"]]

    def _dragged(self, meta: dict) -> tuple[Occurrence, timedelta] | None:
        """The occurrence being dragged and how far, if it is."""
        start = self.dragging
        if not start or "occ" not in start or "day" not in meta:
            return None
        occ = start["occ"]
        delta = timedelta(days=meta["day"] - start["day"])
        if "minute" in start and "minute" in meta and not occ.event.all_day:
            delta += timedelta(minutes=meta["minute"] - start["minute"])
        return occ, delta

    def drag_over(self, meta: dict):
        """Draw the dragged occurrence where it would go if let go here."""
        dragged = self._dragged(meta)
        if dragged is None:
            return
        occ, delta = dragged
        moved = Occurrence(occ.event, occ.start + delta)
        preview = (occ, moved) if delta else None
        if (preview and preview[1].start) == (self.preview and self.preview[1].start):
            return
        self.preview = preview
        self.draw()
        if delta:
            to = moved.start.astimezone(self.zone)
            when = f"{to:%a %d}" if occ.event.all_day else f"{to:%a %d %H:%M}"
            self.query_one("#heading", Static).update(
                self.heading(f"move {occ.event.title} to {when}"))

    def release_at(self, meta: dict):
        start, dragged = self.dragging, self._dragged(meta)
        self.dragging = self.preview = None
        if start is None:
            return
        if dragged and dragged[1]:
            self.move(dragged[0], dragged[1], dragged[1])
        elif "occ" in start and "occ" in meta \
                and query.order(self.hits[meta["occ"]]) == query.order(start["occ"]):
            self.show(start["occ"], date.fromordinal(start["day"]))
            self.action_open()
        elif meta.get("day") == start["day"]:
            self.go(date.fromordinal(start["day"]))
        else:
            self.draw()   # drop the drag preview

    def action_reload(self):
        self.reload(fresh=True)

    def action_meet(self):
        self.push_screen(SchedulingsScreen())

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
        """Move the selected event's start and end by steps of a timeline
        line (15 minutes)."""
        occ = self.selected()
        if self.view == "month" or occ is None:
            return
        step = timedelta(minutes=timeline.SCALE)
        self.move(occ, start * step, end * step)

    def move(self, occ: Occurrence, start: timedelta, end: timedelta):
        """Move an occurrence's start and end, and select it.  A repeating
        event moves just the occurrence."""
        event = self.store.get(occ.event.uid)
        on = occ.recurrence_id if event.rrule else None
        try:
            moved = edit.shift(event, start, end, self.clock(), on)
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
        """Remove the selected event (in the day, week or event view, where
        it shows), asking first; for a repeating one, this occurrence
        by default or the whole series."""
        if self.view == "month" and not isinstance(self.screen, EventScreen):
            self.notify("open a day or week to remove its events", severity="warning")
            return
        occ = self.selected()
        if occ is None:
            self.notify("no event selected", severity="warning")
            return
        event = occ.event
        choices = [("one", "This occurrence"), ("series", "Whole series")] if event.rrule \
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
KEYED = [TimelessTUI, EventScreen, FormScreen, FieldInput, TextScreen, ChoiceScreen,
         SchedulingsScreen, MeetScreen, EntriesScreen, EntryFormScreen]


def key_bindings(keymap: dict[str, str]) -> list[tuple[str, str, str]]:
    """(id, keys, description) of every binding that can be changed, with
    keys from keymap where it has them."""
    return [(b.id, keymap.get(b.id, b.key), b.description)
            for cls in KEYED for b in cls.BINDINGS if b.id]


def run(settings: Settings, day: date, view: str = "week"):
    # ask the terminal about itself before the app takes it over
    display = term.detect(settings.display)
    TimelessTUI(settings, day, view, display=display).run()
