# Colors

Each meeting has a color, so you can tell at a glance where it came
from or what kind it is.  Listings (`show day`, `show week`, `show
next`, `show event`, `show list`) and the [interactive
calendar](tui.md) use it.

## Where colors come from

Every source of events has a color: each endpoint, and `cli` for
events made with timeless itself.  The first of these that applies
gives it:

1. The config file: `color` in the endpoint's table, or the top-level
   `color` for events made with timeless.
2. The source itself.  A Google calendar has the color your calendar
   list shows for it.
3. An automatic choice: the first of a palette of distinct colors that
   no other source has.

```toml
color = "teal"              # events made with timeless

[endpoints.gwork]
type = "google"
color = "#3f51b5"           # instead of the calendar's own

[endpoints.agenda]
type = "org"
path = "~/org/timeless.org"   # no color: chosen automatically
```

`timeless admin colors` shows each source's color and where it comes
from (`config`, `remote` or `auto`).

A meeting takes its source's color unless it has its own:

```
timeless add "Review" "tue 10:00" --color tomato
timeless change review --color "#e15759"
timeless change review --color ""        # back to the source's color
```

In the calendar's form, the Color field does the same.  A color is
`#rrggbb`, `#rgb` or a name: `red orange yellow green teal cyan blue
purple pink brown grey black white`, or one of Google's event colors,
`lavender sage grape flamingo banana tangerine peacock graphite
blueberry basil tomato`.

A meeting's own color is its event color in Google Calendar, in both
directions.  Google has only those eleven event colors, so a color set
in timeless is shown in Google as the nearest one.  timeless keeps your
exact color unless you change it in Google.

## How colors are shown

Text in a meeting's color must stay readable, so timeless lightens a
color on a dark background, or darkens it on a light one, just enough
for good contrast (the WCAG 4.5:1 ratio).  It asks the terminal for
its background color when it starts.  If your terminal doesn't answer,
timeless guesses from `COLORFGBG`, and if that isn't set it assumes a
dark background.  The calendar uses its dark or light theme to match.

Colors are fit to what the terminal can show: full color when
`COLORTERM` is `truecolor` or `24bit`, or in kitty; 256 colors when
`TERM` says `256color`; the 16 basic colors otherwise.  Output to a
pipe or file has no color, and neither does any output when `NO_COLOR`
is set.  `render` never adds color, since its output usually goes to
other programs.

Each meeting in a listing starts with a swatch of its color: a colored
dot, or in [kitty](https://sw.kovidgoyal.net/kitty/) a small image
drawn with kitty's graphics protocol.  The images use kitty's Unicode
placeholders, so they scroll with the text and also work in the
calendar.  Inside tmux, timeless uses the dot.

Change any of this in the `[display]` table:

```toml
[display]
background = "auto"   # or "dark", "light" or a color like "#fdf6e3"
color = "auto"        # "always" or "never"
graphics = "auto"     # "never" for a dot instead of kitty images
```

The `--color always|never` option does the same as `color` for one
command:

```
timeless --color always show week | less -R
```
