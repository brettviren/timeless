from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from timeless import meetform
from timeless.store import Store

TZ = "America/New_York"
NOW = datetime(2027, 1, 4, 9, tzinfo=ZoneInfo(TZ))


def test_scheduling_and_entries(tmp_path):
    with Store(tmp_path / "f.db") as store:
        fields = meetform.blank_scheduling(date(2027, 1, 4), date(2027, 1, 8), TZ)
        with pytest.raises(ValueError, match="title"):
            meetform.save_scheduling(store, None, fields, NOW)
        fields.update(title="Kickoff", last="fri", bounds="weekdays 10am-4pm\nbusy wed")
        sched = meetform.save_scheduling(store, None, fields, NOW)
        assert sched.last == date(2027, 1, 8)
        assert sched.bounds == "free weekdays 10:00-16:00\nbusy wed"
        assert meetform.scheduling_values(sched)["length"] == "1h"

        # a new entry: one for each person the text names
        new = meetform.blank_entry(date(2027, 1, 4), "Carol")
        new["source"] = "free Monday. Bob: busy Tuesday CET"
        elements, tz, notes = meetform.read_fields(store, sched, new, NOW, TZ)
        assert elements == "free 2027-01-04" and any("Carol, Bob" in n for n in notes)
        saved, _ = meetform.save_entry(store, sched, None, new, NOW, TZ)
        assert [(e.subject, e.tz, e.elements) for e in saved] == [
            ("Carol", "", "free 2027-01-04"), ("Bob", "Europe/Berlin", "busy 2027-01-05")]

        # changed text is read again; changed constraints win over it
        carol = saved[0]
        fields = meetform.entry_values(carol)
        fields["source"] = "free Thursday afternoon"
        meetform.save_entry(store, sched, carol, fields, NOW, TZ)
        assert store.entries(sched.uid)[0].elements == "free 2027-01-07 12:00-17:00"
        fields = meetform.entry_values(store.entries(sched.uid)[0])
        fields.update(source="whatever", elements="busy all", tz="Asia/Tokyo")
        meetform.save_entry(store, sched, store.entries(sched.uid)[0], fields, NOW, TZ)
        carol = store.entries(sched.uid)[0]
        assert (carol.elements, carol.tz, carol.source) == ("busy all", "Asia/Tokyo", "whatever")
        fields = meetform.entry_values(carol)
        fields["elements"] = "sometimes"
        with pytest.raises(ValueError):
            meetform.save_entry(store, sched, carol, fields, NOW, TZ)
