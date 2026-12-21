from datetime import datetime, timedelta, timezone

import pytest

from fakehttp import FakeHTTP
from timeless import when2meet
from timeless.config import Settings
from timeless.endpoints.when2meet import When2meetEndpoint
from timeless.model import Event

URL = "https://www.when2meet.com/?123456-AbCdE"
T0 = int(datetime(2027, 1, 4, 14, 0, tzinfo=timezone.utc).timestamp())  # 09:00 New York


def page(n=8):
    slots = "".join(f"TimeOfSlot[{i}]={T0 + 900 * i};\n" for i in range(n))
    people = ("PeopleNames[0] = 'Alice';PeopleIDs[0] = 11;\n"
              "PeopleNames[1] = 'Bob O\\'Neil';PeopleIDs[1] = 22;\n")
    avail = "".join(f"AvailableAtSlot[{i}].push(11);\n" for i in range(n))
    avail += "".join(f"AvailableAtSlot[{i}].push(22);\n" for i in range(2, 6))
    return f"<html><head><title>Planning - When2meet</title></head><script>{slots}{people}{avail}</script>"


def test_parse_and_best():
    poll = when2meet.parse(page(), URL)
    assert poll.event_id == "123456" and poll.title == "Planning"
    assert poll.people == {"11": "Alice", "22": "Bob O'Neil"}
    assert poll.slot_seconds == 900
    top = when2meet.best(poll)[0]
    assert top.names == ["Alice", "Bob O'Neil"]
    assert (top.start.hour, top.start.minute, top.end.hour) == (14, 30, 15)


def test_bad_pages():
    with pytest.raises(ValueError):
        when2meet.parse("<html></html>", URL)
    with pytest.raises(ValueError):
        when2meet.parse("TimeOfSlot[0]=345600;", URL)
    with pytest.raises(ValueError):
        when2meet.event_id("https://www.when2meet.com/")


def test_fill(store, now, tmp_path):
    TZ = "America/New_York"
    store.save(Event(title="Busy", start=datetime(2027, 1, 4, 9, 30), tz=TZ,
                     duration=timedelta(minutes=30)))
    store.save(Event(title="Holiday", start=datetime(2027, 1, 4), tz=TZ, all_day=True,
                     duration=timedelta(days=1)))
    http = FakeHTTP({URL: page(), "https://www.when2meet.com/ProcessLogin.php": "98765",
                     "https://www.when2meet.com/SaveTimes.php": ""})
    s = Settings(database=tmp_path / "t.db", timezone=TZ)
    ep = When2meetEndpoint("w", {"type": "when2meet", "url": URL, "name": "Me",
                                 "busy": "not is:all-day", "direction": "push"}, s, http)
    ep.push(store, now)
    login, saved = http.requests[-2], http.requests[-1]
    assert login[2]["name"] == "Me" and login[2]["id"] == "123456"
    assert saved[2]["person"] == "98765"
    assert saved[2]["availability"] == "11001111"
    assert saved[2]["slots"].split(",")[0] == str(T0)


def test_attendance_and_importance(store):
    TZ = "America/New_York"
    store.save(Event(title="Info", start=datetime(2027, 1, 4, 9), tz=TZ,
                     duration=timedelta(minutes=30), meta={"attend": "no"}))
    store.save(Event(title="Optional", start=datetime(2027, 1, 4, 9, 30), tz=TZ,
                     duration=timedelta(minutes=30), meta={"attend": "2"}))
    store.save(Event(title="Must", start=datetime(2027, 1, 4, 10, 15), tz=TZ,
                     duration=timedelta(minutes=15), meta={"attend": "8"}))
    poll = when2meet.parse(page(), URL)
    events = store.events()
    assert "".join(when2meet.slot_states(poll, events)) == "..##.#.."
    assert "".join(when2meet.slot_states(poll, events, 3)) == "..--.#.."
    assert when2meet.free_slots(poll, events, 3) == [True] * 5 + [False] + [True] * 2
