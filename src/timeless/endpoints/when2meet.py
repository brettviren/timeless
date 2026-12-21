"""when2meet polls: pull reports the best times, push fills in your
availability from the store.  See timeless.when2meet for caveats.

Config keys (besides direction, see base.py):

  url       the poll URL (required)
  name      your name in the poll (required to push)
  password  your poll password, if you set one
  busy      tag rule of events that make you unavailable (default "true")
  skip_below  importance (0-9) below which meetings you attend don't make
            you unavailable (default 0: all do).  See timeless.attend.
"""

from datetime import datetime

from .. import query, when2meet
from ..http import HTTP
from ..store import Store
from .base import Endpoint, EndpointError, SyncReport


class When2meetEndpoint(Endpoint):
    type_name = "when2meet"
    description = "when2meet poll (read; fill availability)"

    def __init__(self, name, config, settings, http: HTTP | None = None):
        super().__init__(name, config, settings)
        if "url" not in config:
            raise EndpointError(f"when2meet endpoint {name!r} needs a url")
        self.url = config["url"]
        self.person = config.get("name")
        self.password = config.get("password", "")
        self.busy = config.get("busy", "true")
        self.skip_below = int(config.get("skip_below", 0))
        self.http = http or HTTP()

    def pull(self, store: Store, now: datetime, dry_run: bool = False) -> SyncReport:
        report = SyncReport(self.name, "pull")
        poll = when2meet.fetch(self.url, self.http)
        report.notes.append(f"{poll.title}: {len(poll.people)} people, {len(poll.slots)} slots")
        for span in when2meet.best(poll)[:3]:
            report.notes.append(f"{span.start:%Y-%m-%d %H:%M}Z-{span.end:%H:%M}Z "
                                f"{len(span.names)}: {', '.join(span.names)}")
        report.unchanged = len(poll.slots)
        return report

    def push(self, store: Store, now: datetime, dry_run: bool = False) -> SyncReport:
        if not self.person:
            raise EndpointError(f"when2meet endpoint {self.name!r} needs a name to push")
        report = SyncReport(self.name, "push")
        poll = when2meet.fetch(self.url, self.http)
        free = when2meet.free_slots(poll, query.filtered(store, self.busy), self.skip_below)
        report.notes.append(f"available in {sum(free)} of {len(free)} slots")
        if not dry_run:
            pid = when2meet.login(poll, self.person, self.password, self.http)
            when2meet.save(poll, pid, free, self.http)
        report.updated.append(poll.event_id)
        return report
