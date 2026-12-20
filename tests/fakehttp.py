import json


class FakeHTTP:
    """Canned responses keyed by URL prefix; records every request."""

    def __init__(self, routes: dict[str, object]):
        self.routes = routes
        self.requests: list[tuple] = []

    def _answer(self, url):
        for prefix, body in self.routes.items():
            if url.startswith(prefix):
                return body if isinstance(body, str) else json.dumps(body)
        raise AssertionError(f"unexpected request {url}")

    def get(self, url, params=None, headers=None):
        self.requests.append(("GET", url, params, headers))
        return self._answer(url)

    def post(self, url, data, headers=None):
        self.requests.append(("POST", url, data, headers))
        return self._answer(url)
