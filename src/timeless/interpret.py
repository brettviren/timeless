"""Read availability from free-form text, such as pasted email.

This is no language understanding: a scanner picks out the words that
matter and a few rules combine them into constraint elements (see
timeless.constraint), to be shown back for checking.  The words are:

- free, busy or maybe words ("available", "can't make", "if need be"),
  and "not" turning one around;
- days: weekday names ("Friday" is a date within the scheduling,
  "Fridays" or "every Friday" each one), dates ("Jan 8", "8th", "1/8",
  "2027-01-08", ranges of them), today, tomorrow, this or next week,
  weekdays, weekends;
- times: "2-4pm", "from 10 to 11:30", "after 3pm", "before noon", "at 2"
  (a time alone lasts as long as the meeting), mornings, afternoons;
- time zones: EST, CET, Pacific, "Chicago time", Europe/Paris, UTC+2;
- "but", "except", "otherwise" (or "any other time").

Text is read in sentences.  A sentence starting with a name ("Alice is",
"Bob:") is about that person, and following sentences too, until another
name or "I" (the writer).  Within a sentence, "but" and "except" part
statements: a statement without a free or busy word keeps the one before
it ("except" turns it around), and one without days keeps the days
before it.  Times without days go for every day.  A sentence's broad
statements ("otherwise free") come before its narrow ones, so that the
narrow ones win.

Quoted lines (">"), signatures and mail headers are skipped.  What is
guessed (a bare hour as am or pm, a weekday that is more than one date)
is noted, and sentences with days or times but no free or busy word are
reported.
"""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from zoneinfo import available_timezones

from .constraint import DAY_END, Element
from .timeparse import WEEKDAYS, check_tz, parse_date

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
FLIP = {"free": "busy", "busy": "free", "maybe": "busy"}
BUSY = "busy"

DAYPARTS = {
    "morning": (9 * 60, 12 * 60), "early morning": (7 * 60, 9 * 60),
    "late morning": (10 * 60, 12 * 60), "mid morning": (10 * 60, 11 * 60),
    "lunch": (12 * 60, 13 * 60), "lunchtime": (12 * 60, 13 * 60),
    "afternoon": (12 * 60, 17 * 60), "early afternoon": (12 * 60, 15 * 60),
    "late afternoon": (15 * 60, 17 * 60), "mid afternoon": (14 * 60, 16 * 60),
    "evening": (17 * 60, 21 * 60), "early evening": (17 * 60, 19 * 60),
    "late evening": (20 * 60, 23 * 60), "night": (19 * 60, 23 * 60),
}

ZONES = {
    "ET": "America/New_York", "EST": "America/New_York", "EDT": "America/New_York",
    "CT": "America/Chicago", "CST": "America/Chicago", "CDT": "America/Chicago",
    "MT": "America/Denver", "MST": "America/Denver", "MDT": "America/Denver",
    "PT": "America/Los_Angeles", "PST": "America/Los_Angeles", "PDT": "America/Los_Angeles",
    "AKST": "America/Anchorage", "HST": "Pacific/Honolulu",
    "UTC": "UTC", "GMT": "UTC", "BST": "Europe/London", "UK": "Europe/London",
    "WET": "Europe/Lisbon", "CET": "Europe/Berlin", "CEST": "Europe/Berlin",
    "EET": "Europe/Athens", "EEST": "Europe/Athens", "MSK": "Europe/Moscow",
    "IST": "Asia/Kolkata", "JST": "Asia/Tokyo", "KST": "Asia/Seoul", "HKT": "Asia/Hong_Kong",
    "SGT": "Asia/Singapore", "AEST": "Australia/Sydney", "AEDT": "Australia/Sydney",
    "NZST": "Pacific/Auckland", "NZDT": "Pacific/Auckland",
}
REGIONS = {"eastern": "America/New_York", "central": "America/Chicago",
           "mountain": "America/Denver", "pacific": "America/Los_Angeles"}
AMBIGUOUS_ZONES = {"IST": "Indian (not Irish or Israel)", "CST": "US Central (not China)"}

