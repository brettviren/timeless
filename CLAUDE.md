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
- `model.py` `Event` (naive wall-clock `start` + IANA `tz`, RRULE, exdates, flat dotted `meta`, `tags`, `origin`) and `Occurrence`; `Scheduling` (dates, zone, meeting length, slot, importance, bounds, "me"), `Subject` (a person's zone), `Entry` (constraints, source text, zone, written date, seq)
- `attend.py` attendance markers in meta (`attend`, per-occurrence `attend.YYYYMMDDTHHMM`): yes/no status, importance 0-9 (circled ①), toggle/adjust one occurrence, conflict skipping
- `color.py` event colors: per-source (config → source's own via endpoint state "color" → automatic palette), per-event meta "color"; contrast against the background, 256/16 color quantizing, Google colorIds
- `constraint.py` canonical constraint elements, one a line: `STATE DAYS [TIMES] [ZONE]` (free/busy/maybe; all, dates, ranges, weekdays; HH:MM-HH:MM wall clock), breadth, aware intervals
- `interpret.py` free-form text (pasted mail) → constraint elements per person: regex scanner of state words, not, days, times, zones, but/except/otherwise; sentence subjects ("Alice is", pronouns, mail "From:"/"wrote:" writers); quoted mail and signatures skipped; guesses noted
- `rules.py` tag hierarchy closure, pseudo tags (`from:`, `is:` incl. `is:info`), boolean tag rule parser/evaluator
- `recur.py` RRULE build/normalize/truncate/expand (dateutil; UNTIL always UTC)
- `meta.py` Zoom/Indico URL parsing and extraction from text, HTML to text, meta nesting
- `store.py` sqlite3 `Store` (schema 3, migrates 1): events, meta, exdates, tags, tag_parents, endpoint `links` (etag, content hash, mode e.g. "redacted"), endpoint_state; soft delete (tombstones); schedulings, sched_subjects, sched_entries
- `edit.py` create/apply `Changes`, cancel/end/detach occurrences, shift start/end (one occurrence of a series detached; all-day by whole days)
- `form.py` an event as text fields (values/blank, all-day blank) and saving an edited form: create, edit, edit one occurrence; Duration also takes an end
- `query.py` occurrence windows, next/day/week, day/week/month stepping and grids, rule filtering, target selection
- `schedule.py` finding a time to meet: read entries from text or elements, revise (zone, text, written date), bounds → slots, everyone's state per slot (entries in seq order, later wins; zone entry → subject → scheduling; "me" from the calendar each time: attended at ≥ the scheduling's importance busy, less maybe), overlay of your occurrences, attribution per slot and option (who is not free and why: entry `#seq` or your events with importance), standing (who misses out of given options), options/best/best_of_day, labels
- `meetform.py` a scheduling and an entry as form fields (values/blank/save, read text into constraints) for the TUI
- `timeline.py` lays a day's occurrences on text lines of 15 minutes, from the hour of the earliest shown event to midnight: blocks, lanes per overlap group, all-day kept apart
- `term.py` terminal display: color depth, background (config, OSC 11 query, COLORFGBG), escape sequences, kitty graphics swatches (virtual placements + Unicode placeholders)
- `textedit.py` Emacs word motion (M-f/M-b stop at word ends) for the TUI's form fields
- `render.py` Jinja2 named templates (config inline → user dirs → `templates/*.j2`); context has `weight`, and for all-day ("days") events `days`/`first_day`/`last_day`/`day_of` the shown day
- `http.py` stdlib HTTP, injected into endpoints so tests use `tests/fakehttp.py`
- `when2meet.py` poll page parsing, best times, availability from events, saving
- `endpoints/` `base.Endpoint` (routing: `push`/`redact` rules, `tags`, `adopt`, `outgoing`), registry with `timeless.endpoints` entry point group; `org.py`, `google.py` (thin `GoogleAPI` wrapper, faked by `tests/fakegoogle.py`; read-modify-write updates; attendance as responseStatus/transparency, conflict declines flagged `timeless_skip`, calendar color as source color and colorId as event color, per-signal echo state in endpoint_state), `indico.py`, `when2meet.py`
- `sync.py` runs configured endpoints (all pulls, then all pushes)
- `tui.py` Textual app (optional `tui` extra), presentation only: views drawn from `tui-day`/`tui-week`/`tui-month`/`detail` templates, edits via `form`, sync in a worker thread with its own `Store`; every binding has an id, rebindable under `[keys]` in config.toml (Textual keymap); form fields take Emacs keys; alt/shift+↑↓ reschedule; a toggles attendance, +/= - importance, N new all-day; timeline scrolls a whole day with day names/all-day row pinned above; header clock (the app's clock, to the minute), the present's time of day marked on the left and today shaded in week/month views, redrawn when the time moves to the next line; `M` schedulings: per-slot availability grids (day per person, week counts, month best), `o` calendar overlay, entry form with `ctrl+r` reading text, entries list, booking a slot; FormScreen takes any field spec; mouse: drawn text carries Rich style meta (day ordinal, minute, index into `hits`) read under the pointer for click-to-open and drag-to-move (text selection off; the dragged occurrence drawn where it would land, the timeline's first line frozen meanwhile); tested with Textual's pilot
- `completions.py` the `completions` command, kept identical to the copies in other packages (do not edit just this one)
- `completers.py` the `shell_complete` functions of CLI parameters, from the config and a read-only store: silent on any failure, no side effects
- `cli.py` Click commands only; top-level verbs `add change cancel remove attend show render tag import poll meet tui sync completions`, expert commands under `admin`

Routing policy: an event always goes back to its origin endpoint; edits/deletions are pulled from origin or full copies, ignored for redacted copies; pull runs before push so the remote wins conflicts.

Planned next: synchronizing stores across multiple user accounts.

<!-- BEGIN KATA (managed by `kata init --with-agents`) -->
Use kata for requested changes, not questions, explanations, or reviews that
change nothing.

Before a change, search for an issue:

    kata search "<one or two distinctive words>" --agent

Search matches every word. Reuse an open issue, or create one:

    kata create "<title>" --body "<what and why>" --idempotency-key <key> --agent

Labels p0 through p4 and labels starting with priority: are rejected; use --priority.

If create reports a look-alike, reuse it unless the work differs (--force-new).
Link related work with --related <ref>, or its parent with --parent <ref>.

Claim before you work:

    kata claim <ref> --if-unowned --ttl 2h --agent

Renew before expiry by claiming again with --ttl, without --if-unowned.
When asked only to record something, create the issue and stop.

Comment only with findings a later reader needs. Pass the text through a
quoted heredoc so the shell leaves backticks and $ alone; replies such as
--reply c:<id> take --body-stdin too:

    kata comment <ref> --body-stdin --agent <<-'EOF'
	<finding>
	EOF

Correct your own comment with kata comment edit <ref> <comment-uid>. Keep
live status in work.attention_msg and an open PR's URL in work.pr_url:

    kata meta set <ref> work.attention_msg "<what remains>"
    kata meta set <ref> work.pr_url <url>

A PR that is open and not merged is unfinished. If you stop before the work is
done, leave the issue open, update work.attention and work.attention_msg, and
run kata label add <ref> needs-review.

Close a done issue that has a PR with --pr <url>; otherwise --commit <sha> or
--test "<command>" is valid evidence.

Close verified work with a message of 40+ characters and evidence.
For work without a PR:

    kata close <ref> --done --message "<what changed and how you verified it>" --test "<command>" --agent

Never run kata delete or kata purge unless the user asks for that exact action.

For subagents, inboxes, attention signals, scheduling, and relationship rules,
run kata quickstart.
<!-- END KATA -->
