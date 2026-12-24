from datetime import datetime

import pytest
from click.shell_completion import ShellComplete
from click.testing import CliRunner

from timeless.cli import cli
from timeless.store import Store

CONFIG = """
[templates]
standup = "{{ title }}"

[endpoints.agenda]
type = "org"
path = "agenda.org"

[endpoints.gwork]
type = "google"

[endpoints.lunch]
type = "when2meet"
url = "https://www.when2meet.com/?123-abc"
name = "Zed"
password = "sesame"
"""


@pytest.fixture
def run(tmp_path):
    (tmp_path / "config" / "timeless").mkdir(parents=True)
    (tmp_path / "config" / "timeless" / "config.toml").write_text(CONFIG)

    def run(*args):
        result = CliRunner().invoke(cli, ["--now", "2026-12-21 09:00", *args])
        assert result.exit_code == 0, result.output
        return result.output

    run("add", "Group meeting", "tue 14:00", "-r", "weekly", "-T", "work", "-T", "dune",
        "-z", "https://zoom.us/j/123?pwd=abc", "-p", "sesame")
    run("add", "Dentist", "wed 10:00", "-T", "health", "-i", "https://indico.example.org/event/7/")
    return run


def items(*args, now="2026-12-21 09:00"):
    *args, incomplete = args
    return {i.value: i.help for i in ShellComplete(cli, {}, "timeless", "")
            .get_completions(["--now", now, *args], incomplete)}


def ids(tmp_path, deleted=False):
    with Store(tmp_path / "data" / "timeless" / "timeless.db") as store:
        return {e.title: e.short for e in store.events(deleted=deleted)}


def test_events(run, tmp_path):
    uid = ids(tmp_path)
    assert items("change", "") == {uid["Group meeting"]: "2026-12-22 Group meeting",
                                   uid["Dentist"]: "2026-12-23 Dentist"}
    assert list(items("remove", uid["Dentist"][:5])) == [uid["Dentist"]]
    assert "Dentist" in items("show", "event", "dent")
    assert items("remove", uid["Dentist"], "").keys() == {uid["Group meeting"]}
    assert items("cancel", "").keys() == {uid["Group meeting"]}
    assert {"next", "today", uid["Dentist"]} <= items("render", "brief", "").keys()
    assert items("admin", "restore", "") == {}
    run("remove", "dentist")
    assert items("admin", "restore", "").keys() == {uid["Dentist"]}
    assert uid["Dentist"] not in items("change", "")


def test_events_to_come_are_first_and_few(run, tmp_path):
    with Store(tmp_path / "data" / "timeless" / "timeless.db") as store:
        event = store.resolve("dentist")
        for i in range(250):
            event.uid, event.start = f"{i:032x}", datetime(2020, 1, 1)
            store.save(event)
    found = list(items("change", "").values())
    assert len(found) <= 200
    assert found[:2] == ["2026-12-22 Group meeting", "2026-12-23 Dentist"]


def test_occurrences(run):
    assert list(items("cancel", "group", ""))[:2] == ["2026-12-22", "2026-12-29"]
    assert "2026-12-29" not in items("cancel", "group", "2026-12-29", "")
    assert list(items("cancel", "group", "--from", ""))[0] == "2026-12-29"
    assert items("change", "group", "--on", "2026-12-2").keys() == {"2026-12-22", "2026-12-29"}
    assert "2026-12-22" in items("attend", "group", "--on", "")
    assert items("attend", "dentist", "--on", "") == {}
    run("cancel", "group", "2026-12-29")
    assert "2026-12-29" not in items("cancel", "group", "")
    assert items("cancel", "--undo", "group", "") == {"2026-12-29": "Tue 14:00"}


def test_tags_and_rules(run):
    run("tag", "nest", "dune", "work")
    assert items("add", "x", "fri", "-T", "") == {"dune": "1 event", "health": "1 event",
                                                  "work": "1 event"}
    assert items("tag", "add", "group", "").keys() == {"health"}
    assert items("change", "group", "--untag", "").keys() == {"dune", "work"}
    assert items("tag", "remove", "group", "dune", "").keys() == {"work"}
    assert items("tag", "nest", "work", "").keys() == {"health"}  # no cycle
    assert items("tag", "unnest", "").keys() == {"dune"}
    assert items("tag", "unnest", "dune", "").keys() == {"work"}
    assert items("show", "-w", "work and not (he").keys() == {"work and not (health"}
    assert items("tag", "check", "from:").keys() == {"from:cli", "from:agenda", "from:gwork",
                                                     "from:lunch"}
    assert "is:info" in items("poll", "fill", "--busy", "is:")