NOT_NAMES = set(WEEKDAYS) | set(MONTHS) | {
    "i", "we", "it", "this", "that", "the", "there", "he", "she", "they", "you", "thanks",
    "thank", "hi", "hello", "dear", "sorry", "yes", "no", "also", "and", "but", "so", "my",
    "our", "which", "what", "everyone", "everybody", "all", "both", "today", "tomorrow",
    "tonight", "next", "morning", "afternoon", "evening", "noon", "any", "either", "neither",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "anytime",
    "nothing", "none", "who", "when", "where", "how", "if", "then", "as", "unfortunately",
    "otherwise", "however", "though", "although", "actually", "just", "update", "re", "fwd",
    "let", "lets", "that's", "it's", "here", "here's", "please", "ok", "okay", "sure", "great"}
SPEAKER = {"i", "i'm", "i’m", "i'll", "i’ll", "i'd", "i’d", "my", "me", "we", "we're", "our"}
PRONOUNS = {"he", "she", "they", "his", "her", "their", "he's", "she's", "they're"}


@dataclass
class Context:
    """What the text is read against."""

    ref: date                      # when it was written: today, next week, a lone Friday
    first: date                    # the scheduling's days
    last: date
    length: int = 60               # minutes a time without an end lasts
    names: tuple[str, ...] = ()    # people known to the scheduling
    yours: str = ""                # the zone "your time" means
    week_start: int = 0
    state: str | None = None       # assumed when a statement has no free/busy word


@dataclass
class Reading:
    """What the text says about one person (None: the writer)."""

    subject: str | None
    elements: list[Element] = field(default_factory=list)
    tz: str = ""                   # the one zone the text gives, if just one
    notes: list[str] = field(default_factory=list)


# ---- scanning: items are (kind, value)

WD = (r"(?:mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?"
      r"|sat(?:urday)?|sun(?:day)?)")
MON = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
       r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
ORD = r"(?:st|nd|rd|th)?"
TO = r"\s*(?:-|to|through|thru|until|till|til)\s*"
END = r"(?![\w/:])"
LEAD = rf"(?:{WD},?\s+(?:the\s+)?)?"     # "Friday, Jan 8": the date says it all


def _tp(n: str) -> str:
    return (rf"(?:(?P<h{n}>\d{{1,2}})(?::(?P<m{n}>\d{{2}}))?\s*(?P<ap{n}>am|pm)?"
            rf"|(?P<w{n}>noon|midday|midnight))")


NOT_UNIT = r"(?!\s*(?:h\b|hours?|hrs?|mins?\b|minutes?|days?|weeks?|people|persons?|%|/))"
RULES: list[tuple[re.Pattern, str]] = []


def rule(pattern: str, flags=re.I):
    def add(func):
        RULES.append((re.compile(pattern, flags), func))
        return func
    return add


class Scan:
    """Scans one sentence into items, noting guesses."""

    def __init__(self, ctx: Context, notes: list[str]):
        self.ctx, self.notes = ctx, notes

    def items(self, text: str) -> list[tuple[str, object]]:
        out, pos = [], 0
        skip = re.compile(r"[\s,.:!?()\[\]\"“”*]+")
        word = re.compile(r"[\w'’]+|\S")
        while pos < len(text):
            m = skip.match(text, pos)
            if m:
                pos = m.end()
                continue
            for rx, func in RULES:
                m = rx.match(text, pos)
                if m:
                    found = func(self, m)
                    if found is not None:
                        found, pos = found if isinstance(found, tuple) else (found, m.end())
                        out += found
                        break
            else:
                pos = word.match(text, pos).end()
        return out

    # days

    def weekday(self, name: str) -> int:
        return WEEKDAYS.index(name[:3].lower())

    def lone_weekday(self, wd: int) -> date:
        """A weekday as one date: the first in the scheduling from when
        it was written, else the first in it, else the next one."""
        ctx = self.ctx
        start = max(ctx.first, ctx.ref)
        days = [start + timedelta(days=i) for i in range((ctx.last - start).days + 1)]
        days = [d for d in days if d.weekday() == wd]
        if not days:
            days = [ctx.first + timedelta(days=i) for i in range((ctx.last - ctx.first).days + 1)]
            days = [d for d in days if d.weekday() == wd]
        if not days:
            return ctx.ref + timedelta(days=(wd - ctx.ref.weekday()) % 7)
        if len(days) > 1:
            self.notes.append(f"{WEEKDAYS[wd].title()} read as {days[0]:%a %Y-%m-%d}"
                              f" (of {len(days)} in the scheduling)")
        return days[0]

    def dated(self, month: int, day: int, year: int | None = None) -> date | None:
        """A month and day, in the year that puts it nearest the scheduling."""
        ctx = self.ctx
        years = [year] if year else [ctx.ref.year - 1, ctx.ref.year, ctx.ref.year + 1]
        best = None
        for y in years:
            try:
                d = date(y, month, day)
            except ValueError:
                continue
            gap = max((ctx.first - d).days, (d - ctx.last).days, 0)
            if best is None or gap < best[0]:
                best = (gap, d)
        return best[1] if best else None

    def nth(self, day: int) -> date | None:
        """The day of the month day, in the scheduling or next after it was written."""
        ctx = self.ctx
        d = max(ctx.first, ctx.ref)
        for _ in range(400):
            if d.day == day and (d <= ctx.last or d >= ctx.ref):
                return d
            d += timedelta(days=1)
        return None

    def week_of(self, day: date) -> str:
        start = day - timedelta(days=(day.weekday() - self.ctx.week_start) % 7)
        return f"{start}..{start + timedelta(days=6)}"


