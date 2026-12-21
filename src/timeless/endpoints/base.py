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

from .. import attend, color, rules
from ..config import Settings
from ..model import Event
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

    ``config`` is the endpoint's table from the config file.  Keys common
    to all endpoints:

      type       the endpoint type (required)
      direction  pull, push or both (default: the type's default_direction)
      tags       list of tags given to events first pulled from here
      push       rule selecting store events to push here (default: the
                 type's default_push).  Events that came from this
                 endpoint are always pushed back to it.
      redact     rule selecting pushed events that are sent only as busy
                 time: no title, details or metadata
      redact_title  title of redacted events (default "Busy")
      color      color of the events from here (#rrggbb or a name),
                 overriding any the source gives (see timeless.color)
      attend     attendance marker given to events first pulled from
                 here, e.g. "no" for a calendar you only read for
                 information (see timeless.attend)

    Routing policy: changes and deletions made at the endpoint are
    pulled for events that came from it or were pushed to it in full.
    Changes to redacted copies are ignored and a deleted redacted copy is
    pushed again.
    """

    type_name: ClassVar[str] = ""
    description: ClassVar[str] = ""
    directions: ClassVar[frozenset[str]] = frozenset({"pull", "push"})
    default_direction: ClassVar[str] = "both"
    default_push: ClassVar[str] = "true"
    implemented: ClassVar[bool] = True

    def __init__(self, name: str, config: dict, settings: Settings):
        self.name = name
        self.config = config
        self.settings = settings
        self.tags = {rules.check_tag(t) for t in config.get("tags", [])}
        self.push_rule = rules.parse(config.get("push", self.default_push))
        self.redact_rule = rules.parse(config.get("redact", "false"))
        self.redact_title = config.get("redact_title", "Busy")
        self.attend = config.get("attend", "")
        attend.parse(self.attend)
        self.color = color.parse(config["color"]) if config.get("color") else None
        direction = config.get("direction", self.default_direction)
        wanted = {"pull", "push"} if direction == "both" else {direction}
        if not wanted <= self.directions:
            raise EndpointError(f"endpoint {name!r} ({self.type_name}) "
                                f"does not support direction {direction!r}")
        self.wanted = wanted

    def outgoing(self, store: Store) -> list[tuple[Event, bool]]:
        """Store events to push here, each with whether to redact it."""
        parents = store.tag_parents()
        out = []
        for event in store.events():
            tags = rules.effective_tags(event, parents)
            mine = event.origin == self.name
            if mine or self.push_rule.match(tags):
                out.append((event, not mine and self.redact_rule.match(tags)))
        return out

    def adopt(self, event: Event) -> Event:
        """Mark a newly pulled event as coming from here."""
        event.origin = self.name
        event.tags |= self.tags
        if self.attend:
            event.meta[attend.KEY] = self.attend
        return event

    def authorize(self):
        """Interactively obtain any credentials the endpoint needs."""
        raise EndpointError(f"{self.type_name} endpoints need no authorization")

    def remote_info(self) -> list[str]:
        """Lines describing what the endpoint can see remotely."""
        raise EndpointError(f"{self.type_name} endpoints have no remote information")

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
