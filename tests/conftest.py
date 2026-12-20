from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from timeless.store import Store

TZ = "America/New_York"


@pytest.fixture
def now():
    """Monday 2026-12-21 09:00 in New York."""
    return datetime(2026, 12, 21, 9, 0, tzinfo=ZoneInfo(TZ))


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path / "t.db") as s:
        yield s


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    """Keep tests away from the user's config and database."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.delenv("TIMELESS_DB", raising=False)
    monkeypatch.delenv("TIMELESS_CONFIG", raising=False)
    monkeypatch.setenv("TIMELESS_TZ", TZ)
