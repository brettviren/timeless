# Google Calendar with a shared or verified client

The [Google Calendar](google-calendar-personal.md) how-to uses a
Personal OAuth app, which suits one person using their own Google
account.  This page covers the other routes:

- an **External** app in "Testing" mode, which several Google accounts
  can share, but whose sign-ins expire every 7 days;
- a **published and verified** External app, which the timeless
  maintainer could ship so that users need no Google Cloud setup at
  all.

Everything else (configuring calendars, signing in, syncing) is as in
the Personal how-to.

## An External app in Testing mode

1. Open <https://console.cloud.google.com/>, create a project, and
   enable the Google Calendar API
   (<https://console.cloud.google.com/apis/library/calendar-json.googleapis.com>).
2. Open Google Auth Platform
   (<https://console.cloud.google.com/auth/overview>) and click **Get
   started**.  Give an app name and support email, choose
   **External** as the audience, give your contact email, agree to the
   policy and click **Create**.
3. In **Audience**, leave *Publishing status* at "Testing".  Under
   *Test users*, click **Add users** and add every Google account
   that will sign in.
4. Create a **Desktop app** client and save its JSON as in the
   Personal how-to.

When signing in, Google warns "Google hasn't verified this app".  It
is your own app, so click **Advanced**, then **Go to timeless
(unsafe)**.

In "Testing" mode, Google ends every sign-in after **7 days**, unless
the app asks only for name, email and profile, which timeless can't.
When a sync reports that the sign-in expired, run `timeless admin
auth` again.  The **Publish app** button in *Audience* avoids this,
but a published app needs the branding below (home page, privacy
policy, terms of service, and an authorized domain you own).  Some
guides, such as gcalcli's, describe this Testing setup but don't
mention the 7-day limit, and use older screen names.

"Internal" exists only for Google Workspace organizations and allows
only accounts of that organization.  A work account's administrator
may block apps that Google hasn't verified; then an Internal app in a
project of the work organization may be the way.

## A verified client for all users

With the routes above, every user creates their own OAuth client,
which takes some effort even with a Personal app.  A single *verified*
client, shipped with timeless, would let any user just run `timeless
admin auth`, with no Cloud console, no weekly sign-in and no
"unverified app" warning.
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
