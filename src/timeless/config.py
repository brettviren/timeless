"""Locate and load configuration following the XDG conventions.

Layers, last one wins: built-in defaults, environment variables, the
config file, command line options.

Environment: TIMELESS_CONFIG, TIMELESS_DB, TIMELESS_TZ.

Example ~/.config/timeless/config.toml:

    database = "~/.local/share/timeless/timeless.db"
    timezone = "America/New_York"
    week_start = "monday"
    color = "teal"                # of events made with timeless

    [display]
    background = "auto"           # auto, dark, light or #rrggbb
    color = "auto"                # auto, always or never
    graphics = "auto"             # auto (kitty graphics in kitty) or never

    [keys]                        # TUI key bindings by id (? in the TUI lists them)
    "calendar.later" = "alt+down,ctrl+down"
    "form.save" = "ctrl+s,ctrl+x"

    [templates]
    hello = "Hello {{ title }}"

    [endpoints.agenda]
    type = "org"
    path = "~/org/timeless.org"
    direction = "push"
"""

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .timeparse import WEEKDAYS, check_tz, local_tzname


def xdg_dir(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default) / "timeless"


def default_config_path() -> Path:
    return xdg_dir("XDG_CONFIG_HOME", ".config") / "config.toml"


@dataclass
class Settings:
    database: Path
    timezone: str
    config_path: Path | None = None
    week_start: int = 0
    template_dirs: list[Path] = field(default_factory=list)
    templates: dict[str, str] = field(default_factory=dict)
    endpoints: dict[str, dict] = field(default_factory=dict)
    color: str | None = None
    display: dict[str, str] = field(default_factory=dict)
    keys: dict[str, str] = field(default_factory=dict)


def load_settings(config: str | Path | None = None, database: str | Path | None = None,
                  timezone: str | None = None) -> Settings:
    settings = Settings(
        database=xdg_dir("XDG_DATA_HOME", ".local/share") / "timeless.db",
        timezone=local_tzname(),
        template_dirs=[xdg_dir("XDG_CONFIG_HOME", ".config") / "templates"],
    )

    env = os.environ
    if env.get("TIMELESS_DB"):
        settings.database = Path(env["TIMELESS_DB"]).expanduser()
    if env.get("TIMELESS_TZ"):
        settings.timezone = env["TIMELESS_TZ"]

    path = Path(config or env.get("TIMELESS_CONFIG") or default_config_path()).expanduser()
    if path.exists():
        settings.config_path = path
        _apply_file(settings, tomllib.loads(path.read_text()))
    elif config:
        raise FileNotFoundError(f"no such config file: {path}")

    if database:
        settings.database = Path(database).expanduser()
    if timezone:
        settings.timezone = timezone
    check_tz(settings.timezone)
    return settings


def _apply_file(settings: Settings, cfg: dict):
    if "database" in cfg:
        settings.database = Path(cfg["database"]).expanduser()
    if "timezone" in cfg:
        settings.timezone = cfg["timezone"]
    if "week_start" in cfg:
        settings.week_start = WEEKDAYS.index(str(cfg["week_start"]).lower()[:3])
    for d in cfg.get("template_dirs", []):
        settings.template_dirs.insert(0, Path(d).expanduser())
    settings.templates.update(cfg.get("templates", {}))
    settings.endpoints.update(cfg.get("endpoints", {}))
    if "color" in cfg:
        settings.color = str(cfg["color"])
    settings.display.update(cfg.get("display", {}))
    settings.keys.update({k: str(v) for k, v in cfg.get("keys", {}).items()})
