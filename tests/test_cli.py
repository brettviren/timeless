from click.testing import CliRunner

from timeless.cli import cli


def run(tmp_path, *args):
    db = str(tmp_path / "cli.db")
    result = CliRunner().invoke(cli, ["--db", db, "--now", "2026-12-21 09:00", *args])
    assert result.exit_code == 0, result.output
    return result.output


def test_workflow(tmp_path):
    run(tmp_path, "add", "Group meeting", "tue 14:00", "-r", "weekly",
        "-z", "https://zoom.us/j/123?pwd=abc", "-i", "https://indico.example.org/event/7/")
    run(tmp_path, "add", "Dentist", "wed 10:00", "-d", "45m")
    out = run(tmp_path, "show", "next", "-n", "2")
    assert "Group meeting" in out and "Dentist" in out
    assert run(tmp_path, "render", "zoom-url").strip() == "https://zoom.us/j/123?pwd=abc"
    assert "indico.example.org" in run(tmp_path, "render", "indico-url", "group")

    run(tmp_path, "cancel", "group", "2026-12-22")
    out = run(tmp_path, "show", "today", "tue")
    assert "Group meeting" not in out
    run(tmp_path, "change", "group", "--on", "2026-12-29", "-s", "2026-12-30 16:00")
    out = run(tmp_path, "show", "week", "2026-12-28")
    assert "Wed 2026-12-30" in out and "16:00-17:00  Group meeting" in out

    run(tmp_path, "remove", "dentist")
    assert "Dentist" not in run(tmp_path, "show", "list")
    run(tmp_path, "admin", "restore", "dentist")
    assert "Dentist" in run(tmp_path, "show", "list")


def test_help_without_args(tmp_path):
    for cmd in (["add"], ["change"], ["show"], ["render"], ["admin"]):
        out = CliRunner().invoke(cli, ["--db", str(tmp_path / "x.db"), *cmd]).output
        assert "Usage:" in out


def test_errors_are_tidy(tmp_path):
    result = CliRunner().invoke(cli, ["--db", str(tmp_path / "x.db"), "remove", "nothing"])
    assert result.exit_code == 1
    assert "no event matches" in result.output


def test_render_next_skips_meetings_without_output(tmp_path):
    run(tmp_path, "add", "Standup", "mon 9:30", "-d", "15m")
    run(tmp_path, "add", "Zoom call", "mon 11:00", "-z", "555")
    assert run(tmp_path, "render", "zoom-url").strip() == "https://zoom.us/j/555"
    assert run(tmp_path, "render", "zoom-url", "standup").strip() == ""


def test_tags(tmp_path):
    run(tmp_path, "add", "DUNE call", "tue 9:00", "-T", "dune")
    run(tmp_path, "add", "Doctor", "tue 11:00", "-T", "personal", "-T", "private")
    run(tmp_path, "tag", "nest", "dune", "work")
    assert "DUNE call" in run(tmp_path, "show", "-w", "work", "week")
    assert "Doctor" not in run(tmp_path, "show", "-w", "work", "week")
    out = run(tmp_path, "tag", "check", "not work")
    assert "Doctor" in out and "DUNE" not in out
    run(tmp_path, "tag", "remove", "doctor", "private")
    run(tmp_path, "change", "doctor", "--untag", "personal", "-T", "health")
    assert "tags:      health" in run(tmp_path, "show", "event", "doctor")
    assert run(tmp_path, "tag", "list").splitlines() == [
        "health (1)", "work (0)", "  dune (1)"]


