"""The interface every calendar endpoint implements.

An endpoint moves calendar information between the timeless store and
some external form (a file, a web service, ...).  "pull" brings external
changes into the store, "push" sends store contents out.  Endpoints keep
their per-entry bookkeeping in the store's links table (see Store.links,
Store.set_link) so that later syncs can tell what changed.

To add a new endpoint type, subclass Endpoint and register it under the
"timeless.endpoints" entry point group of your package:

    [project.entry-points."timeless.endpoints"]
    mytype = "mypackage.module:MyEndpoint"
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import ClassVar

from ..config import Settings
from ..store import Store


class EndpointError(Exception):
    pass


@dataclass
class SyncReport:
    endpoint: str
    action: str                           # "pull" or "push"
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    unchanged: int = 0
    notes: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (f"{self.endpoint} {self.action}: {len(self.created)} created, "
                f"{len(self.updated)} updated, {len(self.deleted)} deleted, "
                f"{self.unchanged} unchanged")


class Endpoint:
    """Base class for calendar endpoints.

    ``config`` is the endpoint's table from the config file.  Common keys:
    type (required), direction (pull, push or both; default is the
    type's ``default_direction``) and calendar (restrict to/assign this
    store calendar).
    """

    type_name: ClassVar[str] = ""
    description: ClassVar[str] = ""
    directions: ClassVar[frozenset[str]] = frozenset({"pull", "push"})
    default_direction: ClassVar[str] = "both"
    implemented: ClassVar[bool] = True

    def __init__(self, name: str, config: dict, settings: Settings):
        self.name = name
        self.config = config
        self.settings = settings
        self.calendar = config.get("calendar")
        direction = config.get("direction", self.default_direction)
        wanted = {"pull", "push"} if direction == "both" else {direction}
        if not wanted <= self.directions:
            raise EndpointError(f"endpoint {name!r} ({self.type_name}) "
                                f"does not support direction {direction!r}")
        self.wanted = wanted

    def pull(self, store: Store, now: datetime, dry_run: bool = False) -> SyncReport:
        raise EndpointError(f"{self.type_name} endpoints can not pull")

    def push(self, store: Store, now: datetime, dry_run: bool = False) -> SyncReport:
        raise EndpointError(f"{self.type_name} endpoints can not push")

    def sync(self, store: Store, now: datetime, dry_run: bool = False,
             pull: bool = True, push: bool = True) -> list[SyncReport]:
        """Pull then push, as configured and requested."""
        reports = []
        if pull and "pull" in self.wanted:
            reports.append(self.pull(store, now, dry_run))
        if push and "push" in self.wanted:
            reports.append(self.push(store, now, dry_run))
        return reports
