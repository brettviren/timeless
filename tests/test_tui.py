import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("textual")

from timeless.config import Settings  # noqa: E402
from timeless.model import Event  # noqa: E402
from timeless.store import Store  # noqa: E402
from textual.containers import VerticalScroll  # noqa: E402

from timeless.tui import (ChoiceScreen, Clock, EventScreen, FormScreen, TextScreen,  # noqa: E402
                          TimelessTUI)

TZ = "America/New_York"
NOW = datetime(2026, 12, 21, 9, 0, tzinfo=ZoneInfo(TZ))


@pytest.fixture
def settings(tmp_path):
    with Store(tmp_path / "t.db") as store:
        store.save(Event("Group meeting", datetime(2026, 12, 22, 14), TZ, rrule="FREQ=WEEKLY",
                         location="Rm 1", meta={"attend": "3"}))
        store.save(Event("Review", datetime(2026, 12, 22, 14, 30), TZ, meta={"attend": "8"}))
        store.save(Event("Party", datetime(2027, 1, 15, 18), TZ))
    return Settings(database=tmp_path / "t.db", timezone=TZ, endpoints={
        "agenda": {"type": "org", "path": str(tmp_path / "a.org"), "direction": "push"}})


def drive(settings, keys, check, view="week", size=(140, 40)):
    async def go():
        app = TimelessTUI(settings, date(2026, 12, 21), view, clock=lambda: NOW)
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            await check(app, pilot, keys)
    asyncio.run(go())


def text_of(app, sel="#body"):
    from rich.console import Console
    console = Console(width=300, record=True, file=open("/dev/null", "w"))
    console.print((app.screen if sel != "#body" else app).query_one(sel).content)
    return console.export_text()


def test_views_and_navigation(settings):
    async def check(app, pilot, _):
        out = text_of(app)
        assert "Group meeting" in out and "Review" in out and "Party" not in out
        await pilot.press("right", "d")                 # Tue, day view
        assert app.view == "day" and app.day == date(2026, 12, 22)
        out = text_of(app)
        assert "@ Rm 1" in out and "skip for Review" in out and "Group meeting ③" in out
        await pilot.press("right_curly_bracket")        # a month on
        assert app.day == date(2027, 1, 22)
        await pilot.press("left_square_bracket", "m")   # a week back, month view
        assert app.day == date(2027, 1, 15) and "Party" in text_of(app)
        await pilot.press("enter")
        assert app.view == "day" and "Party" in text_of(app)
        await pilot.press("t")
        assert app.day == date(2026, 12, 21)
    drive(settings, [], check)


def test_event_view_and_edit(settings):
    async def check(app, pilot, _):
        await pilot.press("right", "down", "enter")
        assert isinstance(app.screen, EventScreen) and app.selected().event.title == "Review"
        await pilot.press("e")
        assert isinstance(app.screen, FormScreen)
        app.screen.query_one("#f-title").value = "Design review"
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert isinstance(app.screen, EventScreen)
        assert app.store.resolve("design").title == "Design review"
        await pilot.press("escape", "n")
        app.screen.query_one("#f-title").value = "Lunch"
        app.screen.query_one("#f-start").value = "2026-12-22 12:00"
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert app.store.resolve("lunch").start == datetime(2026, 12, 22, 12)
        assert app.day == date(2026, 12, 22) and app.selected().event.title == "Lunch"
        await pilot.press("n")
        app.screen.query_one("#f-start").value = "whenever"
        app.screen.query_one("#f-title").value = "Bad"
        await pilot.press("ctrl+s")
        assert isinstance(app.screen, FormScreen)
        assert str(app.screen.query_one("#error").content)
    drive(settings, [], check)


def test_remove_occurrence(settings):
    async def check(app, pilot, _):
        await pilot.press("right", "x")
        await pilot.click("#one")
        await pilot.pause()
        assert datetime(2026, 12, 22, 14) in app.store.resolve("group").exdates
    drive(settings, [], check)


