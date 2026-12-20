# Zoom and Indico links with templates

## Attach meeting information

```
timeless add "Group meeting" "tue 14:00" -r weekly \
    -z "https://example.zoom.us/j/1612345678?pwd=AbC123" -p 424242 \
    -i https://indico.example.org/event/30001/ --indico-password s3cret
```

- `-z/--zoom` takes a join URL or a bare meeting id.  From a URL it
  stores `zoom.url`, `zoom.domain`, `zoom.id` and `zoom.pwd`.
- `-p/--passcode` stores the passcode people type in (`zoom.passcode`).
- `-i/--indico` takes an Indico event URL.  It stores `indico.url`,
  `indico.server` and `indico.event`.  `--indico-password` stores the
  password that protects the event.
- `-u/--url` stores a generic `url`, for any other kind of agenda or
  meeting page.
- `-m KEY=VALUE` stores anything else.  Repeat it for more keys, as in
  `-m phone=+1-555-0100 -m room=B-510`.

To change or remove metadata:

```
timeless change "group meeting" -z 987654321 -p 111111
timeless change "group meeting" --unset indico      # removes indico.*
timeless show event "group meeting"
```

## Render templates

`render` applies a named template to meetings:

```
timeless render zoom-url                    # the next meeting's Zoom link
timeless render zoom-app "group meeting"    # zoommtg:// link that opens the app
timeless render join                        # best link: Zoom, else url, else Indico
timeless render indico-url today            # agenda pages of today's meetings
timeless render invite "group meeting"      # text to paste into an email
```

The targets are `next` (the default; with `-n N`, the next N meetings),
`today`, `tomorrow`, `week`, a date, or event names.  Meetings for
which a template produces nothing are skipped.  So `render zoom-url`
gives the link of the next meeting *that has* a Zoom link, even if a
meeting without one comes first.  To check which meeting a link belongs
to, use `timeless render brief` first.

Join your next meeting from the shell:

```
xdg-open "$(timeless render join)"
```

`show` takes the same templates, so you can change how a listing looks:

```
timeless show -t brief week
timeless show -t join week     # the join links of this week's meetings, by day
```

## Write your own templates

`timeless admin templates` lists the available templates.
`timeless admin templates invite` prints the source of one.  Templates
use [Jinja2](https://jinja.palletsprojects.com/).  The variables are:

| variable                   | meaning                                           |
|----------------------------|---------------------------------------------------|
| `title`, `location`, `description` | entry fields                              |
| `tags`, `origin`           | the entry's tags, and `cli` or the endpoint it came from |
| `start`, `end`             | datetimes in your time zone (use `.strftime`)     |
| `duration`, `minutes`      | length as a timedelta, and as minutes             |
| `all_day`, `recurring`, `repeats` | flags, and a description of the rule       |
| `uid`, `short`             | full and short ids                                |
| `meta`                     | nested metadata: `meta.zoom.id`                   |
| `m`                        | flat metadata: `m["zoom.id"]`                     |
| `now`                      | the current time                                  |

Missing metadata renders as empty, so `{% if meta.zoom.id %}` is safe.

To add a template, put `NAME.j2` in `~/.config/timeless/templates/`.  A
file there with the same name as a built-in template replaces it.  For
example, `~/.config/timeless/templates/slack.j2`:

```
*{{ title }}* starts at {{ start.strftime('%H:%M') }}: {% include 'join.j2' %}
```

```
timeless render slack
```

Short templates can live in the config file instead:

```toml
[templates]
phone = "{{ title }}: dial {{ m.phone }}"
```