def test_metadata_shows_no_values(run):
    found = items("change", "group", "--unset", "zoom")
    assert {"zoom", "zoom.passcode", "zoom.pwd"} <= found.keys()
    assert "zoom.id=" in items("add", "-m", "zoom")
    assert "sesame" not in str(found) + str(items("poll", "fill", "")) + str(items("sync", ""))


def test_config(run):
    assert {"standup", "zoom-url"} <= items("render", "").keys()
    assert items("show", "-t", "stand").keys() == {"standup"}
    assert items("sync", "agenda", "") == {"gwork": "google", "lunch": "when2meet"}
    assert items("admin", "auth", "").keys() == {"gwork"}
    assert items("poll", "show", "") == {"https://www.when2meet.com/?123-abc": "lunch"}
    assert items("poll", "fill", "--name", "").keys() == {"Zed"}
    assert items("import", "").keys() == {"https://indico.example.org/event/7/"}
    assert items("admin", "reset", "") == {}  # above all not cli


def test_reset_of_held_endpoint(run, tmp_path):
    with Store(tmp_path / "data" / "timeless" / "timeless.db") as store:
        store.set_state("old", "token", "sesame")
    assert items("admin", "reset", "") == {"old": "not configured"}


def test_fixed_sets(run):
    assert "Europe/Paris" in items("--tz", "Europe/")
    assert items("add", "--color", "tea") == {"teal": "#76b7b2"}
    assert "mo,tu" in items("add", "--days", "mo,")
    assert "mo,mo" not in items("add", "--days", "mo,")


def test_meet(run):
    run("meet", "new", "Kickoff", "2027-01-04", "2027-01-06")
    run("meet", "add", "kickoff", "-w", "Bob", "-e", "busy 2027-01-04")
    assert "Kickoff" in items("meet", "show", "kick")
    assert "Bob" in items("meet", "who", "kickoff", "")
    assert items("meet", "entries", "kickoff", "-w", "B").keys() == {"Bob"}
    assert items("meet", "edit", "kickoff", "").keys() == {"1"}
    assert items("meet", "drop", "kickoff", "1", "") == {}
    assert items("meet", "view", "kickoff", "").keys() == {"2027-01-04", "2027-01-05",
                                                           "2027-01-06"}
    assert items("meet", "new", "--me", "") == {}


def test_options_of_the_group(run, tmp_path):
    other = tmp_path / "other.toml"
    other.write_text('[endpoints.else]\ntype = "org"\n')
    assert items("-c", str(other), "sync", "").keys() == {"else"}
    run("--db", str(tmp_path / "o.db"), "add", "Elsewhere", "fri")
    assert "Elsewhere" in items("--db", str(tmp_path / "o.db"), "change", "else")


@pytest.mark.parametrize("args", [
    ("change", ""), ("cancel", "x", ""), ("show", "-w", ""), ("meet", "show", ""),
    ("admin", "reset", ""), ("sync", "")])
def test_nothing_without_store_or_config(tmp_path, args, capfd):
    before = sorted(tmp_path.rglob("*"))
    assert items(*args) == {}
    assert sorted(tmp_path.rglob("*")) == before
    broken = tmp_path / "broken.toml"
    broken.write_text("[")
    assert items("-c", str(broken), *args) == {}
    assert items("-c", str(tmp_path / "missing.toml"), *args) == {}
    assert tuple(capfd.readouterr()) == ("", "")


def test_only_reads(run, tmp_path):
    db = tmp_path / "data" / "timeless" / "timeless.db"
    before = db.read_bytes()
    items("change", ""), items("show", "-w", "")
    assert db.read_bytes() == before
    assert [p.name for p in db.parent.iterdir()] == ["timeless.db"]
