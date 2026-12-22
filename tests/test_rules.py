import sqlite3
from datetime import datetime

import pytest

from timeless import rules
from timeless.model import Event
from timeless.store import SCHEMA_VERSION, Store


@pytest.mark.parametrize("rule,tags,expect", [
    ("work", {"work"}, True),
    ("work and not private", {"work", "private"}, False),
    ("work & !private", {"work"}, True),
    ("a or b and c", {"a"}, True),
    ("(a or b) and c", {"a"}, False),
    ("not not a", {"a"}, True),
    ("proj-*", {"proj-x"}, True),
    ("proj-*", {"project"}, False),
    ("true", set(), True),
    ("false | from:cli", {"from:cli"}, True),
])
def test_rules(rule, tags, expect):
    assert rules.parse(rule).match(tags) is expect


@pytest.mark.parametrize("bad", ["", "a and", "(a", "a b", "a )", "and"])
def test_bad_rules(bad):
    with pytest.raises(ValueError):
        rules.parse(bad)


def test_bad_tags():
    for bad in ("and", "a b", "x*", "-x"):
        with pytest.raises(ValueError):
            rules.check_tag(bad)


def test_hierarchy(store):
    store.nest_tag("dune", "work")
    store.nest_tag("work", "busy")
    store.nest_tag("family", "busy")
    with pytest.raises(ValueError, match="cycle"):
        store.nest_tag("busy", "dune")
    ev = store.save(Event(title="x", start=datetime(2027, 1, 1, 9), tz="UTC", tags={"dune"}))
    tags = rules.effective_tags(ev, store.tag_parents())
    assert {"dune", "work", "busy", "from:cli"} <= tags
    assert "family" not in tags
    assert store.tag_counts() == {"dune": 1, "work": 0, "busy": 0, "family": 0}
    assert rules.tree(store.tag_counts(), store.tag_parents()) == [
        "busy (0)", "  family (0)", "  work (0)", "    dune (1)"]
    store.unnest_tag("dune", "work")
    assert "work" not in rules.effective_tags(ev, store.tag_parents())


def test_migrate_v1(tmp_path):
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE info (key TEXT PRIMARY KEY, value TEXT);
    INSERT INTO info VALUES ('schema', '1');
    CREATE TABLE events (uid TEXT PRIMARY KEY, title TEXT NOT NULL, start TEXT NOT NULL,
      tz TEXT NOT NULL, duration INTEGER NOT NULL, all_day INTEGER NOT NULL DEFAULT 0,
      rrule TEXT, location TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
      calendar TEXT NOT NULL DEFAULT 'default', created TEXT NOT NULL, updated TEXT NOT NULL,
      deleted INTEGER NOT NULL DEFAULT 0, origin TEXT NOT NULL DEFAULT '');
    CREATE TABLE links (endpoint TEXT NOT NULL, uid TEXT NOT NULL, remote_id TEXT NOT NULL,
      etag TEXT NOT NULL DEFAULT '', synced TEXT NOT NULL, PRIMARY KEY (endpoint, uid),
      UNIQUE (endpoint, remote_id));
    INSERT INTO events VALUES ('u1','Old','2027-01-01T09:00:00','UTC',3600,0,NULL,'','',
      'work','t','t',0,'');
    INSERT INTO links VALUES ('org','u1','u1','e','t');
    """)
    db.commit()
    db.close()
    with Store(path) as s:
        ev = s.get("u1")
        assert ev.tags == {"work"} and ev.origin == "cli"
        assert s.links("org")[0].mode == ""
        assert s.info()["schema"] == str(SCHEMA_VERSION)
