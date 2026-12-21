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
  attendance    sync your attendance (see below); default true if the
                endpoint pushes, false for pull only (a calendar you read
                is about someone else's attendance)
  attend_days   how many days ahead attendance of single occurrences
                and conflicts is sent (default 60)

Nothing is pushed by default except events that came from this calendar.
Set "push" to a tag rule to copy other events here, and "redact" to send
some of them as busy time only.

Attendance (timeless.attend) maps to your response to an invitation:
"declined" is status no, "accepted" yes, others leave the status to the
default.  Events you aren't invited to (your own) use "show as": free is
no, busy is the default.  On push, the less important of two overlapping
meetings you attend is declined (or shown free), meetings in a tie are
accepted, and info-only events are declined (shown free).  Declines made
for a conflict carry the private property timeless_skip, holding the
response to restore when the conflict goes away, so that pulling them
back doesn't mark the event as info-only.  An occurrence of a repeating
event whose response alone differs is an override, not a split-off event.

Updates read the event first and change only the fields timeless
manages, so attendees, conference data, reminders and the like stay.

Colors (timeless.color): the calendar's color, as your calendar list
shows it, is the color of events from here unless the config gives
one.  An event's own color is its Google event color (colorId); one
set in timeless is sent as the nearest of Google's eleven.

Each pushed event carries its timeless uid, tags and metadata as private
extended properties so a later pull recognizes it.  Pulls are
incremental using Google's sync tokens.  When both sides changed an
event since the last sync, the Google side wins (pull runs first).
"""

import json
import os
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import attend, color, query, recur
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

    def get(self, event_id: str) -> dict:
        return self.service.events().get(calendarId=self.calendar_id,
                                         eventId=event_id).execute()

    def insert(self, body: dict) -> dict:
        return self.service.events().insert(calendarId=self.calendar_id, body=body).execute()

    def update(self, event_id: str, body: dict) -> dict:
        return self.service.events().update(calendarId=self.calendar_id, eventId=event_id,
                                            body=body, sendUpdates="none").execute()

    def delete(self, event_id: str):
        from googleapiclient.errors import HttpError
        try:
            self.service.events().delete(calendarId=self.calendar_id, eventId=event_id).execute()
        except HttpError as err:
            if self._status(err) not in (404, 410):
                raise

    def calendar_color(self) -> str | None:
        """The calendar's color in the account's calendar list."""
        from googleapiclient.errors import HttpError
        try:
            entry = self.service.calendarList().get(calendarId=self.calendar_id).execute()
        except HttpError as err:
            if self._status(err) == 404:
                return None
            raise
        return entry.get("backgroundColor")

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
                "run 'timeless admin auth ENDPOINT' again") from err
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
    _take_color(meta, item.get("colorId"))
    return dict(title=item.get("summary") or "(no title)", start=start, tz=tz,
                duration=duration or timedelta(hours=1), all_day=all_day, rrule=rrule,
                exdates=exdates, location=item.get("location", ""),
                description=description, meta=meta, tags=tags,
                uid=private.get("timeless_uid"))


def _take_color(meta: dict, color_id: str | None):
    """Set meta's color from a Google colorId, keeping a color sent from
    timeless (in meta) that Google shows as the same colorId."""
    if not color_id:
        meta.pop(color.KEY, None)
        return
    mine = meta.get(color.KEY)
    try:
        if mine and color.google_id(color.parse(mine)) == str(color_id):
            return
    except ValueError:
        pass
    given = color.google_color(color_id)
    if given:
        meta[color.KEY] = given
    else:
        meta.pop(color.KEY, None)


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
        if event.meta.get(color.KEY):
            body["colorId"] = color.google_id(color.of(event, {}))
        for key, val in event.meta.items():
            if len(META_PREFIX + key) <= 44 and len(val) <= 1024:
                private[META_PREFIX + key] = val
    body["extendedProperties"] = {"private": private}
    return body


# ---- attendance


SKIP = "timeless_skip"
MANAGED = ("summary", "location", "description", "start", "end", "recurrence", "colorId")


@dataclass(frozen=True)
class Signal:
    """Your attendance as Google shows it on one event or instance.

    ``response`` is your responseStatus, None if you aren't on the
    attendee list.  ``skip`` is what timeless_skip holds: the response
    (or "opaque") to restore once a conflict that made timeless decline
    is gone, "" if timeless didn't decline for a conflict.
    """

    response: str | None = None
    transparent: bool = False
    skip: str = ""


def _self_attendee(item: dict) -> dict | None:
    return next((a for a in item.get("attendees", []) if a.get("self")), None)


def observe(item: dict) -> Signal:
    me = _self_attendee(item)
    private = item.get("extendedProperties", {}).get("private", {})
    return Signal(me.get("responseStatus", "needsAction") if me else None,
                  item.get("transparency") == "transparent", private.get(SKIP, ""))


def apply_signal(item: dict, sig: Signal) -> dict:
    """item changed to show sig."""
    item = dict(item)
    me = _self_attendee(item)
    if me is not None and sig.response:
        item["attendees"] = [dict(a, responseStatus=sig.response) if a is me else a
                             for a in item["attendees"]]
    item["transparency"] = "transparent" if sig.transparent else "opaque"
    ext = dict(item.get("extendedProperties", {}))
    private = dict(ext.get("private", {}))
    private.pop(SKIP, None)
    if sig.skip:
        private[SKIP] = sig.skip
    ext["private"] = private
    item["extendedProperties"] = ext
    return item


def interpret(sig: Signal) -> tuple[bool, str | None]:
    """Whether the signal says anything about status, and the status."""
    if sig.skip:  # timeless declined it for a conflict: status unchanged
        return False, None
    if sig.response is not None:
        return True, {"declined": "no", "accepted": "yes"}.get(sig.response)
    return True, "no" if sig.transparent else None


def wanted(obs: Signal, status: str | None, loser: bool, contested: bool) -> Signal:
    """The signal for timeless's view: explicit status, whether a more
    important meeting overlaps, whether any you attend overlaps."""
    if obs.response is not None:
        if status == "no":
            return replace(obs, response="declined", skip="")
        if loser:
            restore = obs.skip or obs.response
            return replace(obs, response="declined",
                           skip="needsAction" if restore == "declined" else restore)
        if status == "yes" or contested:
            return replace(obs, response="accepted", skip="")
        if obs.skip:
            return replace(obs, response=obs.skip, skip="")
        return obs
    if status == "no":
        return replace(obs, transparent=True, skip="")
    if loser:
        return replace(obs, transparent=True, skip=obs.skip or "opaque")
    return replace(obs, transparent=False, skip="")


def instance_id(remote_id: str, occ) -> str:
    """Google's id of one instance of a repeating event."""
    if occ.event.all_day:
        return f"{remote_id}_{occ.recurrence_id:%Y%m%d}"
    return f"{remote_id}_{occ.start.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}"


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
        self.attendance = bool(config.get("attendance", "push" in self.wanted))
        self.attend_days = int(config.get("attend_days", 60))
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
        if not dry_run:
            store.set_state(self.name, color.KEY, self.api.calendar_color())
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
        if item.get("recurringEventId") and not link \
                and self._attendance_only(store, item, fields, report, dry_run):
            return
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
        if color.KEY not in meta:
            event.meta.pop(color.KEY, None)
        event.meta.update(meta)
        if tags:
            event.tags = tags | (self.tags if event.origin == self.name else set())
        if self.attendance:
            self._take_signal(store, event, item, None, dry_run)
        if item.get("recurringEventId"):
            if not self._split_instance(store, item, event, dry_run):
                report.notes.append(f"skipping instance of unknown event {fields['title']!r}")
                return
        (report.created if is_new else report.updated).append(event.uid)
        if not dry_run:
            store.save(event)
            store.set_link(self.name, event.uid, rid, item.get("etag", ""),
                           event.content_hash(), link.mode if link else "")

    def _take_signal(self, store, event, item, rid, dry_run) -> bool:
        """Set the event's (or with rid, the occurrence's) attendance status
        from the item, unless it shows what timeless last sent.  Return
        whether the event changed."""
        sig = observe(item)
        key = f"signal:{item['id']}"
        if store.get_state(self.name, key) == json.dumps(asdict(sig)):
            return False
        if not dry_run:
            store.set_state(self.name, key, json.dumps(asdict(sig)))
        says, status = interpret(sig)
        before = dict(event.meta)
        if says:
            attend.set_status(event, status, rid)
        return event.meta != before

    def _attendance_only(self, store, item, fields, report, dry_run) -> bool:
        """Handle a modified instance that differs from its series only in
        attendance (by recording it as an occurrence override).  Return
        whether it was one."""
        master = self._master(store, item)
        if master is None:
            return False
        orig = self._original_start(item, master)
        start = fields["start"].replace(tzinfo=ZoneInfo(fields["tz"]))
        if (start != orig.replace(tzinfo=master.zone) or fields["all_day"] != master.all_day
                or fields["duration"] != master.duration
                or (fields["title"], fields["location"], fields["description"])
                != (master.title, master.location, master.description)):
            return False
        if self.attendance and self._take_signal(store, master, item, orig, dry_run):
            report.updated.append(master.uid)
            if not dry_run:
                self._save_synced(store, master)
        else:
            report.unchanged += 1
        return True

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
            item = self._update(link.remote_id, body) if link else self.api.insert(body)
            store.set_link(self.name, event.uid, item["id"], item.get("etag", ""), digest, mode)
        for uid, link in links.items():
            if uid in wanted:
                continue
            report.deleted.append(uid)
            if not dry_run:
                self.api.delete(link.remote_id)
                store.drop_link(self.name, uid)
        if self.attendance:
            self._push_attendance(store, now, report, dry_run)
        return report

    def _update(self, remote_id: str, body: dict) -> dict:
        """Replace the fields timeless manages, keeping all others."""
        item = self.api.get(remote_id)
        for key in MANAGED:
            item.pop(key, None)
        skip = item.get("extendedProperties", {}).get("private", {}).get(SKIP)
        item.update(body)
        if skip:
            item["extendedProperties"]["private"][SKIP] = skip
        return self.api.update(remote_id, item)

    def _push_attendance(self, store, now, report, dry_run):
        """Send attendance of events and occurrences in the coming
        attend_days, with conflicts resolved by importance."""
        lo, hi = now, now + timedelta(days=self.attend_days)
        occs = query.window(store.events(), lo, hi)
        losers = {(o.event.uid, o.start) for o, s in zip(occs, attend.skipped(occs))
                  if s is not None and s.winner is not None}
        contested = {(o.event.uid, o.start) for o, c in zip(occs, attend.contested(occs)) if c}
        sent = 0
        for link in store.links(self.name):
            event = store.get(link.uid)
            if link.mode == "redacted" or event is None or event.deleted:
                continue
            mine = recur.occurrences(event, lo, hi)
            if not mine:
                continue
            if event.rrule:
                series, _ = attend.parse(event.meta.get(attend.KEY, ""))
                master, n = self._send_signal(store, link, link.remote_id, None,
                                              series, False, False, dry_run)
                sent += n
            for occ in mine:
                key = (event.uid, occ.start)
                gid = instance_id(link.remote_id, occ) if event.rrule else link.remote_id
                default = master if event.rrule else None
                _, n = self._send_signal(store, link, gid, default, attend.explicit_status(occ),
                                         key in losers, key in contested, dry_run)
                sent += n
        if sent:
            report.notes.append(f"{'would set' if dry_run else 'set'} attendance on {sent} "
                                f"event{'s' if sent != 1 else ''}")

    def _send_signal(self, store, link, gid, default, status, loser, contested,
                     dry_run) -> tuple[Signal | None, int]:
        """Make Google's signal on gid show timeless's view.  ``default``
        is the signal assumed when none is known for gid.  Return the
        resulting signal and how many events were written."""
        key = f"signal:{gid}"
        known = store.get_state(self.name, key)
        obs = Signal(**json.loads(known)) if known else default
        if obs is not None and wanted(obs, status, loser, contested) == obs:
            return obs, 0
        if dry_run:  # counts only changes to signals already known
            return obs and wanted(obs, status, loser, contested), int(obs is not None)
        item = self.api.get(gid)
        obs = observe(item)
        want = wanted(obs, status, loser, contested)
        written = 0
        if want != obs:
            item = self.api.update(gid, apply_signal(item, want))
            written = 1
        store.set_state(self.name, key, json.dumps(asdict(want)))
        if gid == link.remote_id:
            store.set_link(self.name, link.uid, gid, item.get("etag", ""), link.hash, link.mode)
        return want, written
