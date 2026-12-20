# Indico

timeless reads events from Indico servers.

## Import one event

```
timeless import https://indico.cern.ch/event/1234567/ -T dune
```

This brings in the title, time, room and description, plus `indico.*`
metadata and any Zoom link found in the description.  Run it again to
update the event.

## Follow categories

```toml
[endpoints.dune-indico]
type = "indico"
server = "https://indico.fnal.gov"
categories = [123, 456]     # events in these categories...
past = 7                    # ...from a week ago
horizon = 90                # ...to 90 days ahead
events = [78901]            # plus these events, whatever their date
tags = ["dune"]
api_token_file = "~/.config/timeless/indico-fnal.token"
```

```
timeless sync dune-indico
timeless admin remote dune-indico    # what the categories hold this month
```

If an event disappears from a category within the window, timeless
removes it.  Indico is read only: changes you make in timeless are
not sent back.  An Indico event can still be pushed to other endpoints,
for example a Google calendar with `push = "dune"`.

## Protected events

To read protected events, create a personal API token in Indico (*My
profile → API tokens*, with the "Classic API (read only)" scope).  Give
it with `api_token` or `api_token_file`.  `timeless import` uses the
token of the configured indico endpoint for the same server.

The Indico API can't use event access passwords.  Keep one with the
event for reference:

```
timeless change "collab meeting" --indico-password s3cret
```
