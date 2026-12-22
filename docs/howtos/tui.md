# The interactive calendar

```
uv tool install 'timeless[google,tui] @ git+https://github.com/brettviren/timeless'
timeless tui                 # this week
timeless tui -v month 2027-03-01
```

## Views

- **day**: each meeting with its time, title, location, Zoom, how it
  repeats, tags, importance and where it came from
- **week**: seven columns with the time and title of each meeting
- **month**: a grid with the hour and title of as many meetings as fit
  in each day, and "+N more" when some don't

The header shows the date and time to the minute at its right.  Today
is shaded a little lighter (darker on a light background) in the week
and month views, and the time of day on the left that holds the
present is highlighted wherever it is shown: the timeline's 15 minute
line, or the slot in a [scheduling](meet.md)'s day and week grids.

## Timeline

Press `v` in the day or week view to switch between the list and a
timeline.  The timeline shows 8 hours of the day, each line 15, 30 or
60 minutes: the finest that fits the terminal.  If even 60 minutes a
line doesn't fit, you get the list, and the heading says so.  Each
meeting is a block as long as it lasts.  Meetings that overlap sit
side by side.  All-day events are on a line of their own above.

`J` and `K` (or shift `↓` `↑`) scroll the 8 hours an hour later or
earlier.  "↑ N earlier" and "↓ N later" count each day's meetings
outside the window.  Selecting a meeting with `↑` `↓` scrolls to it.

Each meeting is in its [color](colors.md): a swatch and colored text
in the lists, a block shaded in its color on the timeline.

Meetings you don't attend are in italics, and meetings you would skip
for a more important one are struck through (see
[attendance](attendance.md)).  In the week view, ⓩ marks a meeting
with a Zoom link, and ▪ an all-day event in the week and month views.

Press `enter` on a meeting for all its details.  In the month view,
`enter` opens the day.

## The event view

The event view shows everything about one meeting, and at the bottom
the meetings just before and after it.  From there:

- `↑` `↓` go to the previous or next meeting, whatever day it is on
- `←` `→` go to the day before or after, to the meeting there nearest
  in time of day to the one you came from.  A day without meetings
  shows "no events"; keep going and the time of day is remembered.
- `d` `w` `m` open the day, week or month view with the meeting you
  got to selected
- `escape` goes back to the calendar view you came from, at that
  meeting

## Keys

| keys             | what                                             |
|------------------|--------------------------------------------------|
| `d` `w` `m`      | day, week, month view                            |
| `←` `→` (`h` `l`)| a day back, forward                              |
| `[` `]`          | a week back, forward                             |
| `{` `}`          | a month back, forward                            |
| `t`              | today                                            |
| `v`              | list or timeline (day and week views)            |
| `J` `K`          | scroll the timeline an hour later, earlier       |
| `↑` `↓` (`k` `j`)| the previous, next meeting of the day (in the month view, a week) |
| `enter`          | open the meeting (or, in the month view, the day) |
| `n`              | new event on the selected day                    |
| `e`              | edit the meeting (for a repeating one, the whole series) |
| `E`              | edit only this occurrence of a repeating meeting |
| `x`              | remove the meeting, or one occurrence of it      |
| `c`              | check: what a sync would change, changing nothing |
| `p` `u` `s`      | pull, push, sync all endpoints                   |
| `r`              | reload: read changes made outside the calendar   |
| `M`              | find a time to meet (see [meet](meet.md))        |
| `?`              | list the keys                                    |
| `q`, `escape`    | quit, or go back                                 |

The moves work in every view, so you can, for example, step a week
at a time through the day view.

## Editing

`n`, `e` and `E` open a form.  The fields take the same input as the
command line: start times like `tue 14:00` (a date alone makes an
all-day event), durations like `1h30m`, space separated tags, an
attendance marker like `no` or `yes 8`, a color like `teal` or
`#e15759` (empty for the source's color), and a raw RRULE for repetition.
Save with `ctrl+s` (or `enter` in a field) and cancel with `escape`.
Only the fields you change are applied.  If a field doesn't make sense,
the form says why and stays open.

## Changing what the views show

Each view's lines come from a template: `tui-day`, `tui-week`,
`tui-month`, and `detail` for a meeting's details.  Override any of
them like other [templates](meeting-links.md), for example in the
config file:

```toml
[templates]
tui-week = "{{ start.strftime('%H:%M') }} {{ title }}{% if location %} @{{ location }}{% endif %}"
```
