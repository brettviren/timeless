# Google Calendar

timeless reads and writes Google calendars.  Use as many as you like,
across several Google accounts.

Google lets a program use your calendar only through an "OAuth client"
that you register.  This how-to uses a **Personal** OAuth app, which
takes about ten minutes to set up once per Google account.  Only the
account that creates it can sign in with it, and in return there's no
review by Google, no weekly sign-in and no "unverified app" warning.
For the alternatives, see [Google Calendar with a shared or verified
client](google-calendar-verified.md).

## Install with Google support

```
uv tool install 'timeless[google] @ git+https://github.com/brettviren/timeless'
```

## Get a Personal OAuth client

Sign in to the Google Cloud console with the Google account that owns
your calendars.  Billing isn't needed.

### 1. Create the Personal app

Open <https://console.cloud.google.com/auth/overview/personal> and
follow it, giving an app name such as `timeless` and your email.

Go straight to this address.  Don't start from "Google Auth Platform"
or "OAuth consent screen" in the console's menus or search: those lead
to a setup offering only "Internal" and "External", not "Personal".
An app's audience can't be changed to Personal later, so if you
already made an External app, start again with a new project at this
address.

### 2. Enable the Calendar API

Open the Calendar API page in the Cloud console:
<https://console.cloud.google.com/apis/library/calendar-json.googleapis.com>

Check that the project selector, next to Google Cloud's logo, shows
the project of your Personal app.  Then click **Enable**.

If you skip this step, signing in still works, but `timeless admin
remote` and `timeless sync` fail with "Google Calendar API has not
been used in project NNN before or it is disabled".  That message
includes a link to the right page.  Follow it, click **Enable**, wait a
minute or two, and try again.

### 3. Create the client

