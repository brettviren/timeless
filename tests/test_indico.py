from datetime import datetime, timedelta

from fakehttp import FakeHTTP
from timeless.config import Settings
from timeless.endpoints.indico import IndicoEndpoint, from_indico, import_url

TZ = "America/New_York"
SERVER = "https://indico.example.org"


def item(id, title, day, time="16:00:00", end="17:30:00", **kw):
    return dict(id=id, title=title, categoryId=42, url=f"{SERVER}/event/{id}/",
                startDate={"date": day, "time": time, "tz": "Europe/Zurich"},
                endDate={"date": day, "time": end, "tz": "Europe/Zurich"}, **kw)


def test_from_indico():
    f = from_indico(item("7", "Collab", "2026-12-22", room="4-3-006", location="CERN",
                         description="<p>Join <a href=\"https://cern.zoom.us/j/99\">"
                                     "https://cern.zoom.us/j/99</a></p>"), SERVER)
    assert f["start"] == datetime(2026, 12, 22, 16) and f["tz"] == "Europe/Zurich"
    assert f["duration"] == timedelta(minutes=90)
    assert f["location"] == "4-3-006 (CERN)"
    assert f["meta"]["zoom.id"] == "99" and f["meta"]["indico.event"] == "7"
    assert f["meta"]["indico.category"] == "42"


def test_pull_category(store, now, tmp_path):
    http = FakeHTTP({f"{SERVER}/export/categ/42.json": {"results": [
        item("1", "Weekly", "2026-12-22"), item("2", "Workshop", "2027-01-10")]}})
    s = Settings(database=tmp_path / "t.db", timezone=TZ)
    ep = IndicoEndpoint("ind", {"type": "indico", "server": SERVER, "categories": [42],
                                "api_token": "tok", "tags": ["dune"]}, s, http)
    rep = ep.pull(store, now)
    assert len(rep.created) == 2
    assert http.requests[0][3] == {"Authorization": "Bearer tok"}
    ev = store.resolve("weekly")
    assert ev.origin == "ind" and ev.tags == {"dune"}
    assert ep.pull(store, now).unchanged == 2

    # changed in Indico, and one removed
    http.routes[f"{SERVER}/export/categ/42.json"] = {"results": [
        item("1", "Weekly (moved)", "2026-12-23")]}
    rep = ep.pull(store, now)
    assert rep.updated == [ev.uid] and len(rep.deleted) == 1
    assert store.get(ev.uid).start == datetime(2026, 12, 23, 16)
    assert store.resolve("workshop", deleted=True).deleted


def test_import_url(store, tmp_path):
    http = FakeHTTP({f"{SERVER}/export/event/5.json": {"results": [item("5", "Talk", "2027-02-01")]}})
    s = Settings(database=tmp_path / "t.db", timezone=TZ, endpoints={
        "myind": {"type": "indico", "server": SERVER, "api_token": "t"}})
    ev = import_url(f"{SERVER}/event/5/timetable/", s, store, {"talks"}, http)
    assert ev.title == "Talk" and ev.origin == "myind" and ev.tags == {"talks"}
    assert http.requests[0][3] == {"Authorization": "Bearer t"}
