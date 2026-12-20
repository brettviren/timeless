---
title: timeless privacy policy
---

# Privacy policy

*Last updated: 2026-12-20*

timeless is a command line program that runs on your own computer.
This policy describes what it does with your data, including data it
receives from Google APIs.

## What timeless accesses

When you connect a Google account, timeless asks for access to Google
Calendar.  It uses that access to:

- list the calendars your account can see, so you can choose which to
  synchronize;
- read the events of the calendars you configure: titles, times, time
  zones, repetition, location, description, meeting links (Zoom,
  Google Meet, Indico) and status;
- create, change and delete events in those calendars, as directed by
  your own configuration and commands.

timeless also adds private properties to events it writes, holding its
own event id, tags and meeting details, so it can recognize the events
later.  Only applications using your account's access can see these
properties.

timeless does not access your contacts, email, files or any other
Google data.

## Where your data goes

- Calendar data is stored in a database file on your computer
  (by default `~/.local/share/timeless/timeless.db`).
- Your Google sign-in token is stored in a file on your computer
  (by default `~/.local/share/timeless/google/`), readable only by
  you.
- Data moves only between Google's servers and your computer, and
  from your database to the other calendars and services you configure
  (for example another Google calendar, an org file, or a when2meet
  poll you fill in).

timeless has no server.  The timeless authors receive no data from
you: no calendar data, no tokens, no usage statistics, and nothing is
sold, shared with or shown to anyone else.  timeless does not use your
data for advertising or to train any model.

## Limited Use

timeless's use and transfer of information received from Google APIs
adheres to the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy),
including the Limited Use requirements.

## Removing your data and access

- To stop timeless accessing your Google account, remove it at
  <https://myaccount.google.com/permissions>, and delete the token file
  named above.
- To delete the calendar data timeless holds, delete its database
  file.  Because it is on your computer, you control it completely.

## Changes

Changes to this policy are published on this page with a new date.

## Contact

<https://github.com/brettviren/timeless/issues>
