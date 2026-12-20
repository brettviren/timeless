# Getting started

This how-to adds a few entries and shows them.

## Install and check

```
uv tool install git+https://github.com/brettviren/timeless
timeless admin info
```

`admin info` shows the config file, database and time zone in use.  The
database is created the first time it is needed.  The time zone comes
from your system.  To set another, use `timezone = "Europe/Paris"` in
`~/.config/timeless/config.toml`, `TIMELESS_TZ` or `--tz`.

## Add entries

```
timeless add "Dentist" "2027-01-06 10:00" -d 45m -l "Main St"
timeless add "Lunch with Sam" "fri noon" -e 13:30
timeless add "Conference" 2027-03-15 -e 2027-03-18
```

- `START` accepts forms like `2027-01-06 10:00`, `tomorrow 9am`, `fri`,
  `next mon 14:00` or `+3d`.
- Give the length with `-d` (`45m`, `1h30m`, `2d`) or the end with `-e`.
  The default length is one hour.
- A start with no time makes an all-day entry.  For an all-day entry,
  the `-e` date is the last day it covers.

## Look at your calendar

```
timeless show next            # the next meeting (or the one happening now)
timeless show next -n 5       # the next five
timeless show today
timeless show day fri
timeless show week            # this week
timeless show week "next mon" # next week
timeless show list            # every entry, each repeating one listed once
timeless show event dentist   # all details of one entry
```

Each listing ends with a short id in parentheses.  Use that id or any
unique part of the title wherever a command takes an `EVENT`.

## Fix mistakes

```
timeless change dentist -s "2027-01-07 11:00" -d 1h
timeless change lunch -t "Lunch with Sam and Alex"
timeless remove conference
timeless admin restore conference   # changed your mind
```

`remove` keeps a record of the entry so `admin restore` can bring it
back.  Removed entries stay hidden until `admin purge` drops them for
good.
