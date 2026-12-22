from datetime import datetime

import pytest

from timeless import color, edit, form, term
from timeless.config import Settings
from timeless.model import Event

TZ = "America/New_York"


def test_parse():
    assert color.parse("#ABC") == "#aabbcc"
    assert color.parse("tomato") == "#d50000"
    assert color.parse(" 4e79a7 ") == "#4e79a7"
    for bad in ("", "#12345", "nope", "#ggg"):
        with pytest.raises(ValueError):
            color.parse(bad)


def test_sources_config_remote_auto():
    got = color.sources(["cli", "a", "b", "c"], {"a": "teal"}, {"b": "#123456", "a": "#000000"})
    assert got["a"] == (color.NAMES["teal"], "config")
    assert got["b"] == ("#123456", "remote")
    assert got["cli"] == (color.PALETTE[0], "auto") and got["c"] == (color.PALETTE[1], "auto")
    # an automatic choice avoids a color another source has
    got = color.sources(["cli", "a"], {"a": color.PALETTE[0]}, {})
    assert got["cli"] == (color.PALETTE[1], "auto")


def test_for_store_and_event_color(store, tmp_path):
    settings = Settings(database=tmp_path / "t.db", timezone=TZ, color="grape",
                        endpoints={"gcal": {"type": "google"}, "org": {"color": "#111111"}})
    store.set_state("gcal", "color", "#9fe1e7")
    store.save(Event("Old", datetime(2026, 12, 22, 9), TZ, origin="indico-gone"))
    colors = color.for_store(settings, store)
    assert colors == {"cli": color.NAMES["grape"], "gcal": "#9fe1e7", "org": "#111111",
                      "indico-gone": color.PALETTE[0]}
    ev = Event("x", datetime(2026, 12, 22, 9), TZ, origin="gcal")
    assert color.of(ev, colors) == "#9fe1e7" and not color.own(ev)
    ev.meta["color"] = "#abcdef"
    assert color.of(ev, colors) == "#abcdef" and color.own(ev)


def test_readable_contrast():
    dark, light = (18, 18, 18), (240, 240, 240)
    for hex_ in ("#0b8043", "#f6bf26", "#3f51b5", "#000000", "#ffffff"):
        for bg in (dark, light):
            assert color.contrast(color.rgb(color.readable(hex_, bg)), bg) >= 4.5
    # already readable colors are kept
    assert color.readable("#f6bf26", dark) == "#f6bf26"
    assert color.text_on("#f6bf26") == "#000000" and color.text_on("#3f51b5") == "#ffffff"


def test_raised():
    dark, light = (18, 18, 18), (240, 240, 240)
    assert color.luminance(color.rgb(color.raised(dark))) > color.luminance(dark)
    assert color.luminance(color.rgb(color.raised(light))) < color.luminance(light)


def test_quantize():
    assert color.quantize256("#ff0000") == 196
    assert color.quantize256("#808080") in (244, 8)
    assert color.quantize16("#ff0000") == 9 and color.quantize16("#000000") == 0


def test_google_ids():
    assert color.google_id("#d50000") == "11"
    assert color.google_id("#e15759") in ("4", "11")
    assert color.google_color("7") == "#039be5" and color.google_color("99") is None


def test_edit_and_form_color(now):
    ev = edit.create("x", edit.Changes(start="2026-12-22 09:00", color="sage"), now, TZ)
    assert ev.meta["color"] == "#33b679"
    with pytest.raises(ValueError):
        edit.apply(ev, edit.Changes(color="bogus"), now)
    edit.apply(ev, edit.Changes(color=""), now)
    assert "color" not in ev.meta
    before = form.values(ev)
    assert form.changes(before, dict(before, color="tomato")).color == "tomato"
    assert form.changes(before, before).color is None


def test_display_escapes():
    d = term.Display(depth="truecolor", background=term.DARK)
    assert d.paint("hi", "#ff0000").startswith("\x1b[38;2;")
    assert term.Display(depth="256").sgr("#ff0000") == "\x1b[38;5;196m"
    assert term.Display(depth="16").sgr("#ff0000") == "\x1b[91m"
    assert term.Display(depth="none").paint("hi", "#ff0000") == "hi"
    assert term.Display(depth="none").swatch("#ff0000") == ""


def test_detect():
    env = {"TERM": "xterm-256color"}
    assert term.detect({}, env, tty=False).depth == "none"
    assert term.detect({"color": "always"}, env, tty=False).depth == "256"
    assert term.detect({}, dict(env, NO_COLOR="1")).depth == "none"
    assert term.detect({}, dict(env, COLORTERM="truecolor"), query=False).depth == "truecolor"
    kitty = term.detect({}, {"TERM": "xterm-kitty"}, query=False)
    assert kitty.kitty and kitty.depth == "truecolor"
    assert not term.detect({"graphics": "never"}, {"TERM": "xterm-kitty"}, query=False).kitty
    assert not term.detect({}, {"TERM": "xterm-kitty", "TMUX": "x"}, query=False).kitty
    assert term.detect({"background": "light"}, env, query=False).background == term.LIGHT
    assert not term.detect({}, dict(env, COLORFGBG="0;15"), query=False).dark
    assert term.detect({}, dict(env, COLORFGBG="15;0"), query=False).dark
    assert term.detect({"background": "#fafafa"}, env, query=False).background == (250, 250, 250)


def test_osc11_reply():
    assert term.parse_osc11("\x1b]11;rgb:ffff/8080/0000\x1b\\") == (255, 128, 0)
    assert term.parse_osc11("\x1b]11;rgb:ff/80/00\x07") == (255, 128, 0)
    assert term.parse_osc11("garbage") is None


def test_kitty_swatch():
    import base64
    import zlib
    d = term.Display(kitty=True)
    first = d.swatch("#3f51b5")
    ident = term.image_id("#3f51b5")
    assert first.startswith(f"\x1b_Ga=T,U=1,q=2,f=32,o=z,i={ident},s=32,v=32,c=2,r=1")
    payload = "".join(part.split(";", 1)[1].split("\x1b")[0]
                      for part in first.split("\x1b_G")[1:])
    assert len(zlib.decompress(base64.b64decode(payload))) == 32 * 32 * 4
    assert first.endswith("\x1b[38;2;63;81;181m" + term.placeholder() + "\x1b[39m")
    second = d.swatch("#3f51b5")   # sent once
    assert "\x1b_G" not in second and term.PLACEHOLDER in second
    big = term.transmit(1, (bytes(range(256)) * 400, 160, 160), chunk=100)
    assert big.count("\x1b_G") > 1 and big.rstrip("\x1b\\").split("\x1b_G")[-1].startswith("m=0")