def _span(a: date | None, b: date | None) -> list:
    if a is None or b is None:
        return []
    if b < a:
        a, b = b, a
    return [("days", (f"{a}..{b}" if b != a else str(a),))]


def _year(text: str | None) -> int | None:
    if not text:
        return None
    y = int(text)
    return y + 2000 if y < 100 else y


@rule(r";|(?:but|however|although|though|while|whereas)(?!\w)")
def _but(scan, m):
    return [("break", "but")]


@rule(r"(?:except(?:\s+(?:for|on|at))?|apart\s+from|other\s+than|besides|excluding|save\s+for)(?!\w)")
def _except(scan, m):
    return [("break", "except")]


@rule(r"(?:UTC|GMT)\s*(?P<sign>[+-])\s*(?P<n>\d{1,2})(?::?00)?(?!\w)", 0)
def _offset(scan, m):
    n = int(m["n"])
    if n > 14:
        return None
    # Etc/GMT zones count the other way round
    return [("zone", "UTC" if n == 0 else f"Etc/GMT{'-' if m['sign'] == '+' else '+'}{n}")]


@rule(r"(?P<a>[A-Z]{1,4})(?!\w)", 0)
def _abbreviation(scan, m):
    zone = ZONES.get(m["a"])
    if zone is None:
        return None
    if m["a"] in AMBIGUOUS_ZONES:
        scan.notes.append(f"{m['a']} read as {AMBIGUOUS_ZONES[m['a']]}: {zone}")
    return [("zone", zone)]


@rule(r"(?P<r>eastern|central|mountain|pacific)(?:\s+(?:standard|daylight))?(?:\s+time)?(?!\w)")
def _region(scan, m):
    return [("zone", REGIONS[m["r"].lower()])]


@rule(r"(?P<z>[A-Z][A-Za-z_]+/[A-Za-z_]+(?:/[A-Za-z_]+)?)(?!\w)", 0)
def _iana(scan, m):
    try:
        return [("zone", check_tz(m["z"]))]
    except ValueError:
        return None


@lru_cache
def _cities() -> dict[str, str]:
    out = {}
    for name in available_timezones():
        if "/" in name and not name.startswith(("Etc/", "SystemV/", "US/")):
            out.setdefault(name.rsplit("/", 1)[1].replace("_", " ").lower(), name)
    return out


@rule(r"(?:in\s+)?(?P<c>[A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\s+time(?!\w)", 0)
def _city(scan, m):
    zone = _cities().get(m["c"].lower())
    return None if zone is None else [("zone", zone)]


@rule(r"(?:my|our)\s+(?:local\s+)?time(?!\w)|local\s+time(?!\w)")
def _mine(scan, m):
    return []


@rule(r"(?:your|ur)\s+(?:local\s+)?time(?!\w)")
def _yours(scan, m):
    return [("zone", scan.ctx.yours)] if scan.ctx.yours else []


DATE_RULES = []


def date_rule(pattern: str):
    def add(func):
        DATE_RULES.append((re.compile(LEAD + pattern, re.I), func))
        return rule(LEAD + pattern)(func)
    return add


