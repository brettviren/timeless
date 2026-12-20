"""Run configured endpoints against the store."""

from datetime import datetime

from .config import Settings
from .endpoints import Endpoint, EndpointError, SyncReport, make_endpoint
from .store import Store


def configured(settings: Settings, names: list[str] | None = None) -> list[Endpoint]:
    """Endpoints from the config, all or those named."""
    names = list(names or settings.endpoints)
    unknown = [n for n in names if n not in settings.endpoints]
    if unknown:
        raise EndpointError(f"no such endpoint configured: {', '.join(unknown)}")
    return [make_endpoint(n, settings.endpoints[n], settings) for n in names]


def run(store: Store, settings: Settings, now: datetime, names: list[str] | None = None,
        dry_run: bool = False, pull: bool = True, push: bool = True) -> list[SyncReport]:
    """Sync endpoints in config order.  All pulls happen before any push so
    that every endpoint pushes the merged result."""
    endpoints = configured(settings, names)
    reports = []
    for ep in endpoints:
        reports += ep.sync(store, now, dry_run, pull=pull, push=False)
    for ep in endpoints:
        reports += ep.sync(store, now, dry_run, pull=False, push=push)
    return reports