In the console, open the *Clients* page of Google Auth Platform
(<https://console.cloud.google.com/auth/clients>) and click **Create
client**:

- *Application type*: **Desktop app**
- *Name*: anything, for example `timeless`

Click **Create**.  The dialog that follows shows the client id and
secret.  Click **Download JSON** right away: Google shows the secret
only this once.  If you miss it, open the client, add a new secret,
and download the JSON again.  You can also remake the file from the
client id and secret; it has this form:

```json
{"installed": {
  "client_id": "NNNN-XXXX.apps.googleusercontent.com",
  "client_secret": "GOCSPX-XXXX",
  "auth_uri": "https://accounts.google.com/o/oauth2/auth",
  "token_uri": "https://oauth2.googleapis.com/token",
  "redirect_uris": ["http://localhost"]}}
```

You don't need to set anything under *Data Access* (scopes).  timeless
asks for calendar access when you sign in.

### 4. Put the file in place

```
mkdir -p ~/.config/timeless
mv ~/Downloads/client_secret_*.json ~/.config/timeless/google-client.json
```

Keep it out of git repositories and other shared places: it holds the
client secret.

A Personal client serves only the account that created it.  For
another Google account, such as a work account, repeat steps 1–3
signed in as that account, save its file under another name, and give
the path in that account's endpoints with `credentials` (below).

## Configure calendars

In `~/.config/timeless/config.toml`:

```toml
[endpoints.gcal]
type = "google"
calendar_id = "primary"
# account = "me"     # names the sign-in; endpoints may share one
# credentials = "~/.config/timeless/google-client.json"   # the default
# tags = ["google"]  # tags given to events pulled from here
# push = "gcal"      # tag rule: timeless events to send here
# redact = "private" # tag rule: events sent only as "Busy"
# color = "teal"     # instead of the calendar's color (see colors.md)
```

Sign in once per account.  This opens a browser:

```
timeless admin auth gcal
```

In the browser, pick the Google account that created the client.  On
the permissions page, **tick the box** for access to your Google
Calendar: if you leave it unticked, timeless can't read or write
anything.  When the browser says the flow is complete, close the tab.

The token is saved in `~/.local/share/timeless/google/ACCOUNT.json`.
If a sync ever reports that the sign-in expired or was revoked, run
`timeless admin auth` again.

To check that it works and list the calendars the account can see,
with their ids:

```
timeless admin remote gcal
```

Add an endpoint for each calendar you want, using these ids as
`calendar_id`.  Give calendars of the same Google account the same
`account`, and calendars of different accounts different ones.  Every
configured endpoint takes part in `timeless sync`.

For example, to also bring in a colleague's calendar and a holiday
calendar that `admin remote gcal` lists with the `reader` role:

```toml
[endpoints.gcal]
type = "google"
calendar_id = "primary"
account = "me"

[endpoints.alice]
type = "google"
calendar_id = "alice@example.org"
account = "me"          # same sign-in as gcal: no new "admin auth"
direction = "pull"      # read-only: never write back
tags = ["alice"]
attend = "no"           # her meetings are information only

[endpoints.holidays]
type = "google"
calendar_id = "en.usa#holiday@group.v.calendar.google.com"
account = "me"
direction = "pull"
tags = ["holiday"]
attend = "no"
```

Use `direction = "pull"` for any calendar you can only read (role
`reader` or `freeBusyReader`).  Otherwise a tag, attendance marker or
other change you make in timeless to one of its events would be
pushed back, and Google refuses that.  `attend` gives a marker to
events when they are first pulled; see [attendance](attendance.md).

## Sync

```
timeless sync gcal -n    # dry run: shows what would change
timeless sync            # all endpoints
```

The first pull reads the whole calendar.  Later pulls fetch only what
changed.  Events pulled from Google keep a record of the calendar
they came from (`from: gcal` in `show event`) and get the endpoint's
`tags`.

timeless remembers, per endpoint, where the last sync left off and
which Google events it has seen.  If you point an endpoint at a
different Google account or calendar, a sync then does nothing or the
wrong thing.  Reset the endpoint first:

```
timeless admin reset gcal -n   # shows what would be forgotten
timeless admin reset gcal
timeless sync gcal
```

The reset permanently deletes the events that came from that endpoint,
with any tags or changes you made to them in timeless, and forgets
the endpoint's sync state.  Nothing in Google is touched.  The next
sync then pulls everything from the new calendar.  Back up the
database file first if in doubt.

## Sending timeless events to Google

By default, nothing is pushed to a Google calendar except changes to
its own events.  To send other events there, give a `push` rule, for
example tag the events and push that tag:

```
timeless change "Dentist" -T gcal
```

```toml
[endpoints.gcal]
type = "google"
calendar_id = "primary"
push = "gcal"
```

Other rules: `"from:cli"` sends every event made with timeless,
`"true"` everything in the store, and `"work or meetings"` events with
either tag.  Add `redact = "personal"` to send matching events as busy
time only.  See [tags and routing](tags-and-routing.md).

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
- Your attendance goes both ways; see below.
- The calendar's color is the color of its events in timeless, and an
  event's own color goes both ways as its Google event color; see
  [colors](colors.md).
- When timeless changes an event, it changes only the fields it
  manages.  Guests, conference data, reminders and the like are kept.
- timeless keeps each event's id, tags and metadata in private event
  properties.  These let several timeless stores, for example on
  different accounts, recognize the same event.

## Attendance

On calendars that timeless pushes to, your attendance is kept in step
with Google (see [attendance](attendance.md)):

| Google                              | timeless             |
|-------------------------------------|----------------------|
| invitation declined                 | `no` (info only)     |
| invitation accepted                 | `yes`                |
| unanswered or "maybe"               | the default (`yes`)  |
| your own event shown as "Free"      | `no`                 |
| your own event shown as "Busy"      | the default (`yes`)  |

On push, timeless also uses importance to settle overlapping meetings
you attend over the next 60 days (`attend_days`):

- the less important meeting is declined (your own event is shown as
  Free)
- the more important one is accepted
- meetings of equal importance are all accepted, so the conflict shows
  in Google for you to settle
- meetings without a conflict keep the answer you gave, unless you set
  a status in timeless

A decline timeless makes for a conflict is undone once the conflict is
gone: the meeting gets back the answer it had before.  To attend the
less important meeting after all, raise its importance in timeless.
If you accept it in Google instead, the next push declines it again.

`timeless attend --on` changes just that occurrence in Google, and
declining one occurrence in Google sets just that occurrence in
timeless.  Neither splits the occurrence off its series.

Calendars with `direction = "pull"` ignore attendance, because a
colleague's calendar shows their answers, not yours.  Set `attendance
= true` or `false` on an endpoint to change that.

Google notifies no one about these changes.  Organizers see your
answer in the guest list as usual.
