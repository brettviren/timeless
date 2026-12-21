# when2meet polls

## See a poll

```
timeless poll show "https://www.when2meet.com/?12345678-AbCdE"
Planning  (4 people: Alice, Bob, Carol, Dan)
Tue 2027-01-05 14:00-15:00  4: Alice, Bob, Carol, Dan
Wed 2027-01-06 10:00-10:30  3: Alice, Carol, Dan
```

The poll lists the times the most people can make, in your time zone.

## Fill in your availability

timeless marks you available in every poll slot that no event in the
store overlaps:

```
timeless poll fill URL --name "Brett" -n                    # preview
timeless poll fill URL --name "Brett" --busy "not is:all-day"
```

The preview prints one row per day, with `.` for free slots and `#`
for busy ones.  Without `-n`, timeless signs in to the poll under
`--name` and saves.  If you protected your poll entry with a password,
give it with `--password`.  `--busy` is a [tag rule](tags-and-routing.md)
that chooses which events make you unavailable.  The default is all
events.

Events you marked as information only (`timeless attend EVENT no`)
never make you unavailable.  With `--skip-below N` (or `skip_below = N`
in an endpoint), meetings of importance below N don't either: you
would skip them for a new meeting.  The preview shows such slots as
`-`.  See [attendance](attendance.md).

```
timeless poll fill URL --name "Brett" --skip-below 4 -n
Mon 2027-01-04  ..--.#..
```

A poll you return to can be configured as an endpoint, so that
`timeless sync` keeps your answers current:

```toml
[endpoints.planning-poll]
type = "when2meet"
url = "https://www.when2meet.com/?12345678-AbCdE"
name = "Brett"
busy = "not is:all-day"
skip_below = 4       # free during meetings of importance 0-3
direction = "push"   # "both" also reports the best times
```

when2meet has no official API.  timeless reads the poll page and
submits answers the way the page itself does, so this support is
experimental and may break if when2meet changes.  Polls on days of the
week, rather than specific dates, are not supported.
