"""The dates a question names, worked out by code (DR-383), counted from the gateway's reference date
("today") like every period (`gateway.periods`).

A small model reads the wrong dates more often than it miscounts: asked about 7 October it reads today,
"last week" becomes this week, one day becomes two. So the arithmetic is code's:

    named(text, today)   each date or period the question's own words name, as `Named`
    hint(found)          one line for the model: each of them as the period spelling `get_details` takes
    missed(found, read)  those no read covered, for the fixed line after the answer (`words.DATES_NOT_READ`)

What it reads is a fixed grammar and nothing else: an ISO date or range; a day and a month ("7 October",
"October 7th", "between 12 and 14 October", "8, 9 and 10 October", "28 September to 2 October"), with or
without a year; a month by name after "in", "during", "for" or "of"; today, yesterday, tomorrow; this, last
and next week, month and weekend; a weekday by name; and a week named by one of its days (DR-386): "the week
that ended on 4 October", "the week ending 4 October", "the week up to 4 October" are the 7 days that end
that day; "the week beginning 5 October" the 7 days from it; "the week of 5 October" the Monday to Sunday
that holds it, as `week` is everywhere here (`gateway.periods`). It is the same for any question and any
records: no word of a record is read, and nothing is known of what the records hold.

Where the words do not settle one meaning, code does not pick one:

- a date with no year may be any year's. It is spelled for the model only when one year's is near today
  (`NEAR` days), or when the weekday written with it fits one year alone ("Sunday 15 March"); a read of
  that date in the year before or after is never marked;
- a weekday alone ("Thursday") may be the one before today or the one after: nothing is spelled, and a
  read that covers either is not marked;
- a date the question counts from or up to ("the first thing after 13 October", "since 1 October", "the
  month ending 15 March", "the two weeks ending 4 October", "the week to 4 October", "the week from 5 October")
  names a day, not the period to read: it is spelled as a day and never checked. Only one week named by one of
  its days settles seven days; "last week ending 4 October" is that one week, once;
- anything else ("the last few days", "recently", "at the weekend", "Mondays") is not read at all.

The reads *cover* a named period when, together, they hold every day of it: a wider read ("the month" for one
day of it) is not marked (the figures block's own title says which dates its counts are for), and neither is a
period read a day at a time.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from gateway.periods import DAYS, MAX_DAYS, Period

MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december")
_SHORT = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10,
          "nov": 11, "dec": 12}
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MOST_NAMED = 6        # more dates than this in one question: read as none (a list, a pasted text)
MOST_TEXT = 2000      # characters of a question read
NEAR = 92             # days: a date with no year is spelled for the model only when one year's is this near today

_MONTH = "(?:" + "|".join(MONTHS) + "|" + "|".join(sorted(_SHORT, key=len, reverse=True)) + r")\b\.?"
_WEEKDAY = "(?:" + "|".join(WEEKDAYS) + ")"
_DAY = r"\d{1,2}(?:st|nd|rd|th)?(?![\d:])"
_JOIN = r"\s*(?:,\s*and\b\s*|,\s*|\band\b\s*|\bto\b\s*|\bthrough\b\s*|\buntil\b\s*|\btill\b\s*|[-–]\s*)"
_DAYS = rf"{_DAY}(?:{_JOIN}{_DAY})*"
_YEAR = r"(?:,?\s+(?P<year>(?:19|20)\d{2})(?![\d-]))?"
_LEAD = rf"(?P<lead>between\s+|from\s+)?(?:(?P<wd>{_WEEKDAY}),?\s+)?(?:the\s+)?"
_ISO = r"(\d{4})-(\d{2})-(\d{2})(?![\w-])"
_ISO_RANGE = re.compile(r"(?<![\w/-])" + _ISO + r"\s*(?:/|\bto\b|\bthrough\b|\buntil\b|–)\s*" + _ISO)
_ISO_DAY = re.compile(r"(?<![\w/-])" + _ISO)
_DAY_FIRST = re.compile(rf"(?<![\w:./-]){_LEAD}(?P<days>{_DAYS})\s+(?:of\s+)?(?P<month>{_MONTH})(?!\w){_YEAR}")
_MONTH_FIRST = re.compile(rf"(?<![\w:./-]){_LEAD}(?P<month>{_MONTH})\s+(?:the\s+)?(?P<days>{_DAYS})(?!\w){_YEAR}")
_MONTH_ALONE = re.compile(r"(?<!\w)(?:in|during|for|of|throughout)\s+(?P<month>" + "|".join(MONTHS) + r")\b"
                          + _YEAR)
# A month's name that is also another word or a person's name ("the last 2 may I ask", "what did Jan 5 say",
# "March 3 miles"): read as a month only in a clear date shape, else not at all. Before the day ("Jan 5"): a
# year or an ordinal with it, or a word before it that leads to a date. After the day ("2 may"): not when the
# next word makes it a verb.
_UNSURE = frozenset(_SHORT) | {"may", "march"}
_LEADS_TO_A_DATE = re.compile(r"(?:\b(?:on|for|from|since|until|till|before|after|between|by|to|and|of|during|in"
                              rf"|{_WEEKDAY}),?\s+(?:the\s+)?|^\s*)$")
_VERB_AFTER = re.compile(r"\s+(?:i|we|you|he|she|they|it|be|have|not|also|well|this|that|the|a|an|my|your|someone|"
                         r"anyone|one)\b")
_ORDINAL = re.compile(r"\d(?:st|nd|rd|th)\b")
_RANGE_WORD = re.compile(r"\bto\b|\bthrough\b|\buntil\b|\btill\b|[-–]")
# What joins two dates into one range ("28 September to 2 October"); "and" joins them only after "between".
_BETWEEN = re.compile(r"^\s*(?:to|through|until|till|[-–])\s*$")
_AND = re.compile(r"^\s*and\s*$")
# A date the question counts from, not the period it asks about. Next to it: the word before it, or a week or
# month it only marks the edge of ("the week that ended on Sunday 15 March"). "From" alone opens nothing ("the
# mail from last week" is last week's): it runs on only with a word of `_ONWARD` ("from 5 October onwards").
_OPEN = re.compile(r"(?:\b(?:by|past)\s+(?:the\s+)?(?:(?:end|start|beginning|morning|evening|night)\s+of\s+)?"
                   r"|\b(?:weeks?|weekends?|months?|fortnights?|days|years?)\s+(?:of|ending|ended|that\s+ended"
                   r"|which\s+ended|beginning|starting|commencing|up\s+to|leading\s+up\s+to|to|from)(?:\s+on)?\s+)$")
_SPAN_BEFORE = re.compile(r"\b(?:weeks?|weekends?|months?|fortnights?|days|years?)\s+$")
# Anywhere in the question, outside the dates themselves: a word that says it runs on from a date or up to one
# ("the first thing after 13 October", "what follows 9 October"). With one of them,
# every date it names is one it counts from: code cannot tell how far the period runs, so it claims none.
_ONWARD = re.compile(r"\b(?:before|after|since|until|till|follows|followed|following|next|later|earlier|upcoming"
                     r"|onwards?)\b")
# A week named by one of its days (DR-386), read just before the day: which seven days it is. "The week that
# ended on 4 October" was read as its last two days; the arithmetic is code's. One week alone: "the two weeks
# ending", "weeks ending", "the weekend ending", "the week to" and "the week from" settle no seven days, and
# their day is one the question counts from or up to (`_OPEN`), never the period to read.
_WEEK = r"\bweek\s+(?:(?:that|which)\s+)?"
_WEEK_BY = (
    (re.compile(_WEEK + r"(?:end(?:s|ed|ing)|(?:(?:leading|running)\s+)?up\s+to(?:\s+and\s+including)?)(?:\s+on)?\s+$"),
     "ends"),
    (re.compile(_WEEK + r"(?:beg[ai]n(?:s|ning)?|start(?:s|ed|ing)|commenc(?:es|ed|ing))(?:\s+on)?\s+$"), "begins"),
    (re.compile(r"\bweek\s+of\s+$"), "holds"),
)
_RELATIVE = re.compile(
    r"(?<![\w-])(?:(?P<day>today|tonight|yesterday|tomorrow|this\s+(?:morning|afternoon|evening))"
    r"|(?P<which>this|last|next|previous|coming)\s+(?P<unit>week|month|weekend)"
    rf"|(?:(?P<nth>this|last|next)\s+)?(?P<weekday>{_WEEKDAY}))(?!\w)")


@dataclass(frozen=True)
class Named:
    """One date or period a question names."""
    words: str                        # as the question wrote it (its own date words alone)
    periods: tuple[Period, ...]       # what it may mean; the first is the nearest to today
    spelled: Period | None = None     # the one meaning code gives the model; None when the words do not settle one
    open: bool = False                # a day the question counts from ("after 9 March"): never checked


def label(first: dt.date, last: dt.date) -> str:
    """`2026-10-07`, or `2026-10-05 to 2026-10-11`: as a result's own title writes its dates."""
    return first.isoformat() if first == last else f"{first.isoformat()} to {last.isoformat()}"


