"""Endpoint types that are planned but not yet implemented.

They are registered so their configuration can be written and validated
now; syncing them raises an EndpointError.
"""

from .base import Endpoint, EndpointError


class _Planned(Endpoint):
    implemented = False

    def _todo(self, *args, **kwds):
        raise EndpointError(f"the {self.type_name} endpoint is not yet implemented")

    pull = push = _todo


class IndicoEndpoint(_Planned):
    """Indico events and categories via the Indico HTTP export API.

    Planned config: server, category or events, api_token.  Pull-only:
    each Indico event becomes a store event with indico.* meta.
    """

    type_name = "indico"
    description = "Indico events and categories (planned)"
    directions = frozenset({"pull"})
    default_direction = "pull"


class When2meetEndpoint(_Planned):
    """when2meet polls.

    Planned: push creates a poll for a candidate date range; pull reads
    availability and proposes an event.
    """

    type_name = "when2meet"
    description = "when2meet availability polls (planned)"
