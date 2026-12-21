# Attendance and importance

Not everything in your calendars is a meeting you go to.  A colleague's
calendar, a seminar series or a holiday list is there to inform you.
And of the meetings you do go to, some can be skipped when something
more important comes up.  timeless records both with an attendance
marker on each event.

## Markers

A marker has a status and an importance:

- status `yes`: you will be there (the default for every event), or
  `no`: the event is for information only.
- importance 0 to 9 (default 5): which of two overlapping meetings you
  would skip.  Higher matters more.

```
timeless attend "seminar" no            # information only
timeless attend "group meeting" -i 3    # can skip if needed
timeless attend "review" -i 9           # never skip
timeless attend "group meeting"         # show the markers
```

A calendar that is all information, such as a colleague's or a
holiday list, can mark its events when they are first pulled:

```toml
[endpoints.alice]
type = "google"
calendar_id = "alice@example.org"
direction = "pull"
attend = "no"
```

You can still change the marker of any one of its events.

## Repeating meetings

A marker on a repeating event applies to the whole series.  Override it
for single occurrences with `--on`:

```
timeless attend "group meeting" -i 3                    # the series
timeless attend "group meeting" --on 2027-01-12 -i 8    # this week it matters
timeless attend "group meeting" --on 2027-01-19 no      # away that week
timeless attend "group meeting" --on 2027-01-12 --clear # back to the series
timeless attend "group meeting" --clear                 # forget all markers
```

An override changes only what it gives: `--on DATE -i 8` keeps the
series' status.  Unlike `change --on`, an override doesn't split the
occurrence off the series, so the remote calendar is left as it is.

## Seeing conflicts

`show day` and `show week` mark events you won't be at:

```
Tue 2026-12-22
  14:00-15:00  Group meeting [skip for Review]  (afffcd01)
  14:30-15:30  Review  (b4213740)
  16:00-17:00  Seminar [info]  (c0ffee12)
```

Of two overlapping meetings you attend, the less important one is
skipped.  Meetings of equal importance are both kept: that conflict
is yours to resolve.  Templates can use `attend`, `importance`,
`skipped` and `skipped_for`.

## when2meet

When filling a poll, events marked `no` never make you busy.  With
`--skip-below N`, neither do meetings of importance below N:

```
timeless poll fill URL --name "Brett" --skip-below 4 -n
```

The preview shows `#` busy, `.` free and `-` free during a meeting you
would skip.  See [when2meet polls](when2meet.md).

## Google Calendar

Your answers to Google invitations, and "show as Free", are read as
attendance.  timeless sends its view back, including the outcome of
conflicts: the less important meeting is declined and ties are all
accepted, so they show as conflicts there too.  See [Google
Calendar](google-calendar-personal.md#attendance).

## Rules and sync

Events whose marker says `no` get the pseudo tag `is:info`, so rules
can use it, for example `push = "work and not is:info"`.

Markers are metadata, so they travel with the event to Google (as
private properties) and org files, and come back on pull.  Changing a
marker changes the event, so it is pushed to every endpoint holding
a copy.  Configure calendars you can only read with `direction =
"pull"`.  See [Google Calendar](google-calendar-personal.md).