def test_sync(settings, tmp_path):
    async def check(app, pilot, _):
        await pilot.press("s")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, TextScreen) and "agenda push" in app.screen.body
        assert "Group meeting" in (tmp_path / "a.org").read_text()
    drive(settings, [], check)


def test_event_view_navigation(settings):
    async def check(app, pilot, _):
        await pilot.press("right", "enter")             # Tue: Group meeting 14:00
        assert app.selected().event.title == "Group meeting"
        around = text_of(app, "#around")
        assert "next" in around and "Review" in around
        await pilot.press("down")                       # Review 14:30, same day
        assert app.selected().event.title == "Review"
        await pilot.press("down")                       # next week's Group meeting
        assert app.day == date(2026, 12, 29) and app.selected().event.title == "Group meeting"
        await pilot.press("right")                      # Wed 30: nothing
        assert app.day == date(2026, 12, 30) and app.selected() is None
        assert "no events" in str(app.screen.query_one("#detail").content)
        await pilot.press("up")                         # back to the Group meeting before
        assert app.day == date(2026, 12, 29)
        await pilot.press("right", "right", "right", "right", "right", "right", "right")
        assert app.day == date(2027, 1, 5) and app.selected().event.title == "Group meeting"
        await pilot.press("escape")                     # the calendar followed
        assert not isinstance(app.screen, EventScreen) and app.day == date(2027, 1, 5)
        await pilot.press("enter", "down", "m")         # to the month of the next event
        assert not isinstance(app.screen, EventScreen) and app.view == "month"
        assert app.day == date(2027, 1, 12) and app.selected().event.title == "Group meeting"
        await pilot.press("d")
        assert app.view == "day" and app.day == date(2027, 1, 12)
    drive(settings, [], check)


def test_timeline(settings):
    async def check(app, pilot, _):
        await pilot.press("v")
        scroll = app.query_one(VerticalScroll)
        out = text_of(app)
        # from the hour of the week's earliest event, 15 min a line, to midnight
        assert out.startswith("14:00") and "13:45" not in out and ":15" in out
        assert "23:00" in out and "Group" in out and "Revi" in out
        assert "Mon 21" in text_of(app, "#pinned") and "all day" in text_of(app, "#pinned")
        assert "15 min a line" in str(app.query_one("#heading").content)
        assert scroll.scroll_y == 0
        await pilot.press("J")
        assert scroll.scroll_y == 4
        await pilot.press("K")
        assert scroll.scroll_y == 0
        await pilot.press("v")
        assert ":15" not in text_of(app)
    drive(settings, [], check)


def test_now_and_today(settings):
    now = [datetime(2026, 12, 22, 14, 40, tzinfo=ZoneInfo(TZ))]

    def marked(app) -> list[str]:
        """The times of day drawn as now."""
        return [line.plain.strip() for line in app.query_one("#body").content.split("\n")
                if any(s.style == app.now_style for s in line.spans)]

    async def go():
        app = TimelessTUI(settings, date(2026, 12, 22), "week", clock=lambda: now[0])
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            # the date and time to the minute, at the header's right
            assert str(app.screen.query_one(Clock).render()) == "Tue 2026-12-22 14:40"
            # today's column set apart from the others
            cells = [c._cells[0] for c in app.query_one("#body").content.columns]
            assert [c.style.bgcolor is not None for c in cells] == [
                False, True, False, False, False, False, False]
            await pilot.press("v")
            assert [m[:3] for m in marked(app)] == [":30"]
            now[0] += timedelta(minutes=20)                   # 15:00: drawn again
            app.tick()
            assert [m[:5] for m in marked(app)] == ["15:00"]
            now[0] += timedelta(days=7)                       # not this week
            app.tick()
            assert marked(app) == []
    asyncio.run(go())


