"""Event metadata helpers.

Metadata is flat string key/value pairs with dotted keys.  Well known keys:

  zoom.id, zoom.passcode, zoom.pwd, zoom.domain, zoom.url
  indico.url, indico.server, indico.event, indico.password
  url, phone, notes
"""

import html
import re
from urllib.parse import parse_qs, urlparse


def parse_assignments(items: list[str] | tuple[str, ...]) -> dict[str, str]:
    """Parse ["key=value", ...]."""
    out = {}
    for item in items:
        key, sep, val = item.partition("=")
        if not sep or not key.strip():
            raise ValueError(f"expected key=value, got {item!r}")
        out[key.strip()] = val
    return out


def parse_zoom(text: str) -> dict[str, str]:
    """Meta from a Zoom meeting id or join URL.

    A URL like https://example.zoom.us/j/123456789?pwd=XYZ gives zoom.url,
    zoom.domain, zoom.id and zoom.pwd (the URL passcode token).
    """
    text = text.strip()
    if "://" not in text:
        digits = re.sub(r"[\s-]", "", text)
        if not digits.isdigit():
            raise ValueError(f"not a Zoom meeting id or URL: {text!r}")
        return {"zoom.id": digits}
    url = urlparse(text)
    out = {"zoom.url": text, "zoom.domain": url.hostname or ""}
    m = re.search(r"/(?:j|w|wc/join|s)/(\d+)", url.path)
    if m:
        out["zoom.id"] = m[1]
    pwd = parse_qs(url.query).get("pwd")
    if pwd:
        out["zoom.pwd"] = pwd[0]
    return out


def parse_indico(text: str) -> dict[str, str]:
    """Meta from an Indico event (or category) URL."""
    text = text.strip()
    url = urlparse(text)
    if not url.scheme or not url.hostname:
        raise ValueError(f"not an Indico URL: {text!r}")
    out = {"indico.url": text}
    m = re.match(r"^(.*?)/(event|e|category)/([\w-]+)", url.path)
    prefix = m[1] if m else ""
    out["indico.server"] = f"{url.scheme}://{url.netloc}{prefix}"
    if m and m[2] in ("event", "e"):
        out["indico.event"] = m[3]
    elif m:
        out["indico.category"] = m[3]
    return out


def nest(flat: dict[str, str]) -> dict:
    """Turn {"zoom.id": "1"} into {"zoom": {"id": "1"}}.

    When a key is both a value and a prefix ("zoom" and "zoom.id") the
    value is kept under the nested key "value".
    """
    out: dict = {}
    for key in sorted(flat):
        node = out
        *path, last = key.split(".")
        for part in path:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {} if child is None else {"value": child}
                node[part] = child
            node = child
        if isinstance(node.get(last), dict):
            node[last]["value"] = flat[key]
        else:
            node[last] = flat[key]
    return out


ZOOM_URL_RE = re.compile(r"https://[\w.-]*zoom(?:gov)?\.us/(?:j|w|my|s)/[^\s\"'<>]+")
INDICO_URL_RE = re.compile(r"https?://[^\s\"'<>]*/(?:event|e)/\d+/?[^\s\"'<>]*")


def extract_links(text: str) -> dict[str, str]:
    """Meta for the first Zoom and Indico URLs found in free text."""
    out = {}
    m = ZOOM_URL_RE.search(text or "")
    if m:
        out.update(parse_zoom(m[0].rstrip(".,;)")))
    m = INDICO_URL_RE.search(text or "")
    if m and "indico" in m[0]:
        out.update(parse_indico(m[0].rstrip(".,;)")))
    return out


def html_to_text(text: str) -> str:
    """Rough plain text from the HTML some services put in descriptions."""
    if not re.search(r"<(br|p|div|a|b|i|span|ul|li)\b", text or "", re.I):
        return text or ""
    text = re.sub(r"<br\s*/?>|</p>|</div>|</li>", "\n", text, flags=re.I)
    text = re.sub(r"<a\s[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>",
                  lambda m: m[2] if m[2] == m[1] else f"{m[2]} ({m[1]})", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).strip()