@rule(r"(?:the\s+)?week\s+of\s+")
def _week_of(scan, m):
    text, pos = m.string, m.end()
    for rx, func in DATE_RULES:
        found = rx.match(text, pos)
        if found:
            days = func(scan, found) or []
            if days:
                first = date.fromisoformat(days[0][1][0].partition("..")[0])
                return [("days", (scan.week_of(first),))], found.end()
    return None


@date_rule(rf"(?P<y>\d{{4}})-(?P<mo>\d\d)-(?P<d>\d\d)(?:{TO}(?P<y2>\d{{4}})-(?P<mo2>\d\d)-(?P<d2>\d\d))?{END}")
def _iso(scan, m):
    try:
        a = date(int(m["y"]), int(m["mo"]), int(m["d"]))
        b = date(int(m["y2"]), int(m["mo2"]), int(m["d2"])) if m["y2"] else a
    except ValueError:
        return None
    return _span(a, b)


@date_rule(rf"(?P<mo>{MON})\s*(?P<d>\d{{1,2}}){ORD}(?:{TO}(?:(?P<mo2>{MON})\s*)?(?P<d2>\d{{1,2}}){ORD})?"
           rf"(?:,?\s+(?P<y>\d{{4}}))?{END}")
def _month_day(scan, m):
    month = MONTHS.index(m["mo"][:3].lower()) + 1
    a = scan.dated(month, int(m["d"]), _year(m["y"]))
    if not m["d2"]:
        return _span(a, a)
    month2 = MONTHS.index(m["mo2"][:3].lower()) + 1 if m["mo2"] else month
    return _span(a, scan.dated(month2, int(m["d2"]), _year(m["y"])))


@date_rule(rf"(?P<d>\d{{1,2}}){ORD}(?:{TO}(?P<d2>\d{{1,2}}){ORD})?\s+(?:of\s+)?(?P<mo>{MON})"
           rf"(?:,?\s+(?P<y>\d{{4}}))?{END}")
def _day_month(scan, m):
    month = MONTHS.index(m["mo"][:3].lower()) + 1
    a = scan.dated(month, int(m["d"]), _year(m["y"]))
    b = scan.dated(month, int(m["d2"]), _year(m["y"])) if m["d2"] else a
    return _span(a, b)


@date_rule(rf"(?P<mo>\d{{1,2}})/(?P<d>\d{{1,2}})(?:/(?P<y>\d{{2,4}}))?{END}")
def _numeric(scan, m):
    month, day = int(m["mo"]), int(m["d"])
    if not 1 <= month <= 12:
        return None
    a = scan.dated(month, day, _year(m["y"]))
    if a is not None and day <= 12 and day != month:
        scan.notes.append(f"{m.group(0).strip()} read as month/day: {a:%a %Y-%m-%d}")
    return _span(a, a)


@date_rule(rf"(?:the\s+)?(?P<d>\d{{1,2}})(?:st|nd|rd|th)(?:{TO}(?:the\s+)?(?P<d2>\d{{1,2}})(?:st|nd|rd|th))?{END}")
def _nth(scan, m):
    a = scan.nth(int(m["d"]))
    b = scan.nth(int(m["d2"])) if m["d2"] else a
    return _span(a, b)


@rule(r"(?:the\s+)?day\s+after\s+tomorrow(?!\w)")
def _overmorrow(scan, m):
    return _span(scan.ctx.ref + timedelta(days=2), scan.ctx.ref + timedelta(days=2))


@rule(r"(?P<w>today|tomorrow|tonight)(?!\w)")
def _relative(scan, m):
    word = m["w"].lower()
    day = scan.ctx.ref + timedelta(days=word == "tomorrow")
    out = _span(day, day)
    if word == "tonight":
        out.append(("times", [DAYPARTS["evening"]]))
    return out


@rule(r"(?P<w>this|next|the\s+following)\s+week(?!\w)")
def _which_week(scan, m):
    ahead = 0 if m["w"].lower() == "this" else 7
    return [("days", (scan.week_of(scan.ctx.ref + timedelta(days=ahead)),))]


@rule(r"(?:(?:all|the\s+whole|the\s+entire|whole|entire|any\s+day(?:\s+(?:this|of\s+the))?)\s+week"
      r"|every\s*day|each\s+day|daily|any\s+day|all\s+days)(?!\w)")
def _every_day(scan, m):
    return [("days", ("all",))]