def test_timeline_follows(settings):
    with Store(settings.database) as store:
        store.save(Event("Late", datetime(2026, 12, 22, 22), TZ))
        store.save(Event("Early", datetime(2026, 12, 24, 7, 30), TZ))

    async def check(app, pilot, _):
        await pilot.press("v", "right")
        scroll = app.query_one(VerticalScroll)
        assert text_of(app).startswith("07:00") and scroll.scroll_y == 0
        await pilot.press("down", "down")               # Late at 22:00: scrolled to
        await pilot.pause()
        top, bottom = scroll.scroll_y, scroll.scroll_y + scroll.size.height
        assert top <= (22 - 7) * 4 < bottom
        await pilot.press("d")                          # Tue alone: from 14:00, at the top
        assert text_of(app).startswith("14:00")
    drive(settings, [], check, size=(140, 20))


def find(app, needle, sel="#body"):
    """Where needle shows in a calendar pane: the widget to point the mouse
    at and the offset there."""
    from rich.console import Console
    pane = app.query_one(sel)
    console = Console(width=pane.content_size.width, record=True, file=open("/dev/null", "w"))
    console.print(pane.content)
    for y, line in enumerate(console.export_text().splitlines()):
        if needle in line:
            x = line.index(needle) + 1                  # the pane's padding
            if sel == "#body":
                scroll = app.query_one(VerticalScroll)
                return scroll, (x, y - int(scroll.scroll_y))
            return pane, (x, y)
    raise AssertionError(f"{needle!r} not shown")


async def drag(pilot, start, end):
    await pilot.mouse_down(start[0], offset=start[1])
    await pilot.hover(end[0], offset=end[1])
    await pilot.mouse_up(end[0], offset=end[1])
    await pilot.pause()


def test_click(settings):
    async def check(app, pilot, _):
        widget, offset = find(app, "Review")
        await pilot.click(widget, offset=offset)
        assert isinstance(app.screen, EventScreen) and app.selected().event.title == "Review"
        await pilot.press("escape")
        widget, (x, y) = find(app, "Thu 24")
        await pilot.click(widget, offset=(x, y + 5))    # empty space below Thursday's name
        assert app.day == date(2026, 12, 24) and not isinstance(app.screen, EventScreen)
        await pilot.press("v")
        widget, offset = find(app, "Group")
        await pilot.click(widget, offset=offset)
        assert isinstance(app.screen, EventScreen)
        assert app.selected().event.title == "Group meeting"
    drive(settings, [], check)


def test_drag_across_days(settings):
    async def check(app, pilot, _):
        x = find(app, "Thu 24")[1][0]
        widget, (rx, ry) = find(app, "Review")
        await pilot.mouse_down(widget, offset=(rx, ry))
        await pilot.hover(widget, offset=(x, ry + 3))
        assert "move Review to Thu 24 14:30" in str(app.query_one("#heading").content)
        assert not app.screen._selecting                # dragging moves, doesn't select
        await pilot.mouse_up(widget, offset=(rx, ry))     # let go where it was: no move
        assert isinstance(app.screen, EventScreen)
        await pilot.press("escape")
        assert app.store.resolve("review").start == datetime(2026, 12, 22, 14, 30)
        await drag(pilot, (widget, (rx, ry)), (widget, (x, ry + 3)))
        review = app.store.resolve("review")
        assert review.start == datetime(2026, 12, 24, 14, 30)   # same time
        assert app.day == date(2026, 12, 24) and app.selected().event.title == "Review"
        await pilot.press("m")                          # month: the 24th to the 31st
        widget, (x, y) = find(app, "14 Review")
        target = find(app, "31")[1]
        await drag(pilot, (widget, (x, y)), (widget, (target[0], target[1] + 1)))
        assert app.store.resolve("review").start == datetime(2026, 12, 31, 14, 30)
    drive(settings, [], check)


