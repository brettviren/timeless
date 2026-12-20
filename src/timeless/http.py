"""Minimal HTTP for endpoints, using only the standard library.

Endpoints take an ``http`` object with get() and post() so tests can
substitute canned responses.
"""

import urllib.parse
import urllib.request

USER_AGENT = "timeless/0.1 (+https://github.com/brettviren/timeless)"


class HTTPError(Exception):
    pass


class HTTP:
    def __init__(self, timeout: float = 30):
        self.timeout = timeout

    def _open(self, req) -> str:
        req.add_header("User-Agent", USER_AGENT)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                charset = resp.headers.get_content_charset() or "utf-8"
                return resp.read().decode(charset, errors="replace")
        except OSError as err:  # URLError and HTTPError are OSErrors
            raise HTTPError(f"{req.full_url}: {err}") from err

    def get(self, url: str, params: dict | None = None, headers: dict | None = None) -> str:
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        return self._open(urllib.request.Request(url, headers=headers or {}))

    def post(self, url: str, data: dict, headers: dict | None = None) -> str:
        body = urllib.parse.urlencode(data).encode()
        return self._open(urllib.request.Request(url, data=body, headers=headers or {}))