def spelling(period: Period) -> str:
    """The period as `get_details` takes it: `2026-10-07/2026-10-07`."""
    return f"{period.first.isoformat()}/{period.last.isoformat()}"


def _period(first: dt.date, last: dt.date) -> Period:
    if last < first or (last - first).days + 1 > MAX_DAYS or not (1900 <= first.year and last.year <= 2200):
        raise ValueError("period")
    return Period(first, last, label(first, last))


def _one(day: dt.date) -> Period:
    return Period(day, day, label(day, day))


def _distance(period: Period, today: dt.date) -> int:
    if period.first <= today <= period.last:
        return 0
    return min(abs((period.first - today).days), abs((period.last - today).days))


def _month_of(word: str) -> int:
    word = word.rstrip(".").lower()
    return MONTHS.index(word) + 1 if word in MONTHS else _SHORT[word]


def _in_years(first: tuple, last: tuple, today: dt.date, weekday: int | None = None) -> tuple[tuple, bool]:
    """A period from (year or None, month, day) to (year or None, month, day), day 0 the month's last: every
    period it may be, the nearest to today first, and whether the words settle one. With a year, that one.
    With none: this year's, last year's and next year's, settled when the weekday written with it fits one of
    them alone, or when the nearest is within `NEAR` days of today. A range whose last month comes before its
    first runs over the new year ("28 December to 3 January"): a year written at one end is that end's ("28
    December to 3 January 2027" begins in 2026). A range written backwards within a month ("3 to 1 October")
    is no period: nothing is read from it."""
    found = []
    turns = last[2] != 0 and last[1] < first[1]             # over the new year
    if last[2] != 0 and last[1] == first[1] and last[2] < first[2] and not (first[0] and last[0]):
        return (), False
    for y in ([None] if first[0] or last[0] else [today.year - 1, today.year, today.year + 1]):
        try:
            begins_in = first[0] or (y if y is not None else last[0] - (1 if turns else 0))
            ends_in = last[0] or (first[0] + (1 if turns else 0) if y is None else y + (1 if turns else 0))
            begins = dt.date(begins_in, first[1], first[2])
            if last[2] == 0:
                ends = (dt.date(ends_in, last[1], 1) + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
            else:
                ends = dt.date(ends_in, last[1], last[2])
            found.append(_period(begins, ends))
        except ValueError:
            continue
    found.sort(key=lambda p: (_distance(p, today), p.first))
    if weekday is not None:
        fits = [p for p in found if p.first.weekday() == weekday]
        if fits:
            return tuple(fits), len(fits) == 1 or _distance(fits[0], today) <= NEAR
    return tuple(found), bool(found) and (len(found) == 1 or _distance(found[0], today) <= NEAR)


def _dated(text: str) -> list[dict]:
    """Every date written out, as {span, first, last, lead, weekday, joins}: (year or None, month, day) at
    each end; `joins`: a single day, which a range word may join to the next."""
    found, taken = [], [False] * len(text)

    def free(m: re.Match) -> bool:
        return not any(taken[m.start():m.end()])

    def take(m: re.Match) -> None:
        for i in range(m.start(), m.end()):
            taken[i] = True

    def keep(m: re.Match, first, last, lead=None, weekday=None) -> None:
        take(m)
        found.append({"span": m.span(), "first": first, "last": last, "lead": lead, "weekday": weekday,
                      "joins": first == last})

    for m in _ISO_RANGE.finditer(text):
        numbers = [int(g) for g in m.groups()]
        keep(m, tuple(numbers[:3]), tuple(numbers[3:]))
    for m in _ISO_DAY.finditer(text):
        if free(m):
            day = tuple(int(g) for g in m.groups())
            keep(m, day, day)
    for pattern in (_DAY_FIRST, _MONTH_FIRST):
        for m in pattern.finditer(text):
            if not free(m):
                continue
            days = [int(d) for d in re.findall(r"\d{1,2}", m.group("days"))]
            year = int(m.group("year")) if m.group("year") else None
            month = _month_of(m.group("month"))
            lead = (m.group("lead") or "").strip() or None
            weekday = WEEKDAYS.index(m.group("wd")) if m.group("wd") else None
            ranged = bool(_RANGE_WORD.search(m.group("days"))) or lead == "between"
            word = m.group("month").rstrip(".")
            sure = (word not in _UNSURE or year is not None or bool(_ORDINAL.search(m.group("days")))
                    or weekday is not None or lead is not None)
            if not sure and pattern is _MONTH_FIRST:
                sure = bool(_LEADS_TO_A_DATE.search(text[:m.start()]))
            elif not sure:
                sure = word in _SHORT or not _VERB_AFTER.match(text[m.end():])
            if not sure:
                continue                  # not read as a date; a relative word in it may still be read
            if not all(1 <= d <= 31 for d in days):
                take(m)
            elif len(days) == 1:
                keep(m, (year, month, days[0]), (year, month, days[0]), lead, weekday)
            elif ranged and len(days) == 2:
                keep(m, (year, month, days[0]), (year, month, days[1]), lead)
            elif not ranged and days == list(range(days[0], days[0] + len(days))):
                keep(m, (year, month, days[0]), (year, month, days[-1]), lead)       # "8, 9 and 10 October"
            else:
                take(m)                   # "3, 9 and 20 to 22 October": not read, and not read as anything else
    for m in _MONTH_ALONE.finditer(text):
        if free(m) and not (m.group("month") in _UNSURE and not m.group("year") and _VERB_AFTER.match(text[m.end():])):
            year = int(m.group("year")) if m.group("year") else None
            month = _month_of(m.group("month"))
            keep(m, (year, month, 1), (year, month, 0))
    found.sort(key=lambda f: f["span"])
    # two days joined by a range word are one range: "28 September to 2 October", "between 30 Sep and 2 Oct"
    out: list[dict] = []
    for f in found:
        before = out[-1] if out else None
        if before and before["joins"] and f["joins"]:
            between = text[before["span"][1]:f["span"][0]]
            if _BETWEEN.match(between) or (before["lead"] == "between" and _AND.match(between)):
                out[-1] = {"span": (before["span"][0], f["span"][1]), "first": before["first"], "last": f["last"],
                           "lead": before["lead"], "weekday": None, "joins": False}
                continue
        out.append(f)
    return out


def _relative(m: re.Match, today: dt.date) -> tuple[tuple, bool]:
    """A relative word's periods, and whether the words settle one meaning."""
    monday = today - dt.timedelta(days=today.weekday())
    if m.group("day"):
        word = m.group("day").split()[0]
        return (_one(today + dt.timedelta(days={"yesterday": -1, "tomorrow": 1}.get(word, 0))),), True
    if m.group("unit"):
        step = {"this": 0, "last": -1, "previous": -1, "next": 1, "coming": 1}[m.group("which")]
        if m.group("unit") == "week":
            first = monday + dt.timedelta(days=7 * step)
            return (_period(first, first + dt.timedelta(days=6)),), True
        if m.group("unit") == "weekend":
            first = monday + dt.timedelta(days=7 * step + 5)
            return (_period(first, first + dt.timedelta(days=1)),), True
        first = today.replace(day=1)
        for _ in range(abs(step)):
            first = ((first - dt.timedelta(days=1)) if step < 0 else (first + dt.timedelta(days=32))).replace(day=1)
        return (_period(first, (first + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)),), True
    # a weekday by name: every day it may mean, and one meaning only where they agree
    at = WEEKDAYS.index(m.group("weekday"))
    this_week = monday + dt.timedelta(days=at)
    before = today - dt.timedelta(days=(today.weekday() - at) % 7 or 7)       # the last one before today
    after = today + dt.timedelta(days=(at - today.weekday()) % 7 or 7)        # the next one after today
    nth = m.group("nth")
    if nth == "this":
        days = [this_week, today if today.weekday() == at else after]
    elif nth == "last":
        days = [before, this_week - dt.timedelta(days=7)]
    elif nth == "next":
        days = [after, this_week + dt.timedelta(days=7)]
    else:
        days = [before, after] + ([today] if today.weekday() == at else [])
    days = sorted(set(days), key=lambda d: (abs((d - today).days), d))
    return tuple(_one(d) for d in days), len(days) == 1


def _week_by(before: str) -> tuple[int, str] | None:
    """Where the words just before a day make it one day of a week ("week ending "), and which: (where those
    words begin, "ends", "begins" or "holds")."""
    for pattern, which in _WEEK_BY:
        m = pattern.search(before)
        if m:
            return m.start(), which
    return None


def _week(day: dt.date, which: str) -> Period | None:
    """The seven days a week named by one of its days is: those ending that day, those from it, or the Monday
    to Sunday that holds it."""
    try:
        first = {"ends": day - dt.timedelta(days=6), "begins": day,
                 "holds": day - dt.timedelta(days=day.weekday())}[which]
        return _period(first, first + dt.timedelta(days=6))
    except (ValueError, OverflowError):
        return None


def _weeks(periods: tuple, which: str) -> tuple:
    """Each day the words may mean, as the week it names; none when one of them is no single day or no week."""
    found = [_week(p.first, which) if p.first == p.last else None for p in periods]
    return () if None in found else tuple(found)


def named(text, today: dt.date) -> list[Named]:
    """The dates and periods a question's own words name, in the order it names them; none when it names
    none, or more than a question would (`MOST_NAMED`)."""
    if not isinstance(text, str) or not text.strip():
        return []
    text = " ".join(text[:MOST_TEXT].split())
    low = text.lower()
    if len(low) != len(text):             # a letter whose lower case is longer: the places no longer agree
        text = low
    dated, blank = _dated(low), list(low)
    for f in dated:
        for i in range(*f["span"]):
            blank[i] = " "
    rest = "".join(blank)
    onward = bool(_ONWARD.search(_RELATIVE.sub(" ", rest)))
    found: list[tuple[tuple[int, int], Named]] = []
    by_day: list[tuple[int, int]] = []    # where a week named by one of its days stands in the text
    for f in dated:
        start, end = f["span"]
        periods, settled = _in_years(f["first"], f["last"], today, f["weekday"])
        if not periods:
            continue                      # "31 June": no such day, so nothing is read from it
        # a range written out has both its ends ("from 1 to 4 October"): the word before it opens nothing
        ranged = f["first"] != f["last"] and f["last"][2] != 0
        week = None if onward or ranged else _week_by(low[:start])
        weeks = _weeks(periods, week[1]) if week else ()
        if weeks:                         # "the week that ended on 4 October": those seven days, read and checked
            by_day.append((week[0], end))
            found.append(((week[0], end), Named(text[week[0]:end].strip(" ,."), weeks,
                                                weeks[0] if settled else None)))
            continue
        counted_from = onward or (not ranged and bool(_OPEN.search(low[:start])))
        # "the week from 5 October": the date's own words begin with "from", after a week or a month
        counted_from = counted_from or (not ranged and low[start:end].startswith("from ")
                                        and bool(_SPAN_BEFORE.search(low[:start])))
        found.append(((start, end), Named(text[start:end].strip(" ,."), periods, periods[0] if settled else None,
                                          counted_from)))
    for m in _RELATIVE.finditer(rest):
        periods, settled = _relative(m, today)
        # a week named by a day in relative words ("the week ending yesterday", "the week beginning Monday")
        week = None if onward or m.group("unit") else _week_by(rest[:m.start()])
        weeks = _weeks(periods, week[1]) if week else ()
        if weeks:
            by_day.append((week[0], m.end()))
            found.append(((week[0], m.end()), Named(text[week[0]:m.end()], weeks, weeks[0] if settled else None)))
            continue
        found.append((m.span(), Named(text[m.start():m.end()], periods, periods[0] if settled else None,
                                      onward or bool(_OPEN.search(rest[:m.start()])))))
    # "last week ending 4 October", "next week of 5 October": the week is the one its day names, once. The
    # "last week" before it is the same word, not a second period
    found = [(span, item) for span, item in found
             if span in by_day or not any(first < span[1] and span[0] < last for first, last in by_day)]
    found.sort(key=lambda item: item[0])
    out: list[Named] = []
    for _, item in found:
        if not any(item.periods == other.periods and item.open == other.open for other in out):
            out.append(item)
    return out if len(out) <= MOST_NAMED else []


def hint(found: list[Named]) -> str | None:
    """One line for the model: each named date as the period `get_details` takes, so no model works a date
    out. A date the question counts from is given as its day; one the words do not settle is left out."""
    parts = []
    for item in found:
        p = item.spelled
        if p is None:
            continue
        if item.open:
            day = f"{DAYS[p.first.weekday()]} {p.first.isoformat()}" if p.first == p.last else label(p.first, p.last)
            parts.append(f'"{item.words}" is {day} (the question counts from it or up to it: read on from there)')
        else:
            parts.append(f'"{item.words}" is the period {spelling(p)}')
    if not parts:
        return None
    return "The dates the question names, worked out by code: " + "; ".join(parts) + ". Use them as written."


def touches(read: Period, item: Named) -> bool:
    """Whether a read holds any day of one of the periods the words may mean: such a read is one of those the
    question needs, even where it takes several to cover the period (a day at a time)."""
    return any(read.first <= p.last and p.first <= read.last for p in item.periods)


def _joined(spans: list[Period]) -> list[tuple[dt.date, dt.date]]:
    """The days read, as runs of days: reads that overlap or follow one another day to day are one run."""
    runs: list[tuple[dt.date, dt.date]] = []
    for first, last in sorted((p.first, p.last) for p in spans):
        if runs and first <= runs[-1][1] + dt.timedelta(days=1):
            runs[-1] = (runs[-1][0], max(runs[-1][1], last))
        else:
            runs.append((first, last))
    return runs


def covers(read: list, item: Named) -> bool:
    """Whether the reads, together, hold every day of one of the periods the words may mean: "8, 9 and 10
    October" read a day at a time is read."""
    runs = _joined([p for p in read or () if p is not None])
    return any(first <= p.first and p.last <= last for p in item.periods for first, last in runs)


def missed(found: list[Named], read: list) -> list[Named]:
    """The named dates the reads did not cover between them. `read`: each given read's period, None for a read
    of every record (the errands' default). With no read that has a period there is nothing to compare, and
    nothing is missed."""
    spans = [p for p in read or () if p is not None]
    if not spans:
        return []
    return [item for item in found if not item.open and not covers(spans, item)]


def asked_label(item: Named) -> str:
    """A named date in a fixed line: code's own dates, never the question's words. Where the words may mean
    either of two days, both."""
    if item.spelled is not None:
        return label(item.spelled.first, item.spelled.last)
    return " or ".join(label(p.first, p.last) for p in sorted(item.periods, key=lambda p: p.first))


def read_label(read: list, most: int = 4) -> str:
    """The periods read, each once, in the order they were read."""
    labels = list(dict.fromkeys(label(p.first, p.last) for p in read or () if p is not None))
    more = len(labels) - most
    return "; ".join(labels[:most]) + (f"; and {more} more" if more > 0 else "")
