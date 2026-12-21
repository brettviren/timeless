"""An in-memory stand-in for timeless.endpoints.google.GoogleAPI."""

import copy
import itertools
from datetime import datetime, timezone

_ids = itertools.count(1)


class FakeGoogle:
    def __init__(self, tz="America/New_York"):
        self.tz = tz
        self.items: dict[str, dict] = {}
        self.version = 0
        self.changed: dict[str, int] = {}
        self.calls: list[str] = []
        self.color = "#9fe1e7"

    def _touch(self, item):
        self.version += 1
        item["etag"] = f'"{self.version}"'
        self.items[item["id"]] = item
        self.changed[item["id"]] = self.version
        return copy.deepcopy(item)

    # the GoogleAPI interface

    def timezone(self):
        return self.tz

    def list_events(self, sync_token=None):
        since = int(sync_token or 0)
        items = [copy.deepcopy(self.items[i]) for i, v in self.changed.items() if v > since]
        return items, str(self.version)

    def get(self, event_id):
        self.calls.append("get")
        if event_id in self.items:
            return copy.deepcopy(self.items[event_id])
        return self.instance(event_id)

    def instance(self, event_id):
        """An unmodified instance of a repeating event, as Google makes up."""
        master_id, _, stamp = event_id.rpartition("_")
        master = copy.deepcopy(self.items[master_id])
        when = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        length = (datetime.fromisoformat(master["end"]["dateTime"])
                  - datetime.fromisoformat(master["start"]["dateTime"]))
        tz = master["start"].get("timeZone")
        master.pop("recurrence", None)
        return dict(master, id=event_id, recurringEventId=master_id,
                    originalStartTime={"dateTime": when.isoformat(), "timeZone": tz},
                    start={"dateTime": when.isoformat(), "timeZone": tz},
                    end={"dateTime": (when + length).isoformat(), "timeZone": tz})

    def insert(self, body):
        self.calls.append("insert")
        return self._touch(dict(copy.deepcopy(body), id=f"g{next(_ids)}"))

    def update(self, event_id, body):
        self.calls.append("update")
        return self._touch(dict(copy.deepcopy(body), id=event_id))

    def delete(self, event_id):
        self.calls.append("delete")
        if event_id in self.items:
            self.remote_delete(event_id)

    def calendar_color(self):
        return self.color

    def calendars(self):
        return [{"id": "primary", "summary": "Me", "accessRole": "owner"}]

    # what a person might do in the Google web interface

    def remote_add(self, **item):
        item.setdefault("id", f"g{next(_ids)}")
        item.setdefault("status", "confirmed")
        return self._touch(item)

    def remote_edit(self, event_id, **changes):
        item = copy.deepcopy(self.items[event_id])
        item.update(changes)
        return self._touch(item)

    def remote_delete(self, event_id):
        item = {"id": event_id, "status": "cancelled"}
        for key in ("recurringEventId", "originalStartTime"):
            if key in self.items.get(event_id, {}):
                item[key] = self.items[event_id][key]
        self._touch(item)

    def by_uid(self, uid):
        for item in self.items.values():
            if item.get("extendedProperties", {}).get("private", {}).get("timeless_uid") == uid \
                    and item.get("status") != "cancelled":
                return item
        return None

    def live(self):
        return [i for i in self.items.values() if i.get("status") != "cancelled"]
