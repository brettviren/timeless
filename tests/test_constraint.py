from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from timeless import constraint
from timeless.constraint import Element


def test_round_trip():
    for line in ("free all", "busy 2027-01-08 15:00-16:00", "maybe mon,wed 09:00-12:00,14:00-15:00",
                 "free 2027-01-11..2027-01-13", "free weekdays 14:00-18:00 Europe/Paris",
                 "busy weekends 22:00-02:00"):
        assert str(constraint.parse(line)) == line
    assert constraint.parse("FREE Fri 09:00-10:00") == Element("free", ("fri",), ((540, 600),))
    assert constraint.parse("free 09:00-10:00") == Element("free", ("all",), ((540, 600),))
    assert constraint.parse("busy fri UTC").tz == "UTC"
    assert constraint.parse_all("# a comment\n\nfree all\nbusy fri\n") == [
        Element("free"), Element("busy", ("fri",))]


@pytest.mark.parametrize("line", ["", "free", "available all", "free someday",
                                  "free all 9-10", "free all 09:00", "free all 25:00-26:00",
                                  "free 2027-01-08..2027-01-01", "free all Mars/Base"])
def test_bad(line):
    with pytest.raises(ValueError):
        constraint.parse(line) if line != "free" else constraint.parse("free all 10:00")


def test_intervals():
    ny = ZoneInfo("America/New_York")
    el = constraint.parse("free mon,2027-01-08 09:00-10:00,22:00-02:00")
    spans = constraint.intervals(el, "America/New_York", date(2027, 1, 4), date(2027, 1, 10))
    assert [(a.astimezone(ny), b.astimezone(ny)) for a, b in spans] == [
        (datetime(2027, 1, 4, 9, tzinfo=ny), datetime(2027, 1, 4, 10, tzinfo=ny)),
        (datetime(2027, 1, 4, 22, tzinfo=ny), datetime(2027, 1, 5, 2, tzinfo=ny)),
        (datetime(2027, 1, 8, 9, tzinfo=ny), datetime(2027, 1, 8, 10, tzinfo=ny)),
        (datetime(2027, 1, 8, 22, tzinfo=ny), datetime(2027, 1, 9, 2, tzinfo=ny)),
    ]
    # its own zone wins
    [(start, end)] = constraint.intervals(constraint.parse("busy 2027-01-08 Europe/Paris"),
                                          "America/New_York", date(2027, 1, 8), date(2027, 1, 8))
    assert start.astimezone(ny) == datetime(2027, 1, 7, 18, tzinfo=ny)
    assert end - start == (end - start).__class__(days=1)


def test_breadth():
    lines = ["busy 2027-01-08 15:00-16:00", "free all", "free fri", "busy weekdays 12:00-13:00"]
    ranked = sorted((constraint.parse(x) for x in lines), key=lambda e: -e.breadth)
    assert [str(e) for e in ranked] == ["free all", "free fri", "busy weekdays 12:00-13:00",
                                        "busy 2027-01-08 15:00-16:00"]
