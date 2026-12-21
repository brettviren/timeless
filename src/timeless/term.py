"""What the terminal can show: color depth, background, kitty graphics.

detect() works out a Display from the environment, the "display"
config table and, when asked, by querying the terminal for its
background color (OSC 11).  Display then turns event colors into
escape sequences: text colored readably for the background, and a
color swatch that is a small image in kitty (graphics protocol) and a
colored "●" elsewhere.

Kitty images are sent once per color with a "virtual placement" and
shown with Unicode placeholder cells (U+10EEEE), whose foreground color
names the image.  Placeholders are plain text to the program writing
them, so they work inside full screen programs such as the TUI.
"""

import base64
import os
import select
import zlib
from dataclasses import dataclass, field

from . import color

DEPTHS = ("none", "16", "256", "truecolor")
DARK, LIGHT = (0x12, 0x12, 0x12), (0xf0, 0xf0, 0xf0)

PLACEHOLDER = "\U0010eeee"
DIACRITICS = ["\u0305", "\u030d"]   # row/column 0 and column 1
SWATCH = "●"


@dataclass
class Display:
    depth: str = "truecolor"
    background: color.RGB = DARK
    kitty: bool = False            # kitty graphics protocol swatches
    sent: set[int] = field(default_factory=set)   # kitty images already sent

    @property
    def colored(self) -> bool:
        return self.depth != "none"

    @property
    def dark(self) -> bool:
        return color.is_dark(self.background)

    def sgr(self, hex_: str, background: bool = False) -> str:
        """The escape sequence selecting a color, fit to the depth."""
        base = 48 if background else 38
        if self.depth == "truecolor":
            r, g, b = color.rgb(hex_)
            return f"\x1b[{base};2;{r};{g};{b}m"
        if self.depth == "256":
            return f"\x1b[{base};5;{color.quantize256(hex_)}m"
        if self.depth == "16":
            i = color.quantize16(hex_)
            return f"\x1b[{(base - 8) + i % 8 + (60 if i >= 8 else 0)}m"
        return ""

    def paint(self, text: str, hex_: str) -> str:
        """text in the color, made readable on the background."""
        if not self.colored or not text:
            return text
        return f"{self.sgr(color.readable(hex_, self.background))}{text}\x1b[39m"

    def swatch(self, hex_: str) -> str:
        """Two cells showing the color: kitty graphics (sending the image
        first if needed) or a colored dot and a space."""
        if self.kitty:
            ident, send = self.image(hex_)
            return send + self.sgr_id(ident) + placeholder() + "\x1b[39m"
        if not self.colored:
            return ""
        return self.paint(SWATCH, hex_) + " "

    def image(self, hex_: str) -> tuple[int, str]:
        """The kitty image id of the color's swatch, and the escapes
        sending the image (empty if already sent)."""
        ident = image_id(hex_)
        send = "" if ident in self.sent else transmit(ident, dot(hex_))
        self.sent.add(ident)
        return ident, send

    def sgr_id(self, ident: int) -> str:
        return f"\x1b[38;2;{ident >> 16 & 255};{ident >> 8 & 255};{ident & 255}m"


def detect(config: dict | None = None, env: dict | None = None, tty: bool = True,
           query: bool = True) -> Display:
    """The display for output to a terminal (tty False: plain text).

    config is the "display" table: background (auto, dark, light or a
    color), color (auto, always, never) and graphics (auto, never).
    query lets an automatic background be asked of the terminal.
    """
    config = config or {}
    env = os.environ if env is None else env
    want = str(config.get("color", "auto")).lower()
    if want == "never" or (want == "auto" and (not tty or "NO_COLOR" in env
                                               or env.get("TERM") == "dumb")):
        return Display(depth="none")
    term = env.get("TERM", "")
    kitty_term = term == "xterm-kitty" or "KITTY_WINDOW_ID" in env
    if env.get("COLORTERM", "").lower() in ("truecolor", "24bit") or kitty_term:
        depth = "truecolor"
    elif "256color" in term:
        depth = "256"
    else:
        depth = "16"
    graphics = str(config.get("graphics", "auto")).lower()
    kitty = tty and graphics != "never" and kitty_term and "TMUX" not in env
    return Display(depth=depth, background=background(config, env, tty and query),
                   kitty=kitty)