def test_drag_in_timeline(settings):
    async def check(app, pilot, _):
        await pilot.press("v")
        widget, (rx, ry) = find(app, "Revi")
        wed = find(app, "Wed 23", "#pinned")[1][0]
        # grabbed at its first line (14:30), dragged a line under 15:45 on Wednesday:
        # the block is drawn there as it goes, the store unchanged until let go
        await pilot.mouse_down(widget, offset=(rx, ry))
        await pilot.hover(widget, offset=(wed + 2, ry + 6))
        x, y = find(app, "Revi")[1]
        assert wed - 1 <= x < wed + 15 and y == (16 - 14) * 4    # 16:00, from 14:00 on
        assert "move Review to Wed 23 16:00" in str(app.query_one("#heading").content)
        assert app.store.resolve("review").start == datetime(2026, 12, 22, 14, 30)
        await pilot.hover(widget, offset=(wed + 2, ry + 2))
        x, y = find(app, "Revi")[1]
        assert wed - 1 <= x < wed + 15 and y == 4                # 15:00
        await pilot.hover(widget, offset=(wed + 2, ry + 6))
        await pilot.mouse_up(widget, offset=(wed + 2, ry + 6))
        await pilot.pause()
        review = app.store.resolve("review")
        assert review.start == datetime(2026, 12, 23, 16) and review.duration == timedelta(hours=1)
        assert app.preview is None
        # one occurrence of a repeating event moves on its own
        widget, (gx, gy) = find(app, "Group")
        await drag(pilot, (widget, (gx, gy)), (widget, (gx, gy + 8)))
        group = app.store.resolve("group")
        assert datetime(2026, 12, 22, 14) in group.exdates
        moved = app.selected().event
        assert moved.start == datetime(2026, 12, 22, 16) and not moved.rrule
        # a timed event dropped on the all-day row changes only its day
        assert text_of(app).startswith("16:00")        # now the earliest
        pinned, (px, py) = find(app, "all day", "#pinned")
        await drag(pilot, find(app, "Group"), (pinned, (wed + 2, py)))
        assert app.store.get(moved.uid).start == datetime(2026, 12, 23, 16)
    drive(settings, [], check)


def test_colors(settings):
    from timeless import color, term
    with Store(settings.database) as store:
        ev = store.resolve("review")
        ev.meta["color"] = "#d50000"
        store.save(ev)

    def styles(text):
        return {str(span.style) for span in text.spans} | {str(text.style)}

    async def go(display):
        app = TimelessTUI(settings, date(2026, 12, 22), "day", clock=lambda: NOW,
                          display=display)
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            bg = app.background
            review = next(o for o in app.todays() if o.event.title == "Review")
            group = next(o for o in app.todays() if o.event.title == "Group meeting")
            assert app.fg(review) == color.readable("#d50000", bg)
            assert app.color_of(group) == color.PALETTE[0]   # cli's automatic color
            line = app.line("tui-day", review, False, swatch=True)
            assert any(app.fg(review) in s for s in styles(line))
            await pilot.press("v")
            blocks = app.query_one("#body").content
            tinted = color.tint("#d50000", bg, 0.3)
            assert any(tinted in s or color.tint("#d50000", bg, 0.4) in s
                       for s in styles(blocks))
            return app, line

    app, line = asyncio.run(go(term.Display(background=term.LIGHT)))
    assert app.theme == "textual-light" and term.SWATCH in line.plain
    app, line = asyncio.run(go(term.Display(kitty=True)))
    assert app.theme == "textual-dark"
    assert line.plain.startswith(term.placeholder())
    assert term.image_id("#d50000") in app.terminal.sent


def test_store_read_once_per_change(settings):
    """Moving around reuses the events read; reload (r) reads them again."""
    async def check(app, pilot, _):
        loaded = app.events()
        await pilot.press("right", "right_square_bracket", "m", "right_curly_bracket", "d")
        assert app.events() is loaded
        with Store(settings.database) as store:
            store.save(Event("Added", datetime(2027, 1, 29, 9), TZ))
        assert "Added" not in text_of(app)
        await pilot.press("r")
        assert app.events() is not loaded and "Added" in text_of(app)
    drive(settings, [], check)


