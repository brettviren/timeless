"""Google Calendar, read and write, through the Calendar API v3.

Needs the "google" extra: uv tool install 'timeless[google] @ git+...'.

Config keys (besides those of every endpoint, see base.py):

  calendar_id   the Google calendar (default "primary"); "admin remote
                NAME" lists those the account can see
  account       names the OAuth token so endpoints for calendars of one
                Google account share it (default: the endpoint name)
  credentials   OAuth client secrets JSON downloaded from the Google
                Cloud console (default ~/.config/timeless/google-client.json)
  extra_template  template appended to descriptions of pushed events
                (default "gcal-extra"; "" for none)

Nothing is pushed by default except events that came from this calendar.
Set "push" to a tag rule to copy other events here, and "redact" to send
some of them as busy time only.

Each pushed event carries its timeless uid, tags and metadata as private
extended properties so a later pull recognizes it.  Pulls are
incremental using Google's sync tokens.  When both sides changed an
event since the last sync, the Google side wins (pull runs first).
"""

import os
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import recur
from ..config import xdg_dir
from ..meta import extract_links, html_to_text, parse_zoom
from ..model import Event
from ..render import Renderer, context
from ..store import Store
from .base import Endpoint, EndpointError, SyncReport

SCOPES = ["https://www.googleapis.com/auth/calendar"]
MARKER = "── timeless ──"
META_PREFIX = "m:"


class SyncTokenExpired(Exception):
    pass


# ---- the API, kept thin so tests can substitute a fake


class GoogleAPI:
    """Calls on one Google calendar."""

    def __init__(self, service, calendar_id: str):
        self.service = service
        self.calendar_id = calendar_id

    def _status(self, err) -> int | None:
        return getattr(getattr(err, "resp", None), "status", None)

    def timezone(self) -> str:
        cal = self.service.calendars().get(calendarId=self.calendar_id).execute()
        return cal.get("timeZone", "UTC")

    def list_events(self, sync_token: str | None = None) -> tuple[list[dict], str | None]:
        """All events (or changes since sync_token) and the next sync token."""
        from googleapiclient.errors import HttpError
        items, page = [], None
        while True:
            kw = dict(calendarId=self.calendar_id, showDeleted=True, singleEvents=False,
                      maxResults=2500, pageToken=page)
            if sync_token:
                kw["syncToken"] = sync_token
            try:
                resp = self.service.events().list(**kw).execute()
            except HttpError as err:
                if self._status(err) == 410:
                    raise SyncTokenExpired() from err
                raise
            items += resp.get("items", [])
            page = resp.get("nextPageToken")
            if not page:
                return items, resp.get("nextSyncToken")

    def insert(self, body: dict) -> dict:
        return self.service.events().insert(calendarId=self.calendar_id, body=body).execute()

    def update(self, event_id: str, body: dict) -> dict:
        return self.service.events().update(calendarId=self.calendar_id, eventId=event_id,
                                            body=body).execute()

    def delete(self, event_id: str):
        from googleapiclient.errors import HttpError
        try:
            self.service.events().delete(calendarId=self.calendar_id, eventId=event_id).execute()
        except HttpError as err:
            if self._status(err) not in (404, 410):
                raise

    def calendars(self) -> list[dict]:
        out, page = [], None
        while True:
            resp = self.service.calendarList().list(pageToken=page).execute()
            out += resp.get("items", [])
            page = resp.get("nextPageToken")
            if not page:
                return out


def _need_google():
    try:
        import google_auth_oauthlib  # noqa: F401
        import googleapiclient  # noqa: F401
    except ImportError as err:
        raise EndpointError("Google support needs the google extra: "
                            "uv tool install 'timeless[google] @ git+"
                            "https://github.com/brettviren/timeless'") from err


