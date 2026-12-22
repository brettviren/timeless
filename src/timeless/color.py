"""Event colors: what color an event has and how to show it readably.

Every source of events (an endpoint, or "cli" for events made with
timeless itself) has a color.  It comes from, first to last:

  - the config file: "color" in the endpoint's table, or the top-level
    "color" for events made with timeless;
  - the source itself, e.g. a Google calendar's color, which endpoints
    keep as the state "color" (Store.set_state);
  - an automatic choice from PALETTE, the first not taken by another
    source.

An event takes its source's color unless its meta key "color" gives
its own.

Colors are "#rrggbb" strings.  For display, readable() moves a color
toward white or black until text in it has enough contrast with the
background, and quantize256()/quantize16() fit it to terminals with
fewer colors.
"""

from collections.abc import Iterable

from .config import Settings
from .model import Event
from .store import Store

KEY = "color"
LOCAL = "cli"

RGB = tuple[int, int, int]

# Google Calendar's event colors by colorId, as its web interface shows them.
GOOGLE = {
    "1": ("lavender", "#7986cb"), "2": ("sage", "#33b679"), "3": ("grape", "#8e24aa"),
    "4": ("flamingo", "#e67c73"), "5": ("banana", "#f6bf26"), "6": ("tangerine", "#f4511e"),
    "7": ("peacock", "#039be5"), "8": ("graphite", "#616161"), "9": ("blueberry", "#3f51b5"),
    "10": ("basil", "#0b8043"), "11": ("tomato", "#d50000"),
}

NAMES = {
    "red": "#e15759", "orange": "#f28e2b", "yellow": "#edc948", "green": "#59a14f",
    "teal": "#76b7b2", "cyan": "#17becf", "blue": "#4e79a7", "purple": "#b07aa1",
    "pink": "#ff9da7", "brown": "#9c755f", "grey": "#bab0ac", "gray": "#bab0ac",
    "black": "#000000", "white": "#ffffff",
} | {name: hex_ for name, hex_ in GOOGLE.values()}

# automatic source colors, distinct hues first
PALETTE = ["#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#b07aa1", "#76b7b2",
           "#edc948", "#ff9da7", "#9c755f", "#17becf", "#bcbd22", "#bab0ac"]

DEFAULT = "#bab0ac"


def parse(text: str) -> str:
    """A color given as #rrggbb, #rgb or a name (see NAMES), as #rrggbb."""
    word = text.strip().lower()
    if word in NAMES:
        return NAMES[word]
    digits = word.removeprefix("#")
    if len(digits) == 3:
        digits = "".join(c * 2 for c in digits)
    if len(digits) != 6 or any(c not in "0123456789abcdef" for c in digits):
        raise ValueError(f"bad color {text!r}: give #rrggbb or a name "
                         f"({', '.join(sorted(NAMES))})")
    return "#" + digits


def rgb(color: str) -> RGB:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def to_hex(c: RGB) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, round(v))) for v in c))


# ---- which color


def sources(names: Iterable[str], configured: dict[str, str | None],
            remote: dict[str, str | None]) -> dict[str, tuple[str, str]]:
    """The color of each source name, and where it comes from: "config",
    "remote" (what the source itself says) or "auto" (the first PALETTE
    color no other source has, cycling when all are taken)."""
    out = {}
    for name in names:
        if configured.get(name):
            out[name] = parse(configured[name]), "config"
        elif remote.get(name):
            out[name] = parse(remote[name]), "remote"
    taken = {c for c, _ in out.values()}
    free = [c for c in PALETTE if c not in taken] or PALETTE
    auto = [n for n in names if n not in out]
    for i, name in enumerate(auto):
        out[name] = free[i % len(free)], "auto"
    return {n: out[n] for n in names}


def described(settings: Settings, store: Store) -> dict[str, tuple[str, str]]:
    """Colors of the sources, as sources() gives them: "cli", configured
    endpoints in config order, then others events in the store came from."""
    names = [LOCAL] + [n for n in settings.endpoints if n != LOCAL]
    names += [n for n in store.origins() if n not in names]
    configured = {n: cfg.get(KEY) for n, cfg in settings.endpoints.items()}
    configured[LOCAL] = settings.color
    return sources(names, configured, {n: store.get_state(n, KEY) for n in names})