@rule(r"(?:on\s+)?(?:the\s+)?week[\s-]?days(?!\w)")
def _weekdays(scan, m):
    return [("days", ("weekdays",))]


@rule(r"(?:on\s+)?(?:this\s+|next\s+|the\s+)?week[\s-]?ends?(?!\w)")
def _weekends(scan, m):
    return [("days", ("weekends",))]


@rule(rf"(?:(?P<q>next|this|every|each|any|all)\s+)?(?P<a>{WD})(?P<pa>s)?(?:{TO}(?P<b>{WD})(?P<pb>s)?)?(?!\w)")
def _weekday(scan, m):
    a = scan.weekday(m["a"])
    b = scan.weekday(m["b"]) if m["b"] else a
    q = (m["q"] or "").lower()
    if q in ("every", "each", "any", "all") or m["pa"] or m["pb"]:
        return [("days", tuple(WEEKDAYS[(a + i) % 7] for i in range((b - a) % 7 + 1)))]
    if q in ("next", "this"):
        first = parse_date(f"{q} {WEEKDAYS[a]}", scan.ctx.ref) if q == "next" \
            else scan.ctx.ref + timedelta(days=(a - scan.ctx.ref.weekday()) % 7)
    else:
        first = scan.lone_weekday(a)
    return _span(first, first + timedelta(days=(b - a) % 7))


# times


def _clock(h: str | None, m: str | None, ap: str | None, w: str | None, end: bool = False
           ) -> tuple[int, bool] | None:
    """Minutes of the day and whether am/pm is known (or needed not)."""
    if w:
        w = w.lower()
        return (DAY_END if end else 0, True) if w == "midnight" else (12 * 60, True)
    hour, minute = int(h), int(m or 0)
    if minute > 59:
        return None
    if ap:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if ap.lower() == "pm" else 0)
        return hour * 60 + minute, True
    if hour > 23:
        return None
    return hour * 60 + minute, hour == 0 or hour > 12 or bool(m and h.startswith("0"))


def _guess(minutes: int) -> int:
    """A bare hour as working hours have it: 8-11 morning, 12-7 afternoon."""
    hour = minutes // 60
    return minutes if 8 <= hour <= 11 else minutes + 12 * 60 if 1 <= hour <= 7 else minutes


def _fix_end(start: int, end: int) -> int:
    if end == 0:
        return DAY_END
    if end <= start and end + 12 * 60 > start and end < 12 * 60:
        return end + 12 * 60
    return end


@rule(rf"(?:(?P<pre>from|between)\s+)?{_tp('1')}\s*(?P<sep>-|to|until|till|til|through|thru|and)\s*{_tp('2')}"
      rf"{NOT_UNIT}{END}")
def _time_range(scan, m):
    if m["sep"].lower() == "and" and (m["pre"] or "").lower() != "between":
        return None
    a = _clock(m["h1"], m["m1"], m["ap1"], m["w1"])
    b = _clock(m["h2"], m["m2"], m["ap2"], m["w2"], end=True)
    if a is None or b is None:
        return None
    (start, sure_a), (end, sure_b) = a, b
    if not (sure_a or sure_b) and not m["pre"] and not (m["sep"] == "-" or m["sep"].lower() == "to"):
        return None
    if sure_b and not sure_a:
        # "2-4pm", "11-1pm": the start as the end has it, unless that is later
        same = start + (12 * 60 if m["ap2"] and m["ap2"].lower() == "pm" and start < 12 * 60 else 0)
        start = same if same < end else start
    elif sure_a and not sure_b:
        end = _fix_end(start, end)
    elif not sure_a and not sure_b:
        start = _guess(start)
        end = _fix_end(start, end if end >= start else _guess(end))
        scan.notes.append(f"{m.group(0).strip()} read as "
                          f"{start // 60:02d}:{start % 60:02d}-{end // 60:02d}:{end % 60:02d}")
    if end == 0:
        end = DAY_END
    return [("times", [(start, end)])]


@rule(rf"(?:(?P<pre>at|around|about|@|~|from|after|since|past|starting(?:\s+(?:at|from))?|before|until"
      rf"|till|til|up\s+to|by|no\s+later\s+than|no\s+earlier\s+than)\s*)?{_tp('1')}{NOT_UNIT}{END}")
