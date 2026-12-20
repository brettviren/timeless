from datetime import datetime, time, timedelta

import pytest

from timeless.timeparse import format_duration, parse_duration, parse_time, parse_when

NOW = datetime(2026, 12, 21, 9, 0)  # a Monday


@pytest.mark.parametrize("text,expect,has_time", [
    ("2026-12-25", datetime(2026, 12, 25), False),
    ("2026-12-25 14:30", datetime(2026, 12, 25, 14, 30), True),
    ("2026-12-25T14:30", datetime(2026, 12, 25, 14, 30), True),
    ("14:00", datetime(2026, 12, 21, 14), True),
    ("2pm", datetime(2026, 12, 21, 14), True),
    ("today", datetime(2026, 12, 21), False),
    ("tomorrow 9am", datetime(2026, 12, 22, 9), True),
    ("mon", datetime(2026, 12, 21), False),
    ("next mon", datetime(2026, 12, 28), False),
    ("friday 10:30", datetime(2026, 12, 25, 10, 30), True),
    ("+2d", datetime(2026, 12, 23), False),
    ("+1w 8:00", datetime(2026, 12, 28, 8), True),
])
def test_parse_when(text, expect, has_time):
    assert parse_when(text, NOW) == (expect, has_time)


def test_parse_when_bad():
    with pytest.raises(ValueError):
        parse_when("not a date at all", NOW)


def test_parse_time():
    assert parse_time("noon") == time(12)
    assert parse_time("12am") == time(0)
    assert parse_time("7") is None
    assert parse_time("25:00") is None


@pytest.mark.parametrize("text,minutes", [
    ("45", 45), ("90m", 90), ("1h", 60), ("1h30m", 90), ("1:15", 75), ("2d", 2880),
])
def test_duration(text, minutes):
    td = parse_duration(text)
    assert td == timedelta(minutes=minutes)
    assert parse_duration(format_duration(td)) == td


def test_duration_bad():
    with pytest.raises(ValueError):
        parse_duration("soon")
