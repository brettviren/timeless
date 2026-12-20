# Google Calendar

timeless reads and writes Google calendars.  Use as many as you like,
across several Google accounts.

## Install with Google support

```
uv tool install 'timeless[google] @ git+https://github.com/brettviren/timeless'
```

## Get an OAuth client

Google requires an OAuth client that you create once:

1. In the [Google Cloud console](https://console.cloud.google.com/),
   create a project and enable the **Google Calendar API**.
2. Under *APIs & Services → OAuth consent screen*, configure an
   "External" app and add yourself, plus any other accounts you'll use,
   as test users.
3. Under *Credentials*, create an **OAuth client ID** of type *Desktop
   app* and download its JSON file.
4. Save the file as `~/.config/timeless/google-client.json`.  To keep
   it elsewhere, give its path with the `credentials` key in an
   endpoint's config.

## Configure calendars

```toml
[endpoints.gwork]
type = "google"
account = "work"          # names the sign-in; endpoints may share one
calendar_id = "primary"
tags = ["work"]
```

Sign in once per account.  This opens a browser:

```
timeless admin auth gwork
```

The token is saved in `~/.local/share/timeless/google/ACCOUNT.json`.
To list the calendars the account can see, with their ids:

```
timeless admin remote gwork
```

Add an endpoint for each calendar you want.  Use the same `account`
for calendars of the same Google account.

## Sync

```
timeless sync            # all endpoints
timeless sync gwork -n   # dry run of one
```

The first pull reads the whole calendar.  Later pulls fetch only what
changed.  Events pulled from Google keep a record of the calendar
they came from (`from: gwork` in `show event`) and get the endpoint's
`tags`.

By default, nothing is pushed to a Google calendar except changes to
its own events.  To send other events there, give a `push` rule.  To
send them as busy time only, add a `redact` rule.  See
[tags and routing](tags-and-routing.md).

## What is carried over

- Title, time, time zone, all-day, location, description, repetition
  (RRULE) and cancelled occurrences go in both directions.
- A meeting moved or cancelled in Google becomes a split-off event or
  a cancelled occurrence in timeless, like `change --on` and `cancel`
  make.
- Zoom links in Google's conference data, location or description,
  Google Meet links and Indico URLs become metadata.
- On push, timeless appends a block with join details (the
  `gcal-extra` template) to the description.  To change it, override
  the template, or set `extra_template = ""` to leave it out.  The
  block is removed again when the event is pulled.
- timeless keeps each event's id, tags and metadata in private event
  properties.  These let several timeless stores, for example on
  different accounts, recognize the same event.
