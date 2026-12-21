from datetime import datetime, timedelta

from timeless.config import Settings
from timeless.endpoints.org import OrgEndpoint, parse_org
from timeless.model import Event
from timeless.sync import run

TZ = "America/New_York"


def settings(tmp_path, **cfg):
    cfg = {"type": "org", "path": str(tmp_path / "a.org"), **cfg}
    return Settings(database=tmp_path / "t.db", timezone=TZ, endpoints={"org": cfg})


def test_parse_org():
    text = """#+TITLE: x
* TODO [#A] Call plumber :home:
  SCHEDULED: <2026-12-22 Tue 8:30>
  :LOGBOOK:
  - note <2020-01-01 Wed>
  :END:
  Leaky sink.
** Trip
<2027-01-02 Sat>--<2027-01-04 Mon>
* Weekly <2027-01-05 Tue 14:00-15:30 +2w>
:PROPERTIES:
:ID: abc
:zoom.id: 42
:END:
* No time here
"""
    plumber, trip, weekly, none = parse_org(text)
    assert plumber.title == "Call plumber"
    assert plumber.body == "Leaky sink."
    [s] = plumber.stamps
    assert s.start == datetime(2026, 12, 22, 8, 30) and not s.all_day
    assert trip.stamps[0].all_day and trip.stamps[0].end == datetime(2027, 1, 5)
    assert weekly.title == "Weekly" and weekly.props == {"ID": "abc", "zoom.id": "42"}
    assert weekly.stamps[0].rrule() == "FREQ=WEEKLY;INTERVAL=2"
    assert weekly.stamps[0].end - weekly.stamps[0].start == timedelta(minutes=90)
    assert none.stamps == []


def test_push_pull_roundtrip(store, now, tmp_path):
    s = settings(tmp_path)
    simple = store.save(Event(title="Weekly", start=datetime(2026, 12, 22, 14), tz=TZ,
                              rrule="FREQ=WEEKLY", meta={"zoom.id": "42"}))
    fancy = store.save(Event(title="Fancy", start=datetime(2026, 12, 21, 10), tz=TZ,
                             rrule="FREQ=WEEKLY;BYDAY=MO,WE"))
    run(store, s, now)
    text = (tmp_path / "a.org").read_text()
    assert "<2026-12-22 Tue 14:00-15:00 +1w>" in text
    assert text.count("Fancy") == 1 and "<2026-12-23 Wed 10:00-11:00>" in text

    # a second sync changes nothing
    reports = run(store, s, now)
    assert all(r.unchanged == 2 and not r.created + r.updated + r.deleted for r in reports)

    # edit in org: move the simple one, rename fancy, add one, delete none
    text = text.replace("<2026-12-22 Tue 14:00-15:00 +1w>", "<2026-12-22 Tue 15:00-16:00 +1w>")
    text = text.replace("* Fancy", "* Fancier")
    text += "\n* New thing\n<2026-12-30 Wed>\n"
    (tmp_path / "a.org").write_text(text)
    pull, push = run(store, s, now)
    assert len(pull.created) == 1 and len(pull.updated) == 2
    assert store.get(simple.uid).start == datetime(2026, 12, 22, 15)
    got = store.get(fancy.uid)
    assert got.title == "Fancier" and got.rrule == "FREQ=WEEKLY;BYDAY=MO,WE"
    new = store.resolve("new thing")
    assert new.all_day and "TIMELESS_UID: " + new.uid in (tmp_path / "a.org").read_text()

    # deleting a heading removes the event
    text = (tmp_path / "a.org").read_text()
    start = text.index("* New thing")
    (tmp_path / "a.org").write_text(text[:start])
    pull, _ = run(store, s, now)
    assert pull.deleted == [new.uid]
    assert store.get(new.uid).deleted


def test_pull_only_never_writes(store, now, tmp_path):
    s = settings(tmp_path, direction="pull")
    (tmp_path / "a.org").write_text("* Thing\n<2026-12-22 Tue 10:00>\n")
    store.save(Event(title="Other", start=datetime(2026, 12, 23, 9), tz=TZ))
    run(store, s, now)
    assert (tmp_path / "a.org").read_text() == "* Thing\n<2026-12-22 Tue 10:00>\n"
    assert store.resolve("thing").start == datetime(2026, 12, 22, 10)
    assert OrgEndpoint("org", s.endpoints["org"], s).wanted == {"pull"}


def test_routing_and_redaction(store, now, tmp_path):
    s = settings(tmp_path, push="work or personal", redact="personal", tags=["org"])
    store.nest_tag("dune", "work")
    store.save(Event(title="DUNE call", start=datetime(2026, 12, 22, 9), tz=TZ, tags={"dune"}))
    store.save(Event(title="Doctor", start=datetime(2026, 12, 22, 11), tz=TZ,
                     tags={"personal"}, location="Clinic"))
    store.save(Event(title="Untagged", start=datetime(2026, 12, 22, 13), tz=TZ))
    run(store, s, now)
    text = (tmp_path / "a.org").read_text()
    assert "* DUNE call" in text and "TIMELESS_TAGS: dune" in text
    assert "Doctor" not in text and "Clinic" not in text and "* Busy" in text
    assert "Untagged" not in text

    # edits to a redacted copy are ignored; deleting it just re-creates it
    (tmp_path / "a.org").write_text(text.replace("* Busy", "* Hacked"))
    pull, push = run(store, s, now)
    assert store.resolve("doctor").title == "Doctor"
    assert any("redacted" in n for n in pull.notes)
    assert "* Busy" in (tmp_path / "a.org").read_text()

    # a new heading is adopted: origin and endpoint tags
    with open(tmp_path / "a.org", "a") as f:
        f.write("\n* From org\n<2026-12-23 Wed 10:00>\n")
    run(store, s, now)
    ev = store.resolve("from org")
    assert ev.origin == "org" and ev.tags == {"org"}
    assert "From org" in (tmp_path / "a.org").read_text()  # origin is always pushed back


def test_endpoint_attend_default(store, now, tmp_path):
    (tmp_path / "a.org").write_text("* Seminar <2027-01-05 Tue 14:00>\n")
    run(store, settings(tmp_path, direction="pull", attend="no"), now)
    [ev] = store.events()
    assert ev.meta == {"attend": "no"}
    ev.meta["attend"] = "no 2"
    store.save(ev)
    run(store, settings(tmp_path, direction="pull", attend="no"), now)
    assert store.events()[0].meta == {"attend": "no 2"}
