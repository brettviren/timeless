from datetime import datetime

from timeless.meta import nest, parse_indico, parse_zoom
from timeless.model import Event
from timeless.render import Renderer, context

TZ = "America/New_York"


def ev(**meta):
    return Event(title="T", start=datetime(2027, 1, 5, 14), tz=TZ, meta=meta)


def test_nest():
    assert nest({"zoom": "z", "zoom.id": "1", "a.b.c": "2"}) == \
        {"zoom": {"value": "z", "id": "1"}, "a": {"b": {"c": "2"}}}


def test_parse_urls():
    assert parse_zoom("https://x.zoom.us/j/123?pwd=p")["zoom.id"] == "123"
    assert parse_indico("https://indico.cern.ch/event/1234/timetable/") == {
        "indico.url": "https://indico.cern.ch/event/1234/timetable/",
        "indico.server": "https://indico.cern.ch", "indico.event": "1234"}


def test_zoom_templates():
    r = Renderer()
    e = ev(**{"zoom.id": "123", "zoom.pwd": "p"})
    assert r.render("zoom-url", context(e, TZ)) == "https://zoom.us/j/123?pwd=p"
    assert r.render("zoom-app", context(e, TZ)) == \
        "zoommtg://zoom.us/join?action=join&confno=123&pwd=p"
    assert r.render("zoom-url", context(ev(), TZ)) == ""


def test_join_prefers_zoom():
    r = Renderer()
    assert r.render("join", context(ev(url="u", **{"zoom.id": "1"}), TZ)) == \
        "https://zoom.us/j/1"
    assert r.render("join", context(ev(url="u"), TZ)) == "u"


def test_user_templates(tmp_path):
    (tmp_path / "mine.j2").write_text("{{ title }} at {{ start.strftime('%H:%M') }}")
    r = Renderer([tmp_path], {"inline": "{{ m.phone }}"})
    assert {"mine", "inline", "oneline"} <= set(r.names())
    assert r.render("mine", context(ev(), "UTC")) == "T at 19:00"
    assert r.render("inline", context(ev(phone="555"), TZ)) == "555"


def test_days_and_weight():
    from datetime import date, timedelta

    from timeless.model import Occurrence
    vac = Event(title="Vacation", start=datetime(2027, 1, 4), tz=TZ, all_day=True,
                duration=timedelta(days=12), meta={"attend": "yes 8"})
    occ = Occurrence(vac, vac.aware_start)
    ctx = context(occ, TZ, day=date(2027, 1, 6))
    assert (ctx["days"], ctx["day_of"], ctx["weight"]) == (12, 3, "⑧")
    assert ctx["last_day"] == date(2027, 1, 15)
    assert context(occ, TZ)["day_of"] == 0
    r = Renderer()
    assert r.render("tui-day", context(occ, TZ, day=date(2027, 1, 6))).startswith(
        "day 3/12     Vacation ⑧")
    assert "Mon 2027-01-04 – Fri 2027-01-15 (12d)" in r.render("detail", ctx)
    vac.meta["attend"] = "no 8"
    assert context(occ, TZ)["weight"] == ""
