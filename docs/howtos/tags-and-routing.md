# Tags and routing

timeless holds the union of all your calendars.  Tags decide where each
event goes and how much of it is shown there.

## Tag events

```
timeless add "DUNE collab call" "thu 10:00" -r weekly -T dune
timeless add "Dentist" "2027-01-06 10:00" -T health
timeless tag add dentist private      # add tags later
timeless tag remove dentist private
timeless change dentist -T personal --untag health
```

Events pulled from an endpoint get that endpoint's `tags` (see below).
`timeless show event NAME` shows an event's tags and where it came from.

## Tag tags

A tag can itself be tagged, which builds a hierarchy:

```
timeless tag nest dune work          # dune events count as work
timeless tag nest bnl work
timeless tag nest health personal
timeless tag list
personal (1)
  health (0)
work (0)
  bnl (0)
  dune (1)
```

The counts are of events tagged directly.  A tag may have several
parents.  `timeless tag unnest dune work`
removes a link.

## Rules

A rule is a boolean expression over tags:

```
work
work and not private
(dune or bnl) & !travel
proj-*                     any tag starting with "proj-"
true                       everything
```

`not`/`!` binds tighter than `and`/`&`, which binds tighter than
`or`/`|`.  A tag in a rule matches an event that has the tag or any
tag nested under it.  Rules can also use pseudo tags:

| pseudo tag       | matches                                                   |
|------------------|-----------------------------------------------------------|
| `from:cli`       | events added with the command line                        |
| `from:NAME`      | events first pulled from endpoint NAME                    |
| `is:all-day`     | all-day events                                            |
| `is:repeating`   | repeating events                                          |
| `is:info`        | events you don't attend (see [attendance](attendance.md)) |

Try a rule against your events:

```
timeless tag check "work and not from:gwork"
```

Rules also filter listings:

```
timeless show -w work week
timeless show -w "not personal" next -n 5
timeless render -w dune zoom-url
```

## Route events to endpoints

Each endpoint in the config file can have these keys:

| key            | meaning                                                         |
|----------------|-----------------------------------------------------------------|
| `tags`         | tags given to events first pulled from this endpoint            |
| `push`         | rule choosing which events are sent there                       |
| `redact`       | rule choosing which of those are sent only as busy time         |
| `redact_title` | title of redacted events (default `Busy`)                       |

An event always goes back to the endpoint it came from, in full.

For example, with separate work and personal Google calendars:

```toml
[endpoints.gwork]
type = "google"
calendar_id = "me@work.example"
account = "work"
tags = ["work"]
push = "work or personal"   # copy personal events here...
redact = "personal"         # ...but only as "Busy"

[endpoints.gpersonal]
type = "google"
calendar_id = "primary"
account = "home"
tags = ["personal"]
push = "work and not private"   # work events in full, except private ones
```

Colleagues who look at your work calendar see when you're busy with
personal things but not what they are.  Your personal calendar shows
your work meetings.

## What happens to changes

- An edit made at an endpoint to an event that came from it, or that
  was sent there in full, comes back into the store at the next sync.
  From there it goes to every other endpoint the event is routed to.
- Deleting such an event at the endpoint deletes it from the store.
- Edits to redacted copies are ignored.  A deleted redacted copy is
  sent again.
- If an event no longer matches an endpoint's `push` rule, its copy
  there is deleted.
- Each sync pulls from every endpoint before pushing to any.  When both
  sides changed the same event, the endpoint's version wins.
