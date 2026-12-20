# Seeing meetings in org-agenda

The `org` endpoint writes your timeless entries to an org file that
Emacs org-agenda can show.  It can also read entries back, from that
file or from your own org files.

## Configure an endpoint

In `~/.config/timeless/config.toml`:

```toml
[endpoints.agenda]
type = "org"
path = "~/org/timeless.org"
direction = "both"      # pull, push or both (default)
# push = "work"         # tag rule: which events to write (default: all)
# redact = "private"    # tag rule: events written only as "Busy"
# tags = ["org"]        # tags given to entries first added in org
# horizon = 90          # days ahead to expand complicated repetition
```

Add the file to `org-agenda-files` in Emacs, then run:

```
timeless sync
```

`timeless admin endpoints` lists the endpoint types and the endpoints
you have configured.  `timeless sync agenda` syncs just one.
`timeless sync -n` shows what would change without changing anything.

## What the file looks like

```org
* Group meeting
:PROPERTIES:
:TIMELESS_UID: afffcd013d33437a96df8e63136f51ed
:zoom.id: 1612345678
:END:
<2026-12-22 Tue 14:00-15:00 +1w>
```

A simple repetition becomes an org repeater (`+1w`).  Org repeaters
can't express some rules: specific weekdays, an end date, cancelled
occurrences, or a different time zone.  Those entries get one timestamp
per meeting over the next `horizon` days instead, and are marked
`:TIMELESS_EXPANDED: t`.  Run `timeless sync` regularly, for example
from cron, to keep that window current.

## Editing in org

With `direction = "both"`, every sync first pulls, then rewrites the
file:

- To change a title, time, location, description or properties, edit
  the heading.  The next sync applies the change to the store.  For
  expanded entries, time changes are ignored.  Use `timeless change`
  for those.
- To add an entry, add a heading with an active timestamp, as in
  `* Call plumber` followed by `<2026-12-22 Tue 08:30>`.  The next sync
  adds it to the store and gives it a `TIMELESS_UID`.
- To delete an entry, delete its heading.  The next sync removes the
  event.  `timeless admin restore` brings it back.
- Entries written as "Busy" (see `redact`) are copies.  timeless
  ignores edits to them, and if you delete one, the next sync writes
  it again.

See [tags and routing](tags-and-routing.md) for `push` and `redact` rules.

timeless owns this file, and each push rewrites it.  Text that is not
part of an entry is lost.

## Import from your own org files

To read meetings from an org file you maintain yourself, without
timeless writing to it:

```toml
[endpoints.notes]
type = "org"
path = "~/org/notes.org"
direction = "pull"
tags = ["notes"]
```

Every heading with an active or `SCHEDULED` timestamp becomes an
entry.  TODO keywords, priorities and tags are stripped from the
title.  If a heading has an `:ID:` property, timeless uses it to
recognize the heading on later pulls.  Otherwise, it matches the
heading by title and first timestamp.