def test_form_keys(settings):
    """Tab and Emacs keys move around the form and its fields."""
    async def check(app, pilot, _):
        await pilot.press("n")
        form = app.screen
        assert form.focused.id == "f-title"
        await pilot.press("tab")
        assert form.focused.id == "f-start"
        await pilot.press("shift+tab")
        assert form.focused.id == "f-title"
        await pilot.press("down", "ctrl+n")
        assert form.focused.id == "f-duration"
        await pilot.press("ctrl+p", "up")
        title = form.focused
        await pilot.press(*"hello big world")
        await pilot.press("ctrl+a", "alt+f", "ctrl+f")  # Emacs: to the end of a word
        assert title.cursor_position == 6
        await pilot.press("alt+d")
        assert title.value == "hello  world"
        await pilot.press("ctrl+e", "alt+b", "ctrl+b", "ctrl+k")
        assert title.value == "hello "
        await pilot.press("ctrl+w")
        assert title.value == ""
        text = form.query_one("#f-description")
        text.focus()
        await pilot.press(*"one two", "enter", *"three", "ctrl+p", "ctrl+a", "ctrl+d")
        assert text.text == "ne two\nthree"
        await pilot.press("alt+f", "alt+f", "alt+f")
        assert text.cursor_location == (1, 5)
        await pilot.press("alt+b", "alt+backspace")
        assert text.text == "ne three"
        await pilot.press("tab")
        assert form.focused.id == "save"
        await pilot.press("right")                      # arrows between the buttons
        assert form.focused.id == "cancel"
        await pilot.press("left")
        assert form.focused.id == "save"
    drive(settings, [], check)


def test_reschedule(settings):
    """alt+arrows move the selected event, shift+arrows its end."""
    async def check(app, pilot, _):
        await pilot.press("right", "d", "down")         # Review 14:30-15:30
        await pilot.press("alt+down", "shift+down", "shift+down")
        review = app.store.resolve("review")
        assert review.start == datetime(2026, 12, 22, 14, 45)
        assert review.duration == timedelta(minutes=90)
        assert app.selected().event.title == "Review"
        await pilot.press("shift+up", "shift+up", "shift+up", "shift+up", "shift+up",
                          "shift+up")                   # can't go below 15 min
        assert app.store.resolve("review").duration == timedelta(minutes=15)
        await pilot.press("v", "up", "alt+up", "alt+up")   # one occurrence, by a line
        group = app.store.resolve("group")
        assert datetime(2026, 12, 22, 14) in group.exdates
        moved = app.selected().event
        assert moved.uid != group.uid and not moved.rrule
        assert moved.start == datetime(2026, 12, 22, 13, 30)
        assert app.store.get(moved.uid).start == datetime(2026, 12, 22, 13, 30)
    drive(settings, [], check)


def test_keymap(settings):
    settings.keys = {"calendar.later": "ctrl+down", "edit.forward-char": "ctrl+l",
                     "no.such": "z"}

    async def check(app, pilot, _):
        assert any("no.such" in str(n.message) for n in app._notifications)
        await pilot.press("right", "d", "down", "alt+down")
        assert app.store.resolve("review").start == datetime(2026, 12, 22, 14, 30)
        await pilot.press("ctrl+down")
        assert app.store.resolve("review").start == datetime(2026, 12, 22, 14, 45)
        await pilot.press("question_mark")
        assert "calendar.later" in app.screen.body and "ctrl+down" in app.screen.body
        await pilot.press("escape", "n", *"ab", "home", "ctrl+f")
        assert app.screen.focused.cursor_position == 0
        await pilot.press("ctrl+l")
        assert app.screen.focused.cursor_position == 1
    drive(settings, [], check)