def _time(scan, m):
    pre = " ".join((m["pre"] or "").lower().split())
    if not pre and not (m["ap1"] or m["m1"] or m["w1"]):
        return None
    if pre[-1:].isalpha() and not m.string[m.end("pre"):m.end("pre") + 1].isspace():
        return None   # "afternoon" is not after noon
    found = _clock(m["h1"], m["m1"], m["ap1"], m["w1"], end=pre in ("before", "until", "till", "til"))
    if found is None:
        return None
    t, sure = found
    if not sure:
        t = _guess(t)
        scan.notes.append(f"{m.group(0).strip()} read as {t // 60:02d}:{t % 60:02d}")
    if pre in ("from", "after", "since", "past", "starting", "starting at", "starting from",
               "no earlier than"):
        return [("times", [(t, DAY_END)])]
    if pre in ("before", "until", "till", "til", "up to", "by", "no later than"):
        return [("times", [(0, t or DAY_END)])]
    return [("times", [(t, min(t + scan.ctx.length, DAY_END))])]


@rule(r"(?:all|the\s+whole|the\s+entire|whole|entire|full)[\s-]+day(?!\w)")
def _whole_day(scan, m):
    return [("times", [])]


@rule(r"(?:(?:in|during|on|over|at)\s+(?:the\s+)?)?(?:(?P<mod>early|late|mid)[\s-]*)?"
      r"(?P<part>morning|afternoon|evening|night|lunch\s*time|lunch)(?P<s>s)?(?!\w)")
def _daypart(scan, m):
    part = m["part"].lower().replace(" ", "")
    key = f"{m['mod'].lower()} {part}" if m["mod"] else part
    span = DAYPARTS.get(key, DAYPARTS[part])
    return [("times", [span])]


# words


@rule(r"(?:otherwise|(?:at\s+)?(?:any|all)\s+other\s+(?:times?|days?)|(?:the\s+)?rest\s+of\s+(?:the\s+)?"
      r"(?:time|week|days?)|any\s*time(?:\s+else)?|whenever|else(?:where)?|wide\s+open|all\s+the\s+time"
      r"|always|in\s+general|generally|flexible|most\s+(?:of\s+the\s+(?:week|time)|days))(?!\w)")
def _all(scan, m):
    word = m.group(0).lower()
    out = [("all", None)]
    if word in ("flexible", "wide open", "whenever"):
        out.append(("state", "free"))
    return out


@rule(r"(?:maybe|possibly|perhaps|if\s+(?:need\s+be|(?:really\s+|absolutely\s+)?(?:needed|necessary|"
      r"must|required|pressed)|there\s+is\s+no\s+other\s+(?:option|choice|time)|i\s+have\s+to)"
      r"|in\s+a\s+pinch|at\s+a\s+push|tentative(?:ly)?|(?:would|'d|’d)\s+rather\s+not|(?:rather\s+)?avoid|"
      r"(?:i\s+)?(?:would\s+)?prefer(?:ably)?\s+not|not\s+ideal(?:ly)?|less\s+ideal|"
      r"(?:not\s+)?(?:a\s+)?(?:last|second)\s+(?:resort|choice)|could\s+(?:possibly|probably|maybe)|"
      r"might\s+be\s+able|might(?!\s+not)|not\s+(?:great|preferred))(?!\w)")
def _maybe(scan, m):
    return [("state", "maybe")]


@rule(r"(?:can(?:no|['’])?t|cannot|unable|won['’]t\s+be\s+able|not\s+able|(?:does|do|will|would)n['’]t\s+work"
      r"|won['’]t\s+work|busy|booked|unavailable|occupied|out(?:\s+of\s+(?:the\s+)?(?:office|town))?|away"
      r"|off|travel(?:l?ing)?|on\s+(?:vacation|holiday|leave|pto)|(?:a\s+)?conflicts?|clash(?:es)?"
      r"|blocked|tied\s+up|taken|bad|no\s+good|impossible|teaching|in\s+(?:a\s+)?meetings?|not\s+possible"
      r"|out\s+of\s+the\s+question|no\s+way)(?!\w)")
def _busy(scan, m):
    return [("state", "busy")]


@rule(r"(?:not|never|\w+n['’]t)(?!\w)")
def _not(scan, m):
    return [("not", None)]