def test_reset(tmp_path):
    run(tmp_path, "add", "Dentist", "wed 10:00")
    db = str(tmp_path / "cli.db")
    from timeless.store import Store
    with Store(db) as store:
        store.set_link("gcal", store.resolve("dentist").uid, "r1")
    assert "would forget gcal: 0 events from it, 1 links" in run(
        tmp_path, "admin", "reset", "gcal", "-n")
    result = CliRunner().invoke(cli, ["--db", db, "admin", "reset", "gcal"], input="n\n")
    assert result.exit_code == 1 and "Aborted" in result.output
    assert "forgot gcal" in run(tmp_path, "admin", "reset", "gcal", "-y")
    assert "Dentist" in run(tmp_path, "show", "list")
    result = CliRunner().invoke(cli, ["--db", db, "admin", "reset", "gcal", "-y"])
    assert result.exit_code == 1 and "holds nothing" in result.output


def test_attend(tmp_path):
    run(tmp_path, "add", "Group meeting", "tue 14:00", "-r", "weekly")
    run(tmp_path, "add", "Review", "tue 14:30")
    run(tmp_path, "add", "Seminar", "tue 16:00")
    run(tmp_path, "attend", "seminar", "no")
    run(tmp_path, "attend", "review", "-i", "8")
    out = run(tmp_path, "show", "today", "tue")
    assert "Group meeting [skip for Review]" in out and "Seminar [info]" in out
    out = run(tmp_path, "attend", "group", "--on", "2026-12-22", "-i", "9")
    assert "yes 5" in out and "20261222T1400: 9" in out
    out = run(tmp_path, "show", "today", "tue")
    assert "Review [skip for Group meeting]" in out
    out = run(tmp_path, "attend", "group", "--clear")
    assert "20261222" not in out


def test_colors(tmp_path):
    run(tmp_path, "add", "Review", "tue 10:00", "--color", "tomato")
    run(tmp_path, "add", "Plain", "tue 11:00")
    assert "color:     #d50000" in run(tmp_path, "show", "event", "review")
    assert "color:" not in run(tmp_path, "show", "event", "plain")
    assert "\x1b[" not in run(tmp_path, "show", "day", "tue")   # not a terminal
    out = run(tmp_path, "--color", "always", "show", "day", "tue")
    assert "\x1b[38;" in out and "Review" in out
    assert "\x1b[" not in run(tmp_path, "--color", "always", "render", "oneline", "tue")
    out = run(tmp_path, "admin", "colors")
    assert out.split()[:3] == ["cli", "#4e79a7", "auto"]
    run(tmp_path, "change", "review", "--color", "")
    assert "color:" not in run(tmp_path, "show", "event", "review")


def test_past_cancellations_summarized(tmp_path):
    run(tmp_path, "add", "Group", "2026-11-03 14:00", "-r", "weekly")
    run(tmp_path, "cancel", "group", "2026-11-10", "2026-11-24", "2026-12-15",
        "2026-12-29", "2027-01-05")
    out = run(tmp_path, "show", "event", "group")
    assert "cancelled: Tue 2026-12-15 14:00 (2 prior cancelled)" in out
    assert "cancelled: Tue 2026-12-29 14:00" in out and "2027-01-05" in out
    assert "2026-11-10" not in out and "2026-11-24" not in out
    run(tmp_path, "cancel", "--undo", "group", "2026-11-10", "2026-11-24")
    out = run(tmp_path, "show", "event", "group")
    assert "cancelled: Tue 2026-12-15 14:00\n" in out


