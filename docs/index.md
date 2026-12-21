---
title: timeless
---

# timeless

timeless is a command line calendar tool.  It keeps your meetings in a
database on your own computer and synchronizes them with Google
Calendar, Indico, Emacs org-agenda files and when2meet polls.

With timeless you can:

- add, change and cancel meetings, including repeating ones, from the
  command line;
- keep Zoom, Indico and other meeting details with each event and turn
  them into join links with templates;
- see your next meeting, today's meetings or the week's;
- tag events and route them between calendars with tag rules, for
  example copying personal events to a work calendar as "Busy" only.

timeless is free, open source software.  The source code is at
<https://github.com/brettviren/timeless>.

## Google Calendar

When you connect timeless to Google Calendar, it asks for access to
your calendars so that it can:

- read the events of the calendars you configure and store them in
  your local timeless database;
- create, update and delete events in those calendars, according to
  the routing rules you write;
- list your calendars so you can pick which ones to use.

timeless runs entirely on your computer.  Your calendar data goes only
between Google and your own computer, and is never sent to the
timeless authors or anyone else.  See the
[privacy policy](privacy.html) and [terms of service](terms.html).

## Documentation

- [Getting started](howtos/getting-started.html)
- [Repeating meetings, cancellations and moves](howtos/repeating-meetings.html)
- [Zoom and Indico links with templates](howtos/meeting-links.html)
- [Seeing meetings in org-agenda](howtos/org-agenda.html)
- [Tags and routing](howtos/tags-and-routing.html)
- [Google Calendar](howtos/google-calendar-personal.html)
- [Indico](howtos/indico.html)
- [when2meet polls](howtos/when2meet.html)

## Contact

Questions and problems: <https://github.com/brettviren/timeless/issues>