def background(config: dict, env: dict, query: bool) -> color.RGB:
    """The terminal background: configured, asked of the terminal,
    guessed from COLORFGBG, or dark."""
    given = str(config.get("background", "auto")).lower()
    if given == "dark":
        return DARK
    if given == "light":
        return LIGHT
    if given != "auto":
        return color.rgb(color.parse(given))
    if query:
        answer = ask_background()
        if answer is not None:
            return answer
    fgbg = env.get("COLORFGBG", "")
    if fgbg:
        last = fgbg.split(";")[-1]
        if last.isdigit():
            return LIGHT if int(last) in (7, 15) else DARK
    return DARK


def parse_osc11(reply: str) -> color.RGB | None:
    """The color in a terminal's reply to OSC 11, e.g.
    "\\x1b]11;rgb:1e1e/1e1e/2e2e\\x1b\\\\"."""
    _, _, rest = reply.partition("rgb:")
    parts = rest.rstrip("\x07").split("\x1b")[0].split("/")
    if len(parts) != 3:
        return None
    try:
        return tuple(int(p, 16) * 255 // (16 ** len(p) - 1) for p in parts)
    except ValueError:
        return None


def ask_background(timeout: float = 0.15) -> color.RGB | None:
    """Ask the controlling terminal for its background color.  None if
    there is no terminal or it doesn't answer in time."""
    try:
        import termios
        import tty
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except (ImportError, OSError):
        return None
    try:
        old = termios.tcgetattr(fd)
    except termios.error:
        os.close(fd)
        return None
    reply = b""
    try:
        tty.setcbreak(fd, termios.TCSANOW)
        os.write(fd, b"\x1b]11;?\x1b\\")
        while not (reply.endswith(b"\x07") or reply.endswith(b"\x1b\\")):
            ready, _, _ = select.select([fd], [], [], timeout)
            if not ready:
                break
            reply += os.read(fd, 64)
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, old)
        os.close(fd)
    return parse_osc11(reply.decode("latin-1")) if reply else None


# ---- kitty graphics


def image_id(hex_: str) -> int:
    """The kitty image id of a color's swatch: the color itself as a 24
    bit number (so the placeholder's foreground is the color), never 0."""
    r, g, b = color.rgb(hex_)
    return (r << 16 | g << 8 | b) or 1


def dot(hex_: str, size: int = 32) -> tuple[bytes, int, int]:
    """RGBA pixels of a filled, antialiased circle in the color on
    transparency, with width and height."""
    r, g, b = color.rgb(hex_)
    center, radius = (size - 1) / 2, size * 0.42
    out = bytearray()
    for y in range(size):
        for x in range(size):
            d = ((x - center) ** 2 + (y - center) ** 2) ** 0.5
            alpha = max(0.0, min(1.0, radius - d + 0.5))
            out += bytes((r, g, b, round(alpha * 255)))
    return bytes(out), size, size


def transmit(ident: int, image: tuple[bytes, int, int], cols: int = 2, rows: int = 1,
             chunk: int = 4096) -> str:
    """Escape sequences sending an RGBA image to kitty with a virtual
    placement cols by rows cells, to be shown by placeholder()."""
    pixels, width, height = image
    data = base64.b64encode(zlib.compress(pixels)).decode()
    pieces = [data[i:i + chunk] for i in range(0, len(data), chunk)] or [""]
    out = []
    for n, piece in enumerate(pieces):
        more = int(n < len(pieces) - 1)
        if n == 0:
            keys = (f"a=T,U=1,q=2,f=32,o=z,i={ident},s={width},v={height},"
                    f"c={cols},r={rows},m={more}")
        else:
            keys = f"m={more}"
        out.append(f"\x1b_G{keys};{piece}\x1b\\")
    return "".join(out)


def placeholder(cols: int = 2) -> str:
    """Cells of row 0 of a virtual placement, the image named by the
    foreground color they are written in."""
    return "".join(PLACEHOLDER + DIACRITICS[0] + DIACRITICS[c] for c in range(cols))
