"""Registry of calendar endpoint types.

Built-in types are listed here.  Other packages may add types through
the "timeless.endpoints" entry point group (see base.py).
"""

from importlib import import_module
from importlib.metadata import entry_points

from ..config import Settings
from .base import Endpoint, EndpointError, SyncReport

__all__ = ["Endpoint", "EndpointError", "SyncReport", "endpoint_types", "make_endpoint"]

BUILTIN = {
    "org": "timeless.endpoints.org:OrgEndpoint",
    "google": "timeless.endpoints.google:GoogleEndpoint",
    "indico": "timeless.endpoints.indico:IndicoEndpoint",
    "when2meet": "timeless.endpoints.when2meet:When2meetEndpoint",
}
GROUP = "timeless.endpoints"


def _load(spec: str) -> type[Endpoint]:
    module, _, attr = spec.partition(":")
    return getattr(import_module(module), attr)


def endpoint_types() -> dict[str, type[Endpoint]]:
    types = {name: _load(spec) for name, spec in BUILTIN.items()}
    for ep in entry_points(group=GROUP):
        types[ep.name] = ep.load()
    return types


def make_endpoint(name: str, config: dict, settings: Settings) -> Endpoint:
    kind = config.get("type")
    types = endpoint_types()
    if kind not in types:
        raise EndpointError(f"endpoint {name!r} has unknown type {kind!r}, "
                            f"known: {', '.join(sorted(types))}")
    return types[kind](name, config, settings)
