# Repeating meetings, cancellations and moves

## Create a repeating meeting

```
timeless add "Group meeting" "tue 14:00" -r weekly
timeless add "Standup" "mon 9:30" -d 15m -r weekdays
timeless add "Lab sync" "mon 11:00" -r weekly --days mo,th
timeless add "Collab call" "2027-01-07 16:00" -r weekly --every 2 --until 2027-06-30
timeless add "Review" "2027-01-15 10:00" -r monthly --count 6
```

The `--repeat` choices are `daily`, `weekly`, `weekdays`, `monthly` and
`yearly`.  Refine them with `--every N`, `--days`, `--count` or `--until`.
For rules these options can't express, give a raw RFC 5545 rule:

```
timeless add "Board" "2027-01-05 15:00" --rrule "FREQ=MONTHLY;BYDAY=1TU"
```

Repeating meetings keep their local wall-clock time across daylight
saving changes.  If a meeting is anchored in another zone, give the
event its own zone with `--tz Europe/Zurich`.  It is then shown in your
local time.

## Cancel one meeting

The group meeting falls on a holiday:

```
timeless cancel "group meeting" 2026-12-29
```

Cancel several at once by listing more dates.  If a meeting happens
more than once on the same day, add the time, as in `"2027-01-05 14:00"`.
To undo a cancellation:

```
timeless cancel "group meeting" 2026-12-29 --undo
```

## Move one meeting

To move a single meeting, split it off the series and change it:

```
timeless change "group meeting" --on 2027-01-05 -s "2027-01-06 15:00"
```

The series skips 2027-01-05, and a separate one-off entry appears on
2027-01-06.  The one-off keeps the series' Zoom and other metadata.
The title still refers to the series, so later commands like
`change "group meeting"` act on the series.

## Change the whole series

```
timeless change "group meeting" -s "tue 15:00"      # restart the series next Tuesday at 15:00
timeless change "group meeting" --every 2            # make it biweekly
timeless change "group meeting" -r none              # stop repeating
```

## End a series

The meeting series is over:

```
timeless cancel "group meeting" --from 2027-03-01
```

Meetings before 2027-03-01 stay in the calendar.  To delete every
occurrence, past ones included, use `timeless remove "group meeting"`.

`timeless show event "group meeting"` shows the rule, its end date and
every upcoming cancelled date.  Of the past ones, it shows only the
most recent and how many came before it.