def for_store(settings: Settings, store: Store) -> dict[str, str]:
    """The color of each source, by name."""
    return {n: c for n, (c, _) in described(settings, store).items()}


def of(event: Event, source_colors: dict[str, str]) -> str:
    """The event's color: its own, else its source's."""
    own = event.meta.get(KEY)
    if own:
        try:
            return parse(own)
        except ValueError:
            pass
    return source_colors.get(event.origin, DEFAULT)


def own(event: Event) -> bool:
    """Whether the event has a color of its own."""
    return bool(event.meta.get(KEY))


def google_id(color: str) -> str:
    """The Google event colorId nearest to color."""
    return min(GOOGLE, key=lambda k: distance(rgb(color), rgb(GOOGLE[k][1])))


def google_color(color_id: str) -> str | None:
    entry = GOOGLE.get(str(color_id))
    return entry[1] if entry else None


# ---- showing it


def distance(a: RGB, b: RGB) -> float:
    """How different two colors look ("redmean" weighted RGB distance)."""
    rm = (a[0] + b[0]) / 2
    dr, dg, db = (x - y for x, y in zip(a, b))
    return ((2 + rm / 256) * dr * dr + 4 * dg * dg + (2 + (255 - rm) / 256) * db * db) ** 0.5


def luminance(c: RGB) -> float:
    """WCAG relative luminance, 0 (black) to 1 (white)."""
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: RGB, b: RGB) -> float:
    """WCAG contrast ratio, 1 to 21."""
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def is_dark(c: RGB) -> bool:
    return luminance(c) < 0.18


def mix(a: RGB, b: RGB, t: float) -> RGB:
    """a moved the fraction t of the way to b."""
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def readable(color: str, background: RGB, ratio: float = 4.5) -> str:
    """color, lightened on a dark background or darkened on a light one
    just enough for text in it to have the contrast ratio."""
    c = rgb(color)
    toward = (255, 255, 255) if is_dark(background) else (0, 0, 0)
    for step in range(21):
        out = mix(c, toward, step / 20)
        if contrast(out, background) >= ratio:
            return to_hex(out)
    return to_hex(toward)


def tint(color: str, background: RGB, strength: float = 0.35) -> str:
    """A background shade of color: the terminal background moved
    toward it, so the usual text color stays readable on it."""
    return to_hex(mix(background, rgb(color), strength))


def raised(background: RGB, strength: float = 0.08) -> str:
    """The background set apart a little: lighter if it is dark, darker
    if it is light (for today in the views)."""
    toward = (255, 255, 255) if is_dark(background) else (0, 0, 0)
    return to_hex(mix(background, toward, strength))


def text_on(color: str) -> str:
    """Black or white, whichever reads better on color."""
    c = rgb(color)
    return "#000000" if contrast(c, (0, 0, 0)) >= contrast(c, (255, 255, 255)) else "#ffffff"


# ---- fewer colors

ANSI16 = [(0, 0, 0), (205, 0, 0), (0, 205, 0), (205, 205, 0), (0, 0, 238), (205, 0, 205),
          (0, 205, 205), (229, 229, 229), (127, 127, 127), (255, 0, 0), (0, 255, 0),
          (255, 255, 0), (92, 92, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255)]
_CUBE = [0, 95, 135, 175, 215, 255]


def _index256(index: int) -> RGB:
    if index < 16:
        return ANSI16[index]
    if index >= 232:
        v = 8 + 10 * (index - 232)
        return v, v, v
    index -= 16
    return _CUBE[index // 36], _CUBE[index // 6 % 6], _CUBE[index % 6]


def quantize256(color: str) -> int:
    """The nearest xterm 256-color palette index (cube or grey ramp)."""
    c = rgb(color)
    cube = 16 + 36 * _near(c[0]) + 6 * _near(c[1]) + _near(c[2])
    grey = 232 + max(0, min(23, round((sum(c) / 3 - 8) / 10)))
    return min((cube, grey), key=lambda i: distance(c, _index256(i)))


def _near(v: int) -> int:
    return min(range(6), key=lambda i: abs(_CUBE[i] - v))


def quantize16(color: str) -> int:
    """The nearest of the 16 ANSI colors (by their usual xterm values)."""
    c = rgb(color)
    return min(range(16), key=lambda i: distance(c, ANSI16[i]))