def test_meet(tmp_path):
    def meet(*args, input=None):
        db = str(tmp_path / "cli.db")
        result = CliRunner().invoke(cli, ["--db", db, "--tz", "America/New_York", "--now",
                                          "2027-01-04 09:00", "--color", "never", "meet", *args],
                                    input=input)
        assert result.exit_code == 0, result.output
        return result.output

    assert "Kickoff" in meet("new", "Kickoff", "mon", "fri", "-b", "weekdays 9am-5pm")
    out = meet("add", "kick", "Alice is free from 2-4pm on Friday. "
                              "Bob is busy Friday, 3pm but otherwise available")
    assert "Alice" in out and "free 2027-01-08 14:00-16:00" in out
    assert "busy 2027-01-08 15:00-16:00" in out
    out = meet("add", "kick", "-w", "Carol", input="I'm free Friday 9-5 CET\n")
    assert "Carol Europe/Berlin" in out and "read as 09:00-17:00" in out
    meet("add", "kick", "-w", "Dan", "-e", "free all", "-e", "busy thu")
    out = meet("add", "kick", "-n", "-w", "Eve", "Tuesday is bad")
    assert "busy 2027-01-05" in out and "dry run" in out
    out = meet("show", "kick")
    assert "Fri 2027-01-08 09:00-11:00  free: me, Bob, Carol, Dan  unknown: Alice" in out
    # who misses out on the best times, and why
    assert "no time suits everyone; of these 5, who misses out:" in out
    assert "  Alice: unknown in 4" in out and "  me: free in all" in out
    assert "busy: Bob (#2)" in meet("show", "kick", "-n", "20")
    assert "Eve" not in out   # a dry run saves nothing

    # Carol meant Chicago time, not CET: same wall clock, other meaning
    out = meet("edit", "kick", "3", "--tz", "America/Chicago")
    assert "Carol America/Chicago" in out
    assert "Fri 2027-01-08 14:00-15:00  free: me, Alice, Bob, Carol, Dan" \
        in meet("show", "kick", "-n", "1")
    meet("who", "kick", "Alice", "--tz", "Europe/London")
    meet("edit", "kick", "1", "--text", "Alice is free Thursday morning")
    assert "free 2027-01-07 09:00-12:00" in meet("entries", "kick", "-w", "alice")
    meet("drop", "kick", "#4")
    assert "Dan" not in meet("entries", "kick")

    out = meet("view", "kick", "fri", "-v", "day")
    assert "me     Alice  Bob    Carol" in out
    assert "15:00  ✓      ?      ✗      ✓" in out
    out = meet("view", "kick")
    assert "Mon 04" in out and "Sat" not in out and "3/4" in out
    assert "08 3/4 10:00" in meet("view", "kick", "-v", "month")
    meet("remove", "kick")
    assert "Kickoff" not in meet("list")


def test_completions_command(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "conf"))
    # A broken config must not stop completions from being generated.
    bad = tmp_path / "bad.toml"
    bad.write_text("not [valid toml")
    run = CliRunner().invoke

    res = run(cli, ["-c", str(bad), "completions", "-s", "bash"])
    assert res.exit_code == 0, res.output
    assert "_TIMELESS_COMPLETE=bash_complete" in res.output

    out = tmp_path / "x" / "_timeless"
    assert run(cli, ["completions", "-s", "zsh", "-o", str(out)]).exit_code == 0
    assert out.read_text().startswith("#compdef timeless")
    res = run(cli, ["completions", "-s", "zsh", "-o", str(out)])
    assert res.exit_code != 0 and "--force" in res.output
    assert run(cli, ["completions", "-s", "zsh", "-o", str(out), "-f"]).exit_code == 0

    res = run(cli, ["completions", "-s", "fish", "-i"])
    path = tmp_path / "conf" / "fish" / "completions" / "timeless.fish"
    assert res.exit_code == 0 and res.output.strip() == str(path)
    assert "fish_complete" in path.read_text()
    assert run(cli, ["completions", "-s", "fish", "-i"]).exit_code != 0

    res = run(cli, ["completions", "-s", "bash", "-i"])
    assert res.output.strip() == str(tmp_path / "data" / "bash-completion" / "completions" / "timeless")
    assert run(cli, ["completions", "-s", "zsh", "-i"]).exit_code != 0
    assert run(cli, ["completions", "-s", "bash", "-i", "-o", str(out)]).exit_code != 0
    assert not (tmp_path / "data" / "timeless").exists()  # no database made


def test_completion_lists_completions():
    env = {"_TIMELESS_COMPLETE": "bash_complete", "COMP_WORDS": "timeless comp", "COMP_CWORD": "1"}
    res = CliRunner().invoke(cli, [], prog_name="timeless", env=env)
    assert "plain,completions" in res.output