@rule(r"(?:free|available|avail|availability|open|ok(?:ay)?|fine|good|great|works?|(?:can|could)\s+"
      r"(?:do|make|meet|attend|join|come|manage)|doable|possible|prefer(?:red|ably)?|around(?!\s+\d)"
      r"|in\s+(?:the\s+)?office|in\s+town|best|suits?|convenient|happy\s+to|yes)(?!\w)")
def _free(scan, m):
    return [("state", "free")]


# ---- combining


@dataclass
class _Segment:
    days: list[str] = field(default_factory=list)
    times: list[tuple[int, int]] | None = None   # [] whole days, None not said
    last: str = ""                               # the kind added last


def _statements(items):
    """Items parted at breaks: (break before, items).  Besides "but" and
    "except", a second free or busy word parts them ("free Monday, busy
    Tuesday"), and so does "not" before days or times ("free Monday, not
    before 10")."""
    out = [("", [])]
    for i, (kind, value) in enumerate(items):
        current = out[-1][1]
        said = any(k in ("days", "times", "all") for k, _ in current)
        if kind == "break":
            out.append((value, []))
        elif kind == "state" and said and any(k == "state" for k, _ in current):
            out.append(("", [(kind, value)]))
        elif kind == "not" and (said or any(k == "state" for k, _ in current)) \
                and i + 1 < len(items) and items[i + 1][0] in ("days", "times"):
            out.append(("except", []))
        else:
            current.append((kind, value))
    return out


def _segments(items) -> list[_Segment]:
    """Days with their times: a new segment starts where, after a segment
    has both, times come or days follow times ("Mon 2pm and Tue 10am",
    "Mon 2pm and 4pm": Monday kept, but "2-3 on Tue and Thu")."""
    segs = [_Segment()]
    for kind, value in items:
        if kind not in ("days", "times"):
            continue
        seg = segs[-1]
        if seg.days and seg.times is not None and (kind == "times" or seg.last != kind):
            seg = _Segment()
            segs.append(seg)
        seg.last = kind
        if kind == "days":
            seg.days += [d for d in value if d not in seg.days]
        else:
            seg.times = (seg.times or []) + [t for t in value if t not in (seg.times or [])]
    return [s for s in segs if s.days or s.times is not None]


def _state_of(items) -> tuple[str | None, bool]:
    """The statement's own state, and whether it says "not" otherwise."""
    state, negated, prev = None, False, None
    for kind, value in items:
        if kind == "state":
            state = FLIP[value] if prev == "not" and value != "maybe" else value
        elif kind == "not":
            negated = True
        prev = kind
    return state, negated and state is None


def read_sentence(scan: Scan, text: str, state: str | None) -> tuple[list[Element], str | None]:
    """Elements a sentence gives (broad ones first) and the state it ends on."""
    items = scan.items(text)
    zones = [v for k, v in items if k == "zone"]
    zone = zones[-1] if zones else ""
    elements = []
    days: list[str] = []
    times: list[tuple[int, int]] = []
    for brk, stmt in _statements(items):
        own, negated = _state_of(stmt)
        if own is None and state is not None:
            own = FLIP[state] if brk == "except" else state
            if negated:
                own = FLIP[own]
        elif own is None and negated:   # "not Friday"
            own = BUSY
        segments = _segments(stmt)
        whole = any(k == "all" for k, _ in stmt)
        if not segments and whole:
            segments = [_Segment(["all"], [])]
        if not segments:
            state = own or state
            continue
        if own is None:
            scan.notes.append(f"no free or busy word in: {text.strip()!r}")
            continue
        for seg in segments:
            if seg.days:
                days = seg.days
            seg_days = seg.days or (["all"] if whole or not days else days)
            # "afternoons, except Thursday": Thursday afternoon
            seg_times = seg.times if seg.times is not None or brk != "except" else times
            elements.append(Element(own, tuple(seg_days), tuple(seg_times or ()), zone))
            times = seg_times or []
        state = own
    elements = list(dict.fromkeys(elements))   # "doesn't work, teaching all day": once
    elements.sort(key=lambda e: -e.breadth)
    return elements, state


# ---- text