def test_days_and_attendance(settings):
    with Store(settings.database) as store:
        store.save(Event("Vacation", datetime(2026, 12, 21), TZ, all_day=True,
                         duration=timedelta(days=12), meta={"attend": "yes 8"}))

    async def check(app, pilot, _):
        assert "Vacation ⑧" in text_of(app)
        await pilot.press("right", "d")                 # Tue: Vacation, Group, Review
        out = text_of(app)
        assert "day 2/12" in out and "Mon 21 Dec – Fri 01 Jan" in out
        assert app.selected().event.title == "Vacation"
        await pilot.press("enter")
        assert "2026-12-21 – Fri 2027-01-01" in str(app.screen.query_one("#detail").content)
        await pilot.press("escape", "down")             # Group meeting, weekly, ③
        await pilot.press("a")
        group = app.store.resolve("group")
        assert group.meta == {"attend": "3", "attend.20261222T1400": "no"}
        assert "Group meeting ③" not in text_of(app)
        await pilot.press("a", "plus", "equals_sign", "minus")
        assert app.store.resolve("group").meta["attend.20261222T1400"] == "yes 4"
        assert "Group meeting ④" in text_of(app)
        assert app.selected().event.title == "Group meeting"
        await pilot.press("v")                          # the all-day row of the timeline
        await pilot.press("up")
        assert "▪ Vacation ⑧" in text_of(app, "#pinned")
        await pilot.press("N")
        form = app.screen
        assert form.query_one("#f-start").value == "2026-12-22"
        form.query_one("#f-title").value = "Conference"
        form.query_one("#f-duration").value = "2026-12-24"
        await pilot.press("ctrl+s")
        await pilot.pause()
        conf = app.store.resolve("conference")
        assert conf.all_day and conf.duration == timedelta(days=3)
    drive(settings, [], check)


def test_scroll_bar_only_on_overflow(settings):
    """Nothing scrolls when everything fits, also after switching layouts."""
    with Store(settings.database) as store:
        store.save(Event("Late", datetime(2026, 12, 22, 22), TZ))   # timeline 14:00-24:00

    for height in (24, 31, 40, 47):
        async def check(app, pilot, _):
            scroll = app.query_one(VerticalScroll)

            async def fits(what):
                await pilot.pause()
                assert not scroll.show_vertical_scrollbar, (height, what)

            await fits("week list")
            await pilot.press("v", "v", "down")
            await fits("week list after the timeline")
            await pilot.press("m")
            await fits("month")
            await pilot.press("right", "d", "down")      # Tue: 14:00 on
            await fits("day list")
            await pilot.press("v")
            if height >= 44:      # 40 lines of timeline and the pinned all-day row
                await fits("day timeline")
            else:
                assert scroll.show_vertical_scrollbar
            await pilot.press("v", "up")
            await fits("day list after the timeline")
        drive(settings, [], check, size=(140, height))


def test_remove_dialog(settings):
    async def check(app, pilot, _):
        await pilot.press("right", "x")                 # Group meeting repeats
        buttons = [b.id for b in app.screen.query("Button")]
        assert buttons == ["one", "series", "keep"] and app.screen.focused.id == "one"
        await pilot.press("right")
        assert app.screen.focused.id == "series"
        await pilot.press("down")
        assert app.screen.focused.id == "keep"
        await pilot.press("left", "up")
        assert app.screen.focused.id == "one"
        await pilot.press("escape", "x", "enter")       # the default: this occurrence
        await pilot.pause()
        group = app.store.resolve("group")
        assert datetime(2026, 12, 22, 14) in group.exdates and not group.deleted
        await pilot.press("d", "x", "enter")            # day view: Review alone, removed
        await pilot.pause()
        assert "Review" not in [e.title for e in app.store.events()]
        await pilot.press("m", "x")
        assert not isinstance(app.screen, ChoiceScreen)  # nothing shows as selected there
    drive(settings, [], check)


