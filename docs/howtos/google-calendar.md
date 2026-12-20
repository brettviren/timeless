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
says it isn't configured yet, click **Get started**.

Then choose the *audience*, meaning who may sign in with this client.
You can only choose once: an app's audience can't be changed to or
from "Personal" later.  If you need a different audience, create a new
project.

**Personal (recommended).**  Only the Google account that created the
app can sign in.  In return there is no weekly sign-in, no "unverified
app" warning, and no branding or verification.  Its setup page is
<https://console.cloud.google.com/auth/overview/personal>.  Give an app
name, for example `timeless`, and your email, and finish.  For a
second Google account, such as a work account, sign in to the console
as that account and make a separate Personal project for it (see
step 6).

**External (fallback).**  Use this if Personal isn't offered, or to
let several accounts share one client.  In the *Get started* steps,
give an app name and your support email, choose **External** as the
audience, give your contact email, agree to the policy and click
**Create**.  Then go to step 4.

"Internal" exists only for Google Workspace organizations and allows
only accounts of that organization.

### 4. External only: add test users

Skip this for a Personal app.

In the left menu of Google Auth Platform, open **Audience**.  Leave
*Publishing status* at "Testing".  Under *Test users*, click **Add
users** and add every Google account you'll sign in with.

In "Testing" mode, Google ends every sign-in after 7 days.  When a
sync reports that the sign-in expired, run `timeless admin auth`
again; it takes one click in the browser.  The **Publish app** button
on this page would avoid that, but Google asks a published app for
branding (home page, privacy policy, terms of service and an
authorized domain you own); see the maintainer section at the end.

Some guides, such as gcalcli's, describe this External and Testing
setup, but they don't mention the 7-day limit and they use older
screen names.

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
endpoint's config.  An External client serves every Google account
added as a test user.  A Personal client serves only its own account,
so give each account's endpoints that account's client file:

```toml
[endpoints.gwork]
type = "google"
account = "work"
credentials = "~/.config/timeless/google-client-work.json"
```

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
- With an External client, Google warns "Google hasn't verified this
  app".  It is your own app, so click **Advanced**, then **Go to
  timeless (unsafe)**.  A Personal client shows no such warning.
- On the permissions page, **tick the box** for access to your Google
  Calendar.  If you leave it unticked, timeless can't read or write
  anything.
- When the browser says the flow is complete, close the tab.

The token is saved in `~/.local/share/timeless/google/ACCOUNT.json`.
When a sync reports that the sign-in expired or was revoked (weekly,
with an External client in "Testing" mode), run `timeless admin auth`
again.  A work account's administrator may block apps that Google
hasn't verified.  If so, use a Personal client created by that
account, or one in a project of the work organization with the
"Internal" audience.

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

## For the maintainer: a verified client for all users

Every user above creates their own OAuth client, which takes some
effort even with a Personal app.  A single *verified* client, shipped
with timeless, would let any user just run `timeless admin auth`, with
no Cloud console, no weekly sign-in and no "unverified app" warning.
Verification is free for the Calendar scope, which Google classes as
"sensitive" (the paid security assessment applies only to "restricted"
scopes such as Gmail and Drive).  Google's review takes from a few
days to a few weeks.

The client secret of a desktop app isn't treated as confidential by
Google, so the client JSON may be published in the repository.  Users
still keep their own tokens on their own computers, and all users
share the project's API quota.

### 1. Publish the web pages

Google needs a home page and a privacy policy on a domain you own.
`docs/index.md`, `docs/privacy.md` and `docs/terms.md` are written for
this.  In the GitHub repository, under *Settings → Pages*, set the
source to *Deploy from a branch*, branch `master` (or `main`), folder
`/docs`.  The pages appear at:

- <https://brettviren.github.io/timeless/> (home page)
- <https://brettviren.github.io/timeless/privacy.html>
- <https://brettviren.github.io/timeless/terms.html>

They must be reachable without signing in, name the app as on the
consent screen ("timeless"), and the home page must link to the
privacy policy.  Update them if timeless starts using Google data
differently.

### 2. Prove you own the domain

Open [Google Search Console](https://search.google.com/search-console)
with the Google account that owns the Cloud project, add a *URL
prefix* property `https://brettviren.github.io/`, and choose the *HTML
file* method.

The file must be served from the root of the domain, not from
`/timeless/`.  The root is the user site, from the repository
`brettviren/brettviren.github.io`.  Create that repository if you don't
have it, commit Google's `googleXXXX.html` file to it, wait for Pages
to publish it, then click *Verify*.  Leave the file there; Google
checks it again from time to time.

`github.io` is on the public suffix list, so `brettviren.github.io`
counts as a domain of its own.  If Google refuses it anyway, a custom
domain (about $10–15 a year) pointed at GitHub Pages works too.

### 3. Fill in the branding

In Google Auth Platform → **Branding**:

- *App name*: `timeless`; *User support email*: yours
- *App home page*: `https://brettviren.github.io/timeless/`
- *Privacy policy*: `https://brettviren.github.io/timeless/privacy.html`
- *Terms of service*: `https://brettviren.github.io/timeless/terms.html`
- *Authorized domains*: `brettviren.github.io`
- *Developer contact*: your email
- *App logo*: optional.  Leave it out unless you want to go through
  the logo review too.

### 4. Declare the scope

In **Data Access**, click *Add or remove scopes* and add
`https://www.googleapis.com/auth/calendar` (timeless's only scope).
In the justification, explain that timeless is a local calendar tool
that reads the user's chosen calendars into a local database and
writes events back to them according to the user's own rules, that it
also lists calendars so the user can choose them, and that no data
goes to any server of the developer.  If Google asks for a narrower
scope, report it as an issue: timeless could use
`calendar.events` plus read-only access to the calendar list instead.

### 5. Record a demo video

Record a short video and upload it to YouTube (unlisted is fine).
Show:

1. the consent screen during `timeless admin auth`, with the app name
   and, in the browser's address bar, the client id;
2. `timeless admin remote` listing calendars;
3. `timeless sync`, with an event appearing in timeless (`timeless show
   week`) and an event pushed from timeless appearing in Google
   Calendar.

Narration or captions saying what each step uses the access for
help.

### 6. Publish and submit

In **Audience**, click **Publish app**.  Then in **Verification
Center**, submit for verification with the video link and the
justification.  Watch the project owner's email: Google often asks
questions, and replies within a few days keep the review going.  Until
it is verified, the app works for up to 100 users, who see the
"unverified app" warning, but their sign-ins no longer expire weekly.

### 7. Ship the client

Once verified, the client JSON (from *Clients*, or remade from the id
and secret) can be added to the timeless package as the default for
users without their own `credentials` file.  timeless doesn't do this
yet.