def _writer(line: str) -> str | None:
    """Who wrote what follows a mail line like "From: Eve Smith <eve@..>"
    or "On Mon, Jan 4, 2027 Eve Smith <eve@..> wrote:"."""
    m = re.match(r"^From:\s*(.*)$", line) or re.match(r"^On\s.*?(\S.*?)\s*wrote:$", line)
    if not m:
        return None
    text = re.sub(r"<[^>]*>|\S+@\S+|[\"']", " ", line.removesuffix("wrote:"))
    words = re.findall(r"[A-Za-z][\w.'-]*", text.removeprefix("From:") if line.startswith("From:")
                       else text)
    name = []
    for word in reversed(words):
        if word.lower()[:3] in MONTHS + WEEKDAYS or word.lower() in ("am", "pm", "on", "at"):
            break
        name.insert(0, word)
    return " ".join(name) or None


def clean(text: str) -> list[tuple[str, str | None]]:
    """The sentences of text, without quoted mail, signatures, headers,
    with who wrote each when the mail says (else None)."""
    text = re.sub(r"\b([ap])\.\s?m\.?(?!\w)", r"\1m", text, flags=re.I)
    text = re.sub(r"[–—−]", "-", text)
    paragraphs, current, writer, signature = [], [], None, False

    def flush():
        if current:
            paragraphs.append((" ".join(current), writer))
        current.clear()

    for line in text.splitlines():
        stripped = line.strip()
        if stripped in ("--", "-- ") or stripped.startswith("-----Original Message"):
            flush()
            writer, signature = None, stripped.startswith("--")
            continue
        if _writer(stripped) or re.match(r"^(Sent|To|Cc|Date|Subject):\s", stripped):
            flush()
            writer, signature = _writer(stripped) or writer, False
            continue
        if signature or stripped.startswith(">"):
            continue
        bullet = re.match(r"^(?:[-*•]|\d+[.)])\s+", stripped)
        if not stripped or bullet:
            flush()
            stripped = stripped[bullet.end():] if bullet else ""
        if stripped:
            current.append(stripped)
    flush()
    return [(s, who) for p, who in paragraphs
            for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", p) if s.strip()]


SUBJECT = re.compile(
    r"^\s*(?P<name>[A-Z][\w.-]*(?:\s+[A-Z][\w-]*)?)\s*(?::|['’]s\b|,?\s+(?:is|are|was|can|can['’]t"
    r"|cannot|could|will|won['’]t|would|isn['’]t|has|says|said|wrote|should|might|may|only)\b)")


def _subject(sentence: str, ctx: Context, current: str | None) -> str | None:
    first = sentence.split()[0].lower().strip(",:") if sentence.split() else ""
    for name in ctx.names:
        if re.match(rf"\s*{re.escape(name)}(?!\w)", sentence, re.I):
            return name
    if first in SPEAKER:
        return None
    if first in PRONOUNS:
        return current
    m = SUBJECT.match(sentence)
    if m and m["name"].split()[0].lower() not in NOT_NAMES \
            and not re.fullmatch(rf"{WD}s?|{MON}", m["name"].split()[0], re.I):
        return m["name"]
    return current


def _known(name: str | None, ctx: Context) -> str | None:
    """A writer's name as the scheduling knows them, else their first name."""
    if not name:
        return None
    words = name.lower().split()
    for known in ctx.names:
        if known.lower() == name.lower() or known.lower() in words:
            return known
    return name.split()[0]


def interpret(text: str, ctx: Context) -> list[Reading]:
    """What text says about each person in it, in order of mention."""
    readings: dict[str | None, Reading] = {}
    subject, states = None, {}
    for sentence, writer in clean(text):
        subject = _subject(sentence, ctx, subject)
        who = subject or _known(writer, ctx)
        reading = readings.setdefault(who, Reading(who))
        scan = Scan(ctx, reading.notes)
        elements, state = read_sentence(scan, sentence, states.get(who, ctx.state))
        if elements:   # a sentence saying nothing about times doesn't set the tone
            states[who] = state
        reading.elements += elements
    out = [r for r in readings.values() if r.elements or r.notes]
    for reading in out:
        zones = {e.tz for e in reading.elements} - {""}
        if len(zones) == 1:   # said once, meant throughout
            reading.tz = zones.pop()
            reading.elements = [Element(e.state, e.days, e.times) for e in reading.elements]
        elif len(zones) > 1:
            reading.notes.append("several time zones: each constraint keeps its own")
    return out