def test_meet(settings):
    from timeless.model import Entry, Scheduling
    from timeless.tui import EntriesScreen, EntryFormScreen, MeetScreen, SchedulingsScreen
    with Store(settings.database) as store:
        sched = store.save_scheduling(Scheduling("Kickoff", date(2026, 12, 22),
                                                 date(2026, 12, 24), TZ))
        store.save_entry(sched.uid, Entry("Alice", "free 2026-12-22 13:00-16:00"))

    async def check(app, pilot, _):
        await pilot.press("M")
        assert isinstance(app.screen, SchedulingsScreen)
        assert "Kickoff" in text_of(app, "#items") and "me, Alice" in text_of(app, "#items")
        await pilot.press("enter")
        assert isinstance(app.screen, MeetScreen)
        grid = text_of(app, "#grid")
        assert "Tue 22" in grid and "Wed 23" in grid and "Mon 21" not in grid
        assert "13:00  2/2" in grid and "09:00  1/2" in grid
        assert "14:00  1+1/2 ~me" in grid              # the group meeting: you maybe
        assert "09:00  1/2 ?Alice" in grid
        await pilot.press("o")
        assert "Group meeting" in text_of(app, "#grid")
        await pilot.press("d")
        assert app.screen.view == "day"
        for _ in range(10):                             # 09:00 to 14:00
            await pilot.press("down")
        slot = text_of(app, "#slot")
        assert "Tue 2026-12-22 14:00" in slot and "free: Alice" in slot
        assert "maybe: me (Group meeting ③)" in slot

        # Bob writes; read the text into constraints, then save
        await pilot.press("n")
        assert isinstance(app.screen, EntryFormScreen)
        await pilot.click("#f-subject")
        await pilot.press(*"Bob")
        app.screen.query_one("#f-source").load_text("busy Tuesday 2pm EST but otherwise free")
        await pilot.press("ctrl+r")
        assert app.screen.query_one("#f-elements").text == \
            "free all\nbusy 2026-12-22 14:00-15:00"
        assert app.screen.query_one("#f-tz").value == "America/New_York"
        await pilot.press("ctrl+s")
        assert isinstance(app.screen, MeetScreen)
        assert "busy: Bob (#2)" in text_of(app, "#slot")

        # Bob meant Pacific: change the entry's zone afterwards
        await pilot.press("L")
        assert isinstance(app.screen, EntriesScreen)
        assert "#2 Bob" in text_of(app, "#items")
        await pilot.press("down", "e")
        tz = app.screen.query_one("#f-tz")
        tz.value = "America/Los_Angeles"
        await pilot.press("ctrl+s")
        assert "America/Los_Angeles" in text_of(app, "#items")
        await pilot.press("escape")
        assert isinstance(app.screen, MeetScreen) and "busy: Bob" not in text_of(app, "#slot")

        # book it: your calendar changes, and so do you
        await pilot.press("up", "up", "enter")          # 13:00
        assert isinstance(app.screen, FormScreen)
        assert app.screen.query_one("#f-title").value == "Kickoff"
        await pilot.press("ctrl+s")
        assert isinstance(app.screen, MeetScreen)
        assert "busy: me" in text_of(app, "#slot")
        await pilot.press("m")
        assert "22" in text_of(app, "#grid")
        await pilot.press("escape", "escape")
        assert not isinstance(app.screen, (MeetScreen, SchedulingsScreen))

    drive(settings, [], check)


def test_new_scheduling(settings):
    from timeless.tui import MeetScreen

    async def check(app, pilot, _):
        await pilot.press("M", "n")
        assert isinstance(app.screen, FormScreen)
        await pilot.press(*"Retreat")
        app.screen.query_one("#f-bounds").load_text("weekdays 10am-noon")
        await pilot.press("ctrl+s")
        assert isinstance(app.screen, MeetScreen)
        assert app.screen.sched.bounds == "free weekdays 10:00-12:00"
        assert "10:00  1/1" in text_of(app, "#grid")

    drive(settings, [], check)
