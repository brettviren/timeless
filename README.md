# timeless

`timeless` is the kernel of a calendar management system: a Python
module and command line tool that keep calendar entries in a central
sqlite3 store and synchronize them with other forms of calendar
information.

- Add, change and remove entries, including repeating ones, and cancel or
  move single occurrences of a repeating meeting.
- Attach metadata: Zoom meeting id, passcode and join URL, Indico event
  URL and password, or any `key=value` you like.
- Show the next meeting, today's meetings or the week's.
- Find a time to meet: paste what people write ("Bob is busy Friday 3pm
  but otherwise available") and see the times that suit most, with your
  own calendar taken into account.
- Apply named templates to entries to produce, for example, Zoom join
  links or meeting invitations.
- Tag events, nest tags in a hierarchy, and write boolean tag rules
  that decide which events go to which calendar, and which are shown
  there only as "Busy".
- Synchronize with endpoints: Google Calendar (read and write), Indico
  (read), org-agenda files (read and write) and when2meet polls (read,
  and fill in your availability).  Other packages can add new endpoint
  types as plugins.

## Install

`timeless` needs Python 3.12 or newer.  Install it with
[uv](https://docs.astral.sh/uv/):

```
uv tool install 'timeless[google] @ git+https://github.com/brettviren/timeless'
timeless --help
```

Leave out `[google]` if you don't need Google Calendar.  Add `tui`, as
in `timeless[google,tui]`, for the interactive `timeless tui`.

To upgrade later, run `uv tool upgrade timeless`.

To develop it:

```
git clone https://github.com/brettviren/timeless
cd timeless
uv sync --all-extras
uv run pytest
uv run timeless --help
```

## Quick look

```
$ timeless add "Group meeting" "tue 14:00" -r weekly -z "https://zoom.us/j/123456789?pwd=AbC"
$ timeless add "Dentist" "wed 10:00" -d 45m -l "Main St"
$ timeless show week
Tue 2026-12-22
  14:00-15:00  Group meeting [zoom]  (afffcd01)
Wed 2026-12-23
  10:00-10:45  Dentist @ Main St  (b4213740)
$ timeless render zoom-url
https://zoom.us/j/123456789?pwd=AbC
```

## Commands

| command    | purpose                                                  |
|------------|----------------------------------------------------------|
| `add`      | add an entry, optionally repeating                       |
| `change`   | change an entry, or one occurrence of it with `--on`     |
| `cancel`   | cancel single occurrences, or end a series with `--from` |
| `remove`   | remove an entry entirely                                 |
| `show`     | `next`, `day` (or `today`), `week`, `event`, `list`      |
| `render`   | apply a named template to meetings                       |
| `attend`   | mark events as attended or info only, and how important  |
| `tag`      | `add`, `remove`, `nest`, `unnest`, `list`, `check` tags   |
| `import`   | import an Indico event by URL                            |
| `poll`     | `show` a when2meet poll, `fill` in your availability     |
| `meet`     | find a time to meet from what people write (pasted mail) |
| `tui`      | browse day/week/month views, edit and sync interactively |
| `sync`     | synchronize with configured endpoints                    |
| `completions` | generate or install shell completion code             |
| `admin`    | rarely used commands: `info`, `templates`, `colors`, `endpoints`, `auth`, `remote`, `reset`, `restore`, `purge`, `dump` |

Every command has `-h`.  Name an event by the id prefix shown in
listings or by any unique part of its title.

### Shell completion

```
timeless completions             # print code for the current shell
timeless completions -s fish     # or for bash, zsh, fish, powershell
timeless completions -i          # install it where bash or fish finds it
timeless completions -s zsh -o ~/.zfunc/_timeless
```

For zsh, put `fpath+=~/.zfunc` before `compinit` in `~/.zshrc`.  An
existing file is only overwritten with `-f/--force`.

Besides commands and options, this completes events (by id, or a title of
one word), dates of a repeating event's occurrences, tags and the terms
of tag rules, metadata keys, templates, endpoints, schedulings with their
people and entries, time zones and colors.  They are looked up in the
config file and database at each TAB, without changing either.

## Configuration

`timeless` reads `~/.config/timeless/config.toml` if it exists.  You can
name another file with `-c` or `TIMELESS_CONFIG`.  The database defaults
to `~/.local/share/timeless/timeless.db`.  You can change it with `--db`,
`TIMELESS_DB` or `database = "..."` in the config file.

```toml
timezone = "America/New_York"
week_start = "monday"
color = "teal"                  # of events made with timeless; see Colors

[templates]
standup = "{{ start.strftime('%H:%M') }} {{ title }} {{ m.url }}"

[endpoints.agenda]
type = "org"
path = "~/org/timeless.org"
direction = "push"

[endpoints.gwork]
type = "google"
calendar_id = "primary"
color = "#3f51b5"               # instead of the calendar's own
tags = ["work"]
push = "work or personal"
redact = "personal"
```

## How-tos

- [Getting started](docs/howtos/getting-started.md)
- [Repeating meetings, cancellations and moves](docs/howtos/repeating-meetings.md)
- [Zoom and Indico links with templates](docs/howtos/meeting-links.md)
- [Seeing meetings in org-agenda](docs/howtos/org-agenda.md)
- [Tags and routing](docs/howtos/tags-and-routing.md)
- [Attendance and importance](docs/howtos/attendance.md)
- [Colors](docs/howtos/colors.md)
- [Google Calendar](docs/howtos/google-calendar-personal.md)
- [Google Calendar with a shared or verified client](docs/howtos/google-calendar-verified.md)
- [Indico](docs/howtos/indico.md)
- [when2meet polls](docs/howtos/when2meet.md)
- [Finding a time to meet from what people write](docs/howtos/meet.md)
- [The interactive calendar](docs/howtos/tui.md)