def load_credentials(client_file: Path, token_file: Path, interactive: bool = False):
    """OAuth credentials, refreshing or (if interactive) obtaining them."""
    _need_google()
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    creds = None
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)
    if creds and creds.valid and not interactive:
        return creds
    if creds and creds.expired and creds.refresh_token and not interactive:
        from google.auth.exceptions import RefreshError
        try:
            creds.refresh(Request())
        except RefreshError as err:
            raise EndpointError(
                f"Google sign-in {token_file.stem!r} expired or was revoked ({err}): "
                "run 'timeless admin auth ENDPOINT' again.  If this happens every "
                "week, publish the OAuth app (see the Google how-to)") from err
    elif interactive:
        if not client_file.exists():
            raise EndpointError(f"no OAuth client file {client_file}; see the Google how-to")
        from google_auth_oauthlib.flow import InstalledAppFlow
        flow = InstalledAppFlow.from_client_secrets_file(str(client_file), SCOPES)
        creds = flow.run_local_server(port=0)
    else:
        raise EndpointError("not authorized: run 'timeless admin auth ENDPOINT'")
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(creds.to_json())
    os.chmod(token_file, 0o600)
    return creds


# ---- conversion


def _parse_when(obj: dict, tz: str) -> tuple[datetime, bool]:
    """A naive wall-clock time in tz from a Google start/end object."""
    if "date" in obj:
        return datetime.fromisoformat(obj["date"]), True
    dt = datetime.fromisoformat(obj["dateTime"].replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt, False
    return dt.astimezone(ZoneInfo(tz)).replace(tzinfo=None), False


def _parse_exdate(line: str, tz: str) -> list[datetime]:
    head, _, values = line.partition(":")
    params = dict(p.split("=", 1) for p in head.split(";")[1:] if "=" in p)
    out = []
    for val in values.split(","):
        val = val.strip()
        if len(val) == 8:
            out.append(datetime.strptime(val, "%Y%m%d"))
            continue
        dt = datetime.strptime(val.rstrip("Z"), "%Y%m%dT%H%M%S")
        if val.endswith("Z"):
            dt = dt.replace(tzinfo=timezone.utc)
        elif "TZID" in params:
            dt = dt.replace(tzinfo=ZoneInfo(params["TZID"]))
        if dt.tzinfo:
            dt = dt.astimezone(ZoneInfo(tz)).replace(tzinfo=None)
        out.append(dt)
    return out


def strip_extra(description: str) -> str:
    """The description without the block timeless appends on push."""
    text = html_to_text(description or "")
    return text.split(MARKER)[0].rstrip()


def from_google(item: dict, cal_tz: str) -> dict:
    """Event fields from a Google event resource."""
    tz = item.get("start", {}).get("timeZone") or cal_tz
    start, all_day = _parse_when(item["start"], tz)
    end, _ = _parse_when(item["end"], tz)
    if all_day:
        duration = end - start
    else:
        zone = ZoneInfo(tz)
        duration = end.replace(tzinfo=zone) - start.replace(tzinfo=zone)
    rrule, exdates = None, set()
    for line in item.get("recurrence", []):
        if line.startswith("RRULE:"):
            rrule = recur.normalize_rrule(line[6:], tz)
        elif line.startswith("EXDATE"):
            exdates.update(_parse_exdate(line, tz))
    private = item.get("extendedProperties", {}).get("private", {})
    meta = {k[len(META_PREFIX):]: v for k, v in private.items() if k.startswith(META_PREFIX)}
    description = strip_extra(item.get("description", ""))
    found = extract_links(f"{item.get('location', '')}\n{description}")
    for ep in item.get("conferenceData", {}).get("entryPoints", []):
        if ep.get("entryPointType") == "video" and "zoom" in ep.get("uri", ""):
            found.update(parse_zoom(ep["uri"]))
            if ep.get("passcode"):
                found["zoom.passcode"] = ep["passcode"]
    if item.get("hangoutLink"):
        found["meet.url"] = item["hangoutLink"]
    for key, val in found.items():
        meta.setdefault(key, val)
    tags = set(private.get("timeless_tags", "").split())
    return dict(title=item.get("summary") or "(no title)", start=start, tz=tz,
                duration=duration or timedelta(hours=1), all_day=all_day, rrule=rrule,
                exdates=exdates, location=item.get("location", ""),
                description=description, meta=meta, tags=tags,
                uid=private.get("timeless_uid"))


def to_google(event: Event, redact_title: str | None = None, extra: str = "") -> dict:
    """A Google event resource for an event (redacted if redact_title)."""
    if event.all_day:
        end = event.start + event.duration
        body = {"start": {"date": event.start.date().isoformat()},
                "end": {"date": end.date().isoformat()}}
    else:
        end = (event.aware_start + event.duration).replace(tzinfo=None)
        body = {"start": {"dateTime": event.start.isoformat(), "timeZone": event.tz},
                "end": {"dateTime": end.isoformat(), "timeZone": event.tz}}
    if event.rrule:
        body["recurrence"] = ["RRULE:" + event.rrule]
        if event.exdates:
            days = sorted(event.exdates)
            if event.all_day:
                body["recurrence"].append("EXDATE;VALUE=DATE:" +
                                          ",".join(d.strftime("%Y%m%d") for d in days))
            else:
                body["recurrence"].append(f"EXDATE;TZID={event.tz}:" +
                                          ",".join(d.strftime("%Y%m%dT%H%M%S") for d in days))
    private = {"timeless_uid": event.uid}
    if redact_title:
        body["summary"] = redact_title
        body["transparency"] = "opaque"
    else:
        body["summary"] = event.title
        body["location"] = event.location
        desc = event.description
        if extra.strip():
            desc = f"{desc}\n\n{MARKER}\n{extra.strip()}".lstrip()
        body["description"] = desc
        if event.tags:
            private["timeless_tags"] = " ".join(sorted(event.tags))
        for key, val in event.meta.items():
            if len(META_PREFIX + key) <= 44 and len(val) <= 1024:
                private[META_PREFIX + key] = val
    body["extendedProperties"] = {"private": private}
    return body


# ---- the endpoint


class GoogleEndpoint(Endpoint):
    type_name = "google"
    description = "Google Calendar"
    default_push = "false"

    def __init__(self, name, config, settings, api: GoogleAPI | None = None):
        super().__init__(name, config, settings)
        self.calendar_id = config.get("calendar_id", "primary")
        account = config.get("account", name)
        self.token_file = xdg_dir("XDG_DATA_HOME", ".local/share") / "google" / f"{account}.json"
        default_client = xdg_dir("XDG_CONFIG_HOME", ".config") / "google-client.json"
        self.client_file = Path(config.get("credentials", default_client)).expanduser()
        self.extra_template = config.get("extra_template", "gcal-extra")
        self._api = api

    @property
    def api(self) -> GoogleAPI:
        if self._api is None:
            creds = load_credentials(self.client_file, self.token_file)
            from googleapiclient.discovery import build
            service = build("calendar", "v3", credentials=creds, cache_discovery=False)
            self._api = GoogleAPI(service, self.calendar_id)
        return self._api

    def authorize(self):
        load_credentials(self.client_file, self.token_file, interactive=True)

    def remote_info(self) -> list[str]:
        return [f"{c['id']}  {c.get('summary', '')}  ({c.get('accessRole', '')})"
                for c in self.api.calendars()]

    # pull

    def pull(self, store: Store, now: datetime, dry_run: bool = False) -> SyncReport:
        report = SyncReport(self.name, "pull")
        token = store.get_state(self.name, "sync_token")
        try:
            items, next_token = self.api.list_events(token)
        except SyncTokenExpired:
            report.notes.append("sync token expired, doing a full sync")
            items, next_token = self.api.list_events(None)
        cal_tz = store.get_state(self.name, "timezone")
        if cal_tz is None:
            cal_tz = self.api.timezone()
            if not dry_run:
                store.set_state(self.name, "timezone", cal_tz)
        # masters before their modified or cancelled instances
        items.sort(key=lambda it: bool(it.get("recurringEventId")))
        for item in items:
            try:
                self._pull_item(store, item, cal_tz, report, dry_run)
            except (ValueError, KeyError) as err:
                report.notes.append(f"skipping {item.get('summary', item.get('id'))!r}: {err}")
        if next_token and not dry_run:
            store.set_state(self.name, "sync_token", next_token)
        return report

    def _pull_item(self, store, item, cal_tz, report, dry_run):
        rid = item["id"]
        link = store.link_by_remote(self.name, rid)
        if item.get("status") == "cancelled":
            if item.get("recurringEventId"):
                self._cancel_instance(store, item, report, dry_run)
            elif link:
                self._remote_deleted(store, link, report, dry_run)
            return
        if link and link.etag == item.get("etag"):
            report.unchanged += 1
            return
        if link and link.mode == "redacted":
            report.notes.append(f"ignoring changes to redacted copy {item.get('summary')!r}")
            if not dry_run:
                store.set_link(self.name, link.uid, rid, item.get("etag", ""), link.hash,
                               link.mode)
            return
        fields = from_google(item, cal_tz)
        uid = fields.pop("uid")
        event = store.get(link.uid) if link else (store.get(uid) if uid else None)
        if event is not None and event.deleted:
            report.notes.append(f"skipping {fields['title']!r}: deleted in store")
            return
        is_new = event is None
        if is_new:
            event = self.adopt(Event(title="", start=datetime.min, tz=fields["tz"]))
            event.meta["google.calendar"] = self.calendar_id
            if uid:
                event.uid = uid
        meta, tags = fields.pop("meta"), fields.pop("tags")
        for key, val in fields.items():
            setattr(event, key, val)
        event.meta.update(meta)
        if tags:
            event.tags = tags | (self.tags if event.origin == self.name else set())
        if item.get("recurringEventId"):
            if not self._split_instance(store, item, event, dry_run):
                report.notes.append(f"skipping instance of unknown event {fields['title']!r}")
                return
        (report.created if is_new else report.updated).append(event.uid)
        if not dry_run:
            store.save(event)
            store.set_link(self.name, event.uid, rid, item.get("etag", ""),
                           event.content_hash(), link.mode if link else "")

    def _master(self, store, item) -> Event | None:
        link = store.link_by_remote(self.name, item["recurringEventId"])
        return store.get(link.uid) if link else None

    def _original_start(self, item, master: Event) -> datetime:
        start, _ = _parse_when(item["originalStartTime"], master.tz)
        return start

    def _cancel_instance(self, store, item, report, dry_run):
        master = self._master(store, item)
        if master is None:
            return
        master.exdates.add(self._original_start(item, master))
        report.updated.append(master.uid)
        if not dry_run:
            self._save_synced(store, master)

    def _split_instance(self, store, item, event, dry_run) -> bool:
        """A modified instance becomes its own event split from the master."""
        master = self._master(store, item)
        if master is None:
            return False
        orig = self._original_start(item, master)
        event.rrule = None
        event.meta["timeless.parent"] = master.uid
        event.meta["timeless.recurrence-id"] = orig.isoformat()
        if orig not in master.exdates:
            master.exdates.add(orig)
            if not dry_run:
                self._save_synced(store, master)
        return True

    def _save_synced(self, store, event):
        """Save an event changed to match the remote, keeping its link current."""
        store.save(event)
        link = next((ln for ln in store.links(self.name) if ln.uid == event.uid), None)
        if link:
            store.set_link(self.name, event.uid, link.remote_id, link.etag,
                           event.content_hash(), link.mode)

    def _remote_deleted(self, store, link, report, dry_run):
        if not dry_run:
            store.drop_link(self.name, link.uid)
        if link.mode == "redacted":
            return  # pushed again
        event = store.get(link.uid)
        if event and not event.deleted:
            report.deleted.append(event.uid)
            if not dry_run:
                store.delete(event.uid)

    # push

    def push(self, store: Store, now: datetime, dry_run: bool = False) -> SyncReport:
        report = SyncReport(self.name, "push")
        links = {ln.uid: ln for ln in store.links(self.name)}
        renderer = Renderer(self.settings.template_dirs, self.settings.templates)
        wanted = set()
        for event, redacted in self.outgoing(store):
            wanted.add(event.uid)
            mode = "redacted" if redacted else ""
            link = links.get(event.uid)
            digest = event.content_hash()
            if link and link.hash == digest and link.mode == mode:
                report.unchanged += 1
                continue
            extra = ""
            if not redacted and self.extra_template:
                extra = renderer.render(self.extra_template,
                                        context(event, event.tz, now))
            body = to_google(event, self.redact_title if redacted else None, extra)
            (report.updated if link else report.created).append(event.uid)
            if dry_run:
                continue
            item = self.api.update(link.remote_id, body) if link else self.api.insert(body)
            store.set_link(self.name, event.uid, item["id"], item.get("etag", ""), digest, mode)
        for uid, link in links.items():
            if uid in wanted:
                continue
            report.deleted.append(uid)
            if not dry_run:
                self.api.delete(link.remote_id)
                store.drop_link(self.name, uid)
        return report
