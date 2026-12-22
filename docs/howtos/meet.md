# Finding a time to meet from what people write

`timeless meet` is a when2meet of your own: instead of a poll that
everyone fills in, you paste what people write ("Alice is free 2-4pm on
Friday", "busy Friday 3pm but otherwise available") and timeless works
out the times that suit most.  You take part from your own calendar.

## Start a scheduling

A scheduling looks for a meeting of some length between two days,
within bounds:

```
timeless meet new "Kickoff" 2027-01-04 2027-01-08 -l 1h -b "weekdays 9am-5pm"
```

| option         | what                                                        | default |
|----------------|-------------------------------------------------------------|---------|
| `-l/--length`  | how long the meeting lasts                                  | 1h |
| `--slot`       | the steps it may start at                                   | 30m |
| `-b/--bounds`  | when it may be at all, repeatable, as text or constraints   | weekdays 09:00-17:00 |
| `--tz`         | the zone of the bounds and of what is shown                 | yours |
| `-i/--importance` | your events this important or more make you busy        | 5 |
| `--me`         | your name among the people; `""` to leave yourself out      | me |

Bounds apply in order, so `-b "weekdays 9am-5pm" -b "busy fri"` leaves
Friday out.  `timeless meet change` changes any of these later.

## Add what people write

Give the text as arguments, or pipe it in (for example from the
clipboard):

```
$ timeless meet add kickoff "Alice is free from 2-4pm on Friday. Bob is busy Friday, 3pm but otherwise available"
#1 5b2b19bc Alice written 2027-01-04
    free 2027-01-08 14:00-16:00
#2 97b40722 Bob written 2027-01-04
    free all
    busy 2027-01-08 15:00-16:00
$ xclip -o | timeless meet add kickoff -w Carol
#3 9cb23dd5 Carol Europe/Berlin written 2027-01-04
    free 2027-01-08 09:00-17:00
  note: Carol: 9-5 read as 09:00-17:00
```

What comes back is how timeless read the text: check it.  Each entry is
about one person: whoever a sentence names ("Alice is", "Bob:"), else
the writer, given with `-w` or found in a pasted mail's `From:` or
"On ... Eve Smith wrote:" line.  Quoted lines (`>`), signatures and mail
headers are skipped.  `-n` shows the reading without saving it.

The reader is a set of rules, not a language model.  It knows:

- free, busy and maybe words: free, available, works, can make; busy,
  can't, out, traveling, doesn't work; maybe, if need be, rather not.
  "not" turns them around.
- days: "Friday" (the first Friday in the scheduling from when the text
  was written), "Fridays" or "every Friday" (each one), "Jan 8", "8th",
  "1/8" (month/day), "Jan 6-8", today, tomorrow, this or next week,
  "the week of Jan 11", weekdays, weekends.
- times: "2-4pm", "from 10 to 11:30", "between 1 and 3", "after 3pm",
  "before noon", "at 2" (a time alone lasts as long as the meeting),
  mornings (9-12), afternoons (12-5), evenings (5-9), lunch.  A bare
  hour is taken as working hours have it: 8 to 11 morning, 1 to 7
  afternoon.
- time zones: EST, CET, PT, Pacific, "Chicago time", Europe/Paris,
  UTC+2, "your time" (yours).
- "but" and "except" part statements: "free all week except Tuesday
  morning" is busy Tuesday morning.  "otherwise", "any other time" and
  "the rest of the week" mean all the scheduling's days.

Within a sentence the broad statements apply first so that the narrow
ones win; later sentences, and later entries, apply over earlier ones.
Whatever was guessed is noted: an hour without am or pm, a weekday that
is more than one date, month/day order, an ambiguous zone.

Instead of text, give constraints directly, one per `-e`:

```
timeless meet add kickoff -w Dan -e "free weekdays 14:00-16:00" -e "busy thu" --tz Europe/Paris
```

A constraint is `STATE DAYS [TIMES] [ZONE]`: `free`, `busy` or `maybe`;
`all`, a date, `2027-01-11..2027-01-13`, weekday names (`mon,wed`),
`weekdays`, `weekends`; times like `09:00-12:00,14:00-15:00` (none for
the whole day); a zone for these times only.

## Put it right afterwards

Everything said stays editable.  List it, then change an entry by its
number:

```
timeless meet entries kickoff
timeless meet edit kickoff 3 --tz America/Chicago        # Carol meant Chicago
timeless meet edit kickoff 1 --text "Alice is free Thursday morning"
timeless meet edit kickoff 1 --written 2026-12-28 --reread   # "Thursday" from then
timeless meet edit kickoff 2 -e "free all" -e "busy fri"
timeless meet drop kickoff 4
```

Changing a zone keeps the wall-clock times and changes what they mean,
so a message read as Eastern that was meant as Central is one command
away.  A person's zone applies to all their entries without their own:

```
timeless meet who kickoff Alice --tz Europe/London
timeless meet who kickoff Bob --rename Robert
```

A follow-up message ("actually Friday is out") is just another entry:
it applies over the earlier ones.

## You, from your calendar

You take part as `me` (or the `--me` name): free, except while an event
you attend is on.  An event at least as important as the scheduling
(`-i`) makes you busy; a less important one makes you "maybe": you would
skip it.  Events marked information only don't count.  See
[attendance](attendance.md).  This is read from your calendar each time,
so moving or adding events changes the scheduling at once.  Your own
entries (`-w me`) apply over it, say for "I'd rather not on Friday".

## See the result

```
$ timeless meet show kickoff
...
best times:
  Fri 2027-01-08 14:00-15:00  free: me, Alice, Bob, Carol, Dan
  Fri 2027-01-08 09:00-11:00  free: me, Bob, Carol, Dan  unknown: Alice
```

A time is a span the meeting fits in, with the same people free
throughout.  Times rank by fewest busy, then most free, then fewest
maybe.

Everyone not free is named with why: the entry that said so (`#2`), or
for you the events that make you busy or maybe, with their importance:

```
  Fri 2027-01-08 14:00-15:00  free: Alice, Carol  maybe: me (standup ③)  busy: Bob (#2)
```

When no time suits everyone, `show` adds who misses out on the best
times, to judge who wins and who loses:

```
no time suits everyone; of these 5, who misses out:
  me: maybe in 1
  Alice: unknown in 4
  Bob: busy in 2
```

`timeless meet view` shows calendars narrowed to the bounds:

```
$ timeless meet view kickoff -o            # a week; -o your events too
       Mon 04            Tue 05   ...      Fri 08
09:00  3/5               3/5               4/5
14:00  3/5               3/5               3/5 standup
$ timeless meet view kickoff fri -v day    # each person
       me     Alice  Bob    Carol  Dan
15:00  ✓      ✓      ✗      ?      ✓
$ timeless meet view kickoff -v month      # each day's best
```

"3+1/5 ✗Bob ?Alice" is three free and one maybe, of five, Bob busy and
Alice unknown (with `-o`, your events follow a `|`).  In the day view, ✓ is
free, ~ maybe, ✗ busy and ? unknown.

## In the interactive calendar

`M` in `timeless tui` lists the schedulings: `enter` opens one, `n`
starts one, `e` edits and `x` removes it.  A scheduling opens in its
week: each slot shows how many can make it and who can't (`✗` busy, `~`
maybe, `?` unknown), green when everyone can, yellow when nobody is
busy.  The line below names everyone at the selected slot with why:
`busy: Bob (#2)`, `maybe: me (standup ③)`.  `d` `w` `m` change the view, the arrows (or
`h` `j` `k` `l`) move, and the line below says who can make the
selected slot.

| keys  | what                                                         |
|-------|--------------------------------------------------------------|
| `o`   | your events in the slots, or not                             |
| `n`   | add what someone wrote: paste the text, `ctrl+r` reads it into constraints to check (or write constraints yourself), `ctrl+s` saves |
| `L`   | list what people said: `e` edits (zone, text, constraints, who), `x` drops |
| `b`   | change the scheduling: dates, bounds, length, importance     |
| `enter` | make an event at the selected slot; you become busy there |
