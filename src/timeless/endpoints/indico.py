"""Indico events, read only, through Indico's HTTP export API.

Config keys (besides those of every endpoint, see base.py):

  server          e.g. "https://indico.cern.ch" (required)
  categories      list of category ids whose events are pulled
  events          list of event ids pulled regardless of date
  api_token       an Indico personal API token (Indico: My profile ->
                  API tokens, scope "Classic API (read only)"); needed
                  for protected events.  Or:
  api_token_file  a file holding the token
  past, horizon   days before/after today to pull category events
                  (default 7 and 90)

Events of a category that disappear from Indico within that window are
removed from the store.  Event access passwords are not usable through
the API; keep them as indico.password metadata for reference.
"""

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ..http import HTTP, HTTPError
from ..meta import extract_links, html_to_text, parse_indico
from ..model import Event
from ..store import Store
from .base import Endpoint, EndpointError, SyncReport


def _when(obj: dict) -> datetime:
    """Aware datetime from Indico's {"date", "time", "tz"}."""
    naive = datetime.fromisoformat(f"{obj['date']}T{obj.get('time') or '00:00:00'}")
    return naive.replace(tzinfo=ZoneInfo(obj.get("tz") or "UTC"))


def from_indico(item: dict, server: str) -> dict:
    """Event fields from one Indico export API result."""
    start, end = _when(item["startDate"]), _when(item["endDate"])
    tz = item["startDate"].get("tz") or item.get("timezone") or "UTC"
    room = item.get("roomFullname") or item.get("room") or ""
    where = item.get("location") or ""
    location = f"{room} ({where})" if room and where else room or where
    description = html_to_text(item.get("description") or "")
    url = item.get("url") or f"{server}/event/{item['id']}/"
    meta = extract_links(description)
    meta.update(parse_indico(url))
    if item.get("categoryId") is not None:
        meta["indico.category"] = str(item["categoryId"])
    return dict(title=item.get("title") or "(untitled)",
                start=start.astimezone(ZoneInfo(tz)).replace(tzinfo=None), tz=tz,
                duration=max(end - start, timedelta(minutes=1)), all_day=False,
                location=location, description=description, meta=meta)


class IndicoEndpoint(Endpoint):
    type_name = "indico"
    description = "Indico events and categories (read only)"
    directions = frozenset({"pull"})
    default_direction = "pull"

    def __init__(self, name, config, settings, http: HTTP | None = None):
        super().__init__(name, config, settings)
        if "server" not in config:
            raise EndpointError(f"indico endpoint {name!r} needs a server")
        self.server = config["server"].rstrip("/")
        self.categories = [str(c) for c in config.get("categories", [])]
        self.events = [str(e) for e in config.get("events", [])]
        self.past = timedelta(days=int(config.get("past", 7)))
        self.horizon = timedelta(days=int(config.get("horizon", 90)))
        token = config.get("api_token")
        if not token and config.get("api_token_file"):
            token = Path(config["api_token_file"]).expanduser().read_text().strip()
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.http = http or HTTP()

    def fetch(self, path: str, params: dict | None = None) -> list[dict]:
        url = f"{self.server}/export/{path}.json"
        try:
            data = json.loads(self.http.get(url, params, self.headers))
        except (HTTPError, json.JSONDecodeError) as err:
            raise EndpointError(f"indico {self.name}: {err}") from err
        return data.get("results") or []

    def fetch_event(self, event_id: str) -> dict | None:
        found = self.fetch(f"event/{event_id}")
        return found[0] if found else None

    def remote_info(self) -> list[str]:
        out = []
        for cat in self.categories:
            for item in self.fetch(f"categ/{cat}", {"from": "today", "to": "+30d"}):
                out.append(f"{item['startDate']['date']}  {item['id']}  {item.get('title')}")
        return out

    def pull(self, store: Store, now: datetime, dry_run: bool = False) -> SyncReport:
        report = SyncReport(self.name, "pull")
        lo, hi = (now - self.past).date(), (now + self.horizon).date()
        items = []
        if self.categories:
            items += self.fetch("categ/" + "-".join(self.categories),
                                {"from": lo.isoformat(), "to": hi.isoformat()})
        for event_id in self.events:
            item = self.fetch_event(event_id)
            if item is None:
                report.notes.append(f"event {event_id} not found or not accessible")
            else:
                items.append(item)
        seen = set()
        for item in items:
            rid = str(item["id"])
            seen.add(rid)
            self.apply(store, item, report, dry_run)
        self._removed(store, seen, lo, hi, report, dry_run)
        return report

    def apply(self, store: Store, item: dict, report: SyncReport, dry_run: bool = False) -> Event:
        """Bring one Indico result into the store."""
        rid = str(item["id"])
        etag = hashlib.sha1(json.dumps(item, sort_keys=True).encode()).hexdigest()
        link = store.link_by_remote(self.name, rid)
        event = store.get(link.uid) if link else None
        if link and link.etag == etag and event:
            report.unchanged += 1
            return event
        fields = from_indico(item, self.server)
        is_new = event is None
        if is_new:
            event = self.adopt(Event(title="", start=datetime.min, tz=fields["tz"]))
        meta = fields.pop("meta")
        for key, val in fields.items():
            setattr(event, key, val)
        event.meta.update(meta)
        (report.created if is_new else report.updated).append(event.uid)
        if not dry_run:
            store.save(event)
            store.set_link(self.name, event.uid, rid, etag, event.content_hash())
        return event

    def _removed(self, store, seen, lo, hi, report, dry_run):
        """Delete category events that vanished from Indico within the window."""
        if not self.categories:
            return
        for link in store.links(self.name):
            event = store.get(link.uid)
            if link.remote_id in seen or link.remote_id in self.events or event is None:
                continue
            if event.meta.get("indico.category") not in self.categories:
                continue
            if not lo <= event.start.date() <= hi:
                continue
            if not event.deleted:
                report.deleted.append(event.uid)
            if not dry_run:
                store.delete(event.uid)
                store.drop_link(self.name, event.uid)


def import_url(url: str, settings, store: Store, tags: set[str] = frozenset(),
               http: HTTP | None = None) -> Event:
    """Pull one Indico event given its URL.

    A configured indico endpoint for the same server is used (for its
    API token), else an ad hoc one named "indico".
    """
    meta = parse_indico(url)
    if "indico.event" not in meta:
        raise ValueError(f"not an Indico event URL: {url}")
    server = meta["indico.server"].rstrip("/")
    name, config = "indico", {"type": "indico", "server": server}
    for ep_name, ep_cfg in settings.endpoints.items():
        if ep_cfg.get("type") == "indico" and ep_cfg.get("server", "").rstrip("/") == server:
            name, config = ep_name, ep_cfg
    ep = IndicoEndpoint(name, config, settings, http)
    item = ep.fetch_event(meta["indico.event"])
    if item is None:
        raise LookupError(f"Indico event {url} not found or not accessible "
                          "(protected events need an api_token)")
    event = ep.apply(store, item, SyncReport(name, "pull"))
    if tags:
        event.tags |= set(tags)
        store.save(event)
    return event
