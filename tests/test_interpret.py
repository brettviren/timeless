from datetime import date

import pytest

from timeless.interpret import Context, interpret

# a scheduling over two weeks, written on its first day (a Monday)
CTX = Context(ref=date(2027, 1, 4), first=date(2027, 1, 4), last=date(2027, 1, 15),
              names=("Alice", "Bob"), yours="America/New_York")


def read(text, ctx=CTX):
    return {r.subject: [str(e) for e in r.elements] for r in interpret(text, ctx)}


@pytest.mark.parametrize("text, said", [
    ("Alice is free from 2-4pm on Friday", {"Alice": ["free 2027-01-08 14:00-16:00"]}),
    # broad first, so that the narrow one wins
    ("Bob is busy Friday, 3pm but otherwise available",
     {"Bob": ["free all", "busy 2027-01-08 15:00-16:00"]}),
    ("Bob is free at 3pm each weekend day", {"Bob": ["free weekends 15:00-16:00"]}),
    ("I'm free all week except Tuesday morning",
     {None: ["free all", "busy 2027-01-05 09:00-12:00"]}),
    ("free Monday, busy Tuesday", {None: ["free 2027-01-04", "busy 2027-01-05"]}),
    ("afternoons are fine except Thursday",
     {None: ["free all 12:00-17:00", "busy 2027-01-07 12:00-17:00"]}),
    ("available Jan 12th 9-5, not before 10 on the 13th",
     {None: ["free 2027-01-12 09:00-17:00", "busy 2027-01-13 00:00-10:00"]}),
    ("I'm traveling Jan 6-8 but can make any time on the 11th or 12th",
     {None: ["busy 2027-01-06..2027-01-08", "free 2027-01-11,2027-01-12"]}),
    ("I could do the week of Jan 11, if need be Monday at 3pm",
     {None: ["free 2027-01-11..2027-01-17", "maybe 2027-01-04 15:00-16:00"]}),
    ("Fridays are bad. Tuesdays and Thursdays 10-11:30 work",
     {None: ["busy fri", "free tue,thu 10:00-11:30"]}),
    ("Tomorrow after 3pm or next Friday before noon",
     {None: []}),   # no free or busy word: nothing (but a note)
    ("free tomorrow after 3pm and next Friday before noon",
     {None: ["free 2027-01-05 15:00-24:00", "free 2027-01-08 00:00-12:00"]}),
    ("I'm not available on 1/7", {None: ["busy 2027-01-07"]}),
    ("Wednesday between 11 and 1 is ok", {None: ["free 2027-01-06 11:00-13:00"]}),
    ("I am flexible", {None: ["free all"]}),
])
def test_read(text, said):
    assert read(text) == said


def test_subjects_and_zones():
    found = interpret("Alice: free Friday 9-5 CET. She is busy Monday.\n\n"
                      "Bob can't make Tuesday 2pm (Pacific time)", CTX)
    alice, bob = found
    assert (alice.subject, alice.tz) == ("Alice", "Europe/Berlin")
    assert [str(e) for e in alice.elements] == ["free 2027-01-08 09:00-17:00", "busy 2027-01-04"]
    assert (bob.subject, bob.tz) == ("Bob", "America/Los_Angeles")
    assert [str(e) for e in bob.elements] == ["busy 2027-01-05 14:00-15:00"]
    # several zones: each element keeps its own
    [mixed] = interpret("free Monday 9am EST, busy Tuesday 9am your time. Also free Wed 10am UTC+2",
                        CTX)
    assert [e.tz for e in mixed.elements] == ["America/New_York", "America/New_York",
                                              "Etc/GMT-2"]


def test_notes():
    [r] = interpret("free Friday at 2", CTX)
    assert any("at 2 read as 14:00" in n for n in r.notes)
    assert any("Fri read as Fri 2027-01-08 (of 2" in n for n in r.notes)
    [r] = interpret("Monday 2pm", CTX)
    assert r.elements == [] and any("no free or busy word" in n for n in r.notes)


def test_mail():
    text = """Sounds good, Wednesday at 2pm works for me!

On Mon, Jan 4, 2027 at 9:12 AM Eve Smith <eve@example.org> wrote:
Hi,

Unfortunately Tuesday doesn't work, I'm teaching all day.
> On Sun, Bob wrote:
> I'm free Tuesday
Wed or Thu morning would be best.
--
Eve, Professor of Things
Office hours: Friday 2-4pm free
"""
    assert read(text) == {
        None: ["free 2027-01-06 14:00-15:00"],
        "Eve": ["busy 2027-01-05", "free 2027-01-06,2027-01-07 09:00-12:00"],
    }


def test_afternoon_is_not_after_noon():
    assert read("free Thursday afternoon, and after noon on Friday") == {
        None: ["free 2027-01-07 12:00-17:00", "free 2027-01-08 12:00-24:00"]}


@pytest.mark.parametrize("text, said", [
    ("Not Friday though.", ["busy 2027-01-08"]),
    ("I'm around most of the week, just not Wednesday afternoon",
     ["free all", "busy 2027-01-06 12:00-17:00"]),
    ("I have a conflict 2-3 on Tuesday and Thursday", ["busy 2027-01-05,2027-01-07 14:00-15:00"]),
    ("Let's avoid Monday", ["maybe 2027-01-04"]),
    ("free Monday 2pm and 4pm", ["free 2027-01-04 14:00-15:00", "free 2027-01-04 16:00-17:00"]),
])
def test_more(text, said):
    assert read(text) == {None: said}
