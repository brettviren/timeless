# Google Calendar

timeless reads and writes Google calendars.  Use as many as you like,
across several Google accounts.

## Install with Google support

```
uv tool install 'timeless[google] @ git+https://github.com/brettviren/timeless'
```

## Get an OAuth client

Google only lets programs read and write your calendar through an
"OAuth client" that you register yourself.  You do this once, in the
browser, and it takes about ten minutes.  Google never needs to review
it, because only you will use it.

The Google Cloud console is large.  The search bar at the top of every
page is the easiest way to find things.  Type the name shown in
**bold** below and pick the matching result.  Also check that the
project selector next to Google Cloud's logo shows your project.  If it
doesn't, click it and pick your project.

### 1. Create a project

Open <https://console.cloud.google.com/>, accept the terms if asked,
and create a project, for example `timeless`.  Any name works, and
billing isn't needed.

### 2. Enable the Calendar API

Search for **Google Calendar API**, open it (it is in the
*Marketplace* results) and click **Enable**.

### 3. Set up the sign-in screen

Search for **Google Auth Platform**.  Older guides call this the
"OAuth consent screen", and searching for that name works too.  If it
says it isn't configured yet, click **Get started** and fill in the
four steps:

1. *App information*: an app name, for example `timeless`, and your
   email as the support email.
2. *Audience*: choose **External**.  "Internal" exists only for Google
   Workspace organizations and allows only accounts of that
   organization.
3. *Contact information*: your email.
4. *Finish*: agree to the policy, then click **Create**.

### 4. Add yourself as a test user

In the left menu of Google Auth Platform, open **Audience**.  Leave
*Publishing status* at "Testing".  Under *Test users*, click **Add
users** and add every Google account you'll sign in with.

In "Testing" mode, Google ends every sign-in after 7 days.  When a
sync reports that the sign-in expired, run `timeless admin auth`
again; it takes one click in the browser.  The **Publish app** button
on this page would avoid that, but Google asks a published app for
branding (logo, home page, privacy policy, terms of service and an
authorized domain you own), which isn't worth it for personal use.

### 5. Create the client

In the left menu, open **Clients** and click **Create client**:

- *Application type*: **Desktop app**
- *Name*: anything, for example `timeless`

Click **Create**.  The dialog that follows shows the client id and
secret.  Click **Download JSON** right away: Google shows the secret
only this once.  If you miss it, open the client, add a new secret,
and download the JSON again.

You don't need to set anything under *Data Access* (scopes).  timeless
asks for calendar access when you sign in.

### 6. Put the file in place

Save the downloaded file as `~/.config/timeless/google-client.json`:

```
mv ~/Downloads/client_secret_*.json ~/.config/timeless/google-client.json
```

To keep it elsewhere, give its path with the `credentials` key in an
endpoint's config.  One client serves every Google account you use,
whether personal or work.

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

In the browser:

- Pick the Google account that owns the calendar.
- Google warns "Google hasn't verified this app".  It is your own
  app, so click **Advanced**, then **Go to timeless (unsafe)**.
- On the permissions page, **tick the box** for access to your Google
  Calendar.  If you leave it unticked, timeless can't read or write
  anything.
- When the browser says the flow is complete, close the tab.

The token is saved in `~/.local/share/timeless/google/ACCOUNT.json`.
When a sync reports that the sign-in expired or was revoked (weekly,
in "Testing" mode), run `timeless admin auth` again.  A work account's administrator may block
apps that Google hasn't verified.  If so, sign in to that account
with a client created in a project of the work organization, using
the "Internal" audience.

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
