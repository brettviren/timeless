import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("textual")

from timeless.config import Settings  # noqa: E402
from timeless.model import Event  # noqa: E402
from timeless.store import Store  # noqa: E402
from timeless.tui import EventScreen, FormScreen, TextScreen, TimelessTUI  # noqa: E402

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
        assert "@ Rm 1" in out and "skip for Review" in out and "importance 3" in out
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
        out = text_of(app)
        assert "08:00" in out and ":15" in out and "Group" in out and "Revi" in out
        heading = str(app.query_one("#heading").content)
        assert "08:00–16:00, 15 min a line" in heading
        await pilot.press("J", "J", "J")
        assert app.window == 11 * 60
        assert "10:00" not in text_of(app) and "18:00" in text_of(app)
        await pilot.press("K")
        assert app.window == 10 * 60
        await pilot.press("v")
        assert ":15" not in text_of(app)
    drive(settings, [], check)


def test_timeline_follows_and_falls_back(settings):
    async def check(app, pilot, _):
        await pilot.press("v", "right", "d")
        assert "↑ 1 earlier" not in text_of(app)
        await pilot.press("K", "K", "K", "K", "K", "K", "K", "K")
        assert app.window == 0 and "↓ 2 later" in text_of(app)
        await pilot.press("down")                       # Review at 14:30: scrolled to
        assert app.window == 7 * 60
    drive(settings, [], check)

    async def short(app, pilot, _):
        await pilot.press("v")
        assert "list: too short" in str(app.query_one("#heading").content)
        assert ":15" not in text_of(app) and "Group" in text_of(app)
    drive(settings, [], short, size=(140, 10))
