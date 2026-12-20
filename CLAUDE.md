# timeless

sqlite3-backed calendar management kernel with sync to Google Calendar, Indico, org-agenda and when2meet


timeless uses `uv` for development.

```
uv sync              # update development area after changes to pyproject.toml
uv run pytest        # run unit tests
uv run timeless  # run CLI
```


The main entry is a command line program based on Click:

```
timeless [general-options] <command> [command-options-and-arguments]
```

CLI commands do something and then exit. With some exceptions, every command emits a help message if given neither options nor arguments. An explicit `-h/--help` is accepted by every command and exits ignoring other arguments.


The implementation is well factored and layered. CLI and UI modules contain no data processing logic; that logic lives in separate Python modules. As new functionality is added or reused across commands, it is factored out — follow DRY, not copy-paste.


Tests live in `tests/` and run with `uv run pytest`. Write tests for new functionality. Keep tests focused and independent; avoid mocking internals.


timeless follows freedesktop's XDG convention to locate configuration files, hold state, and use file cache. It accepts a `config.toml` on the command line or looks for one at `~/.config/timeless/config.toml`. Configuration is layered in last-one-wins order: environment variables → config file → command line options.


Use `git` freely to commit work locally as logical units are completed. Never push to a remote without an explicit user request.


## Architecture

Modules under `src/timeless/`, lowest layer first:

- `timeparse.py` human date/time/duration parsing (always relative to a passed-in `now`)
- `model.py` `Event` (naive wall-clock `start` + IANA `tz`, RRULE, exdates, flat dotted `meta`) and `Occurrence`
- `recur.py` RRULE build/normalize/truncate/expand (dateutil; UNTIL always UTC)
- `meta.py` Zoom/Indico URL parsing, meta nesting for templates
- `store.py` sqlite3 `Store`: events, meta, exdates, endpoint `links`; soft delete (tombstones), uuid ids and timestamps to prepare for multi-account sync
- `edit.py` create/apply `Changes`, cancel/end/detach occurrences
- `query.py` occurrence windows, next/day/week, target selection
- `render.py` Jinja2 named templates (config inline → user dirs → `templates/*.j2`)
- `endpoints/` extensible sync endpoints: `base.Endpoint`, registry with `timeless.endpoints` entry point group, `org.py` (implemented), `stubs.py` (google, indico, when2meet planned)
- `sync.py` runs configured endpoints (all pulls, then all pushes)
- `cli.py` Click commands only; top-level verbs `add change cancel remove show render sync`, expert commands under `admin`

Planned next: synchronizing stores across multiple user accounts; real Google, Indico and when2meet endpoints.
