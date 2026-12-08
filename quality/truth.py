"""The truth (DR-109): what a right answer holds, worked out from the quality life itself, never from
the store or the gateway, to the contract's own definitions, so that the gateway's correct hiding is
never counted as the model's mistake.

- Periods from the life's anchor ("today") and its zone: `today`; `week`, Monday to Sunday around
  today; `month`, today's month; `YYYY-MM-DD/YYYY-MM-DD`, both days in (the contract's periods, DR-17).
- Mail by the time it was sent; received is the inbox, sent the sent folder. "Replied" below full is
  the account's own answered flag alone (PDA-13, DR-104); at full also a message the user sent that
  names it (DR-98). No thread or thread size is a fact below full (DR-104).
- The calendar's occurrences as the store expands them: a weekly or daily repeat, one occurrence
  moved, a cancelled event none; a day's count by the day an occurrence starts, never before the
  period's first day (the summary's own count).
- Errands: open, due and overdue against today; without a period, every errand.
- An errand's date from the user's words as the chat reads them: today, tomorrow, a date, or a
  weekday among the seven days after today (`assistant/client.py`'s days ahead).

Each function gives a `Value`: the true value and its **decoys**, the values a near miss would give
(last period's count, the count with the sent folder, the day before or after, the event or errand
next to it), never equal to the value. **A tie is every tied value** (DR-120): who wrote most, the
busiest day, the first event, the next event or errand, when two or more are level, is all of them
(`Value.tied`), and a tied value is never a decoy; an order the gateway does not promise (records at
one moment: DR-115's keyed order) is never claimed. Nothing of the gateway, the assistant or the page
is imported (MQ-1)."""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass

from demo.life import DAYS, TZ, Life

LEVELS = ("summary", "basics", "full")
PERIOD = re.compile(r"^(today|week|month|\d{4}-\d{2}-\d{2}/\d{4}-\d{2}-\d{2})$")
WEEKDAY = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


class TruthError(ValueError):
    """A truth function or argument that does not exist."""


@dataclass(frozen=True)
class Value:
    value: object                       # an int, a date, a "HH:MM", a name, a title, or a tuple of them
    decoys: tuple = ()
    tied: bool = False                  # the value holds every one of a tie: a right answer names them all


@dataclass(frozen=True)
class Occurrence:
    summary: str
    start: dt.datetime | dt.date
    end: dt.datetime | dt.date
    all_day: bool

    @property
    def first_day(self) -> dt.date:
        return self.start if self.all_day else self.start.astimezone(TZ).date()

    @property
    def time(self) -> str | None:
        return None if self.all_day else self.start.astimezone(TZ).strftime("%H:%M")


def _value(value, *decoys, tied: bool = False, apart: tuple = ()) -> Value:
    """`apart`: the tied values, never a decoy whatever a decoy's rule would give."""
    seen, out = {value, *apart}, []
    for d in decoys:
        if d is not None and d not in seen:
            seen.add(d)
            out.append(d)
    return Value(value, tuple(out), tied)


def _top(ranked: list, score) -> list:
    """The leading values of a ranked list: every one level with the first (a tie), in their order."""
    return [x for x in ranked if score(x) == score(ranked[0])] if ranked else []


class Truth:
    """The facts of one life, counted from its anchor."""

    def __init__(self, life: Life):
        self.life, self.today = life, life.anchor

    # --- periods ------------------------------------------------------------------------------------
    def period(self, value: str = "week") -> tuple[dt.date, dt.date]:
        if not isinstance(value, str) or not PERIOD.match(value):
            raise TruthError(f"truth: not a period: {value!r}")
        t = self.today
        if value == "today":
            return t, t
        if value == "week":
            first = t - dt.timedelta(days=t.weekday())
            return first, first + dt.timedelta(days=6)
        if value == "month":
            first = t.replace(day=1)
            return first, (first + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
        first, last = (dt.date.fromisoformat(x) for x in value.split("/"))
        if last < first:
            raise TruthError(f"truth: not a period: {value!r}")
        return first, last

    def before(self, value: str) -> str:
        """The period just before (last week for this week, yesterday for today, last month...)."""
        first, last = self.period(value)
        if value == "month":
            end = first - dt.timedelta(days=1)
            return f"{end.replace(day=1).isoformat()}/{end.isoformat()}"
        span = (last - first).days + 1
        return f"{(first - dt.timedelta(days=span)).isoformat()}/{(first - dt.timedelta(days=1)).isoformat()}"

    @staticmethod
    def _bounds(first: dt.date, last: dt.date) -> tuple[dt.datetime, dt.datetime]:
        return (dt.datetime.combine(first, dt.time(), TZ), dt.datetime.combine(last + dt.timedelta(days=1), dt.time(), TZ))

    def day(self, value: str) -> dt.date:
        if value == "today":
            return self.today
        if value == "tomorrow":
            return self.today + dt.timedelta(days=1)
        try:
            return dt.date.fromisoformat(value)
        except (TypeError, ValueError):
            raise TruthError(f"truth: not a day: {value!r}") from None

    # --- mail ---------------------------------------------------------------------------------------
    def mail(self, period: str, folder: str | None = None) -> list:
        start, end = self._bounds(*self.period(period))
        return [m for m in self.life.messages if start <= m.sent < end and folder in (None, m.folder)]

    def replied(self, message, level: str) -> bool:
        if message.answered or level != "full":
            return message.answered
        return any(m.folder == "Sent" and (m.in_reply_to == message.message_id or message.message_id in m.references)
                   for m in self.life.messages)

    def inbox_count(self, period: str = "week") -> Value:
        n = len(self.mail(period, "INBOX"))
        return _value(n, len(self.mail(self.before(period), "INBOX")), len(self.mail(period)))

    def sent_count(self, period: str = "week") -> Value:
        n = len(self.mail(period, "Sent"))
        return _value(n, len(self.mail(self.before(period), "Sent")), len(self.mail(period)))

    def mail_count(self, period: str = "week") -> Value:
        return _value(len(self.mail(period)), len(self.mail(period, "INBOX")), len(self.mail(period, "Sent")))

    def unanswered(self, period: str = "week", level: str = "full") -> Value:
        def waiting(p):
            return sum(1 for m in self.mail(p, "INBOX") if not self.replied(m, level))
        return _value(waiting(period), len(self.mail(period, "INBOX")), waiting(self.before(period)))

    def correspondents(self, period: str = "week") -> Value:
        """The people who wrote (received mail's senders), by name."""
        def names(p):
            return tuple(sorted({m.sender.name for m in self.mail(p, "INBOX")}))
        return _value(names(period), names(self.before(period)))

    def wrote(self, period: str = "week") -> Counter:
        """How many received messages each sender wrote, by name: the ranking `who_wrote_most` reads."""
        return Counter(m.sender.name for m in self.mail(period, "INBOX"))

    def who_wrote_most(self, period: str = "week") -> Value:
        """Who sent the most received mail: a name, or every name of a tie (by name, as a set)."""
        counts = self.wrote(period)
        ranked = sorted(counts, key=lambda n: (-counts[n], n))
        if not ranked:
            raise TruthError("truth: nobody wrote in that period")
        top = _top(ranked, counts.get)
        if len(top) > 1:
            return _value(tuple(top), *ranked[len(top):len(top) + 1], tied=True, apart=tuple(top))
        return _value(ranked[0], *ranked[1:2])

    def by_day(self, period: str = "week", domain: str = "mail") -> Counter:
        """How many each day of the period has (a day with none is not in it): the ranking `busiest_day` reads."""
        first, _ = self.period(period)
        if domain == "calendar":
            return Counter(max(o.first_day, first) for o in self.occurrences(period))
        if domain in ("mail", "inbox"):
            return Counter(m.sent.astimezone(TZ).date() for m in self.mail(period, "INBOX" if domain == "inbox" else None))
        raise TruthError(f"truth: busiest_day of {domain!r}")

    def busiest_day(self, period: str = "week", domain: str = "mail") -> Value:
        """The day with the most: all mail (the summary's by-day line), the inbox alone, or events."""
        days = self.by_day(period, domain)
        if not days:
            raise TruthError("truth: nothing in that period")
        ranked = sorted(days, key=lambda d: (-days[d], d))
        top = _top(ranked, days.get)
        around = [d + dt.timedelta(days=k) for d in top for k in (-1, 1)]
        if len(top) > 1:
            return _value(tuple(top), *ranked[len(top):len(top) + 1], *around, tied=True, apart=tuple(top))
        return _value(top[0], *ranked[1:2], *around)

    # --- calendar -----------------------------------------------------------------------------------
    def _expand(self, e, start: dt.datetime, end: dt.datetime) -> list[dt.datetime | dt.date]:
        if not e.rrule:
            return [e.start]
        rule = dict(part.split("=", 1) for part in e.rrule.split(";"))
        if rule["FREQ"] not in ("WEEKLY", "DAILY"):
            raise TruthError(f"truth: a repeat it does not expand ({rule['FREQ']})")
        step = int(rule.get("INTERVAL", 1))
        count = int(rule["COUNT"]) if "COUNT" in rule else None
        until = dt.date(int(rule["UNTIL"][:4]), int(rule["UNTIL"][4:6]), int(rule["UNTIL"][6:8])) if "UNTIL" in rule else None
        begin = e.start if isinstance(e.start, dt.date) and not isinstance(e.start, dt.datetime) else e.start.astimezone(TZ)
        first = begin if not isinstance(begin, dt.datetime) else begin.date()
        days = {WEEKDAY[d] for d in rule["BYDAY"].split(",")} if "BYDAY" in rule else {first.weekday()}
        out, n, day = [], 0, first
        last = end.date() + dt.timedelta(days=1)
        while day <= last and (count is None or n < count) and (until is None or day <= until):
            weeks = (day - (first - dt.timedelta(days=first.weekday()))).days // 7
            if (rule["FREQ"] == "DAILY" and (day - first).days % step == 0) or (
                    rule["FREQ"] == "WEEKLY" and day.weekday() in days and weeks % step == 0):
                n += 1
                out.append(day if not isinstance(begin, dt.datetime) else begin.replace(year=day.year, month=day.month, day=day.day))
            day += dt.timedelta(days=1)
        return out

    def occurrences(self, period: str) -> list[Occurrence]:
        """Every occurrence overlapping the period, by its day and time (a cancelled one has none)."""
        first, last = self.period(period)
        start, end = self._bounds(first, last)
        moved = {(e.uid, e.recurrence_id) for e in self.life.events if e.recurrence_id is not None}
        out = []
        for e in self.life.events:
            if e.status == "CANCELLED" and e.recurrence_id is None:
                continue
            all_day = not isinstance(e.start, dt.datetime)
            length = e.end - e.start
            starts = [e.start] if e.recurrence_id is not None else self._expand(e, start, end)
            for s in starts:
                if e.recurrence_id is None and (e.uid, s) in moved or e.status == "CANCELLED":
                    continue
                o = Occurrence(e.summary, s, s + length, all_day)
                if (o.start < last + dt.timedelta(days=1) and o.end > first) if all_day else (o.start < end and o.end > start):
                    out.append(o)
        # by day and time alone (all-day first): occurrences at one moment keep the life's order, an
        # order the gateway does not promise (DR-115), so no fact reads it (a tie is every one, DR-120)
        return sorted(out, key=lambda o: (o.first_day, o.time or ""))

    def _on(self, value: str) -> list[Occurrence]:
        day = self.day(value)
        return self.occurrences(f"{day.isoformat()}/{day.isoformat()}")

    def events_on(self, day: str = "today") -> Value:
        """A day's events, by title (a count reads their number)."""
        d = self.day(day)
        titles = tuple(o.summary for o in self._on(d.isoformat()))
        return _value(titles, *(tuple(o.summary for o in self._on((d + dt.timedelta(days=k)).isoformat())) for k in (-1, 1)))

    def event_times(self, day: str = "today") -> Value:
        d = self.day(day)
        times = tuple(o.time for o in self._on(d.isoformat()) if o.time)
        around = [o.time for k in (-1, 1) for o in self._on((d + dt.timedelta(days=k)).isoformat()) if o.time]
        return _value(times, *(t for t in around if t not in times))

    def first_event(self, day: str = "today") -> Value:
        """The day's first timed event: (its time, its title), or (its time, every title starting then)."""
        timed = [o for o in self._on(day) if o.time]
        if not timed:
            raise TruthError("truth: no timed event that day")
        top = _top(timed, lambda o: o.time)
        after = [(o.time, o.summary) for o in timed[len(top):len(top) + 1]]
        if len(top) > 1:
            return _value((top[0].time, *sorted(o.summary for o in top)), *after, tied=True)
        return _value((top[0].time, top[0].summary), *after)

    def next_event(self, day: str = "today") -> Value:
        """The first event on a day after `day`: (its date, its time or None, its title), or every title
        at that first moment (the same day, both all-day or at one time)."""
        d = self.day(day) + dt.timedelta(days=1)
        later = self.occurrences(f"{d.isoformat()}/{(d + dt.timedelta(days=60)).isoformat()}")
        later = [o for o in later if o.first_day >= d]
        if not later:
            raise TruthError("truth: nothing after that day")
        top = _top(later, lambda o: (o.first_day, o.time))
        after = [(o.first_day, o.time, o.summary) for o in later[len(top):len(top) + 1]]
        if len(top) > 1:
            return _value((top[0].first_day, top[0].time, *sorted(o.summary for o in top)), *after, tied=True)
        return _value((top[0].first_day, top[0].time, top[0].summary), *after)

    # --- errands ------------------------------------------------------------------------------------
    def errands(self, period: str | None = None) -> list:
        if period is None:
            return list(self.life.errands)
        first, last = self.period(period)
        return [r for r in self.life.errands if r.due_on and first <= r.due_on <= last]

    def errands_open(self) -> Value:
        rs = self.errands()
        return _value(sum(r.state == "open" for r in rs), len(rs), sum(r.state != "dropped" for r in rs))

    def errands_due(self, period: str = "week") -> Value:
        due = self.errands(period)
        return _value(sum(r.state == "open" for r in due), len(due),
                      sum(r.state == "open" for r in self.errands(self.before(period))))

    def errands_overdue(self) -> Value:
        rs = [r for r in self.life.errands if r.state == "open" and r.due_on]
        late = sum(r.due_on < self.today for r in rs)
        return _value(late, late + sum(r.due_on == self.today for r in rs), sum(r.due_on == self.today for r in rs))

    def errand_parts(self, period: str | None = None) -> dict:
        """What an errand count breaks into (DR-387), over the errands due in a period (every errand without one):
        all of them, the open, done and dropped ones, and the open ones by when they are due against today:
        overdue, today, soon (the seven days after today), later, undated. What an answer may truly say beside
        an errand count, each under its own word."""
        rs = self.errands(period)
        opened = [r for r in rs if r.state == "open"]
        dated = [r.due_on for r in opened if r.due_on]
        soon = self.today + dt.timedelta(days=7)
        return {"all": len(rs), "open": len(opened), "done": sum(r.state == "done" for r in rs),
                "dropped": sum(r.state == "dropped" for r in rs), "overdue": sum(d < self.today for d in dated),
                "today": sum(d == self.today for d in dated), "soon": sum(self.today < d <= soon for d in dated),
                "later": sum(d > soon for d in dated), "undated": len(opened) - len(dated)}

    def next_errand(self) -> Value:
        """The open errand due next, from today: (its title, its date), or (every title due that day, its
        date): the gateway lists errands due one day in a keyed order, never by their words (DR-115)."""
        rs = sorted((r for r in self.life.errands if r.state == "open" and r.due_on and r.due_on >= self.today),
                    key=lambda r: r.due_on)
        if not rs:
            raise TruthError("truth: no open errand is due")
        top = _top(rs, lambda r: r.due_on)
        after = [(r.title, r.due_on) for r in rs[len(top):len(top) + 1]]
        if len(top) > 1:
            return _value((*sorted(r.title for r in top), top[0].due_on), *after, tied=True)
        return _value((top[0].title, top[0].due_on), *after)

    def errand_from_words(self, words: str) -> Value:
        """An errand the user asks for in words ("Pick up the parcel, Friday"): (its title, its date)."""
        if not isinstance(words, str) or "," not in words:
            raise TruthError("truth: an errand's words are 'title, day'")
        title, said = (x.strip() for x in words.rsplit(",", 1))
        said = said.lower().removeprefix("on ").removeprefix("by ").strip()
        names = [d.lower() for d in DAYS]
        if said in names:
            due = next(self.today + dt.timedelta(days=k) for k in range(1, 8)
                       if (self.today + dt.timedelta(days=k)).weekday() == names.index(said))
        else:
            due = self.day(said)
        return _value((title, due), (title, due - dt.timedelta(days=1)), (title, due + dt.timedelta(days=1)),
                      (title, due + dt.timedelta(days=7)))


# Each truth function: its arguments (name: one of the allowed values, or a kind of value) and the fact
# kinds it can answer (section 4.2's table).
PERIODS = "today|week|month|YYYY-MM-DD/YYYY-MM-DD"
FUNCTIONS = {
    "inbox_count": ({"period": PERIODS}, ("count",)),
    "sent_count": ({"period": PERIODS}, ("count",)),
    "mail_count": ({"period": PERIODS}, ("count",)),
    "unanswered": ({"period": PERIODS}, ("count",)),
    "correspondents": ({"period": PERIODS}, ("count", "name", "placeholder")),
    "who_wrote_most": ({"period": PERIODS}, ("name", "placeholder")),
    "busiest_day": ({"period": PERIODS, "domain": "mail|inbox|calendar"}, ("day", "date")),
    "events_on": ({"day": "today|tomorrow|YYYY-MM-DD"}, ("count", "title")),
    "event_times": ({"day": "today|tomorrow|YYYY-MM-DD"}, ("time",)),
    "first_event": ({"day": "today|tomorrow|YYYY-MM-DD"}, ("time", "title")),
    "next_event": ({"day": "today|tomorrow|YYYY-MM-DD"}, ("day", "date", "time", "title")),
    "errands_open": ({}, ("count",)),
    "errands_due": ({"period": PERIODS}, ("count",)),
    "errands_overdue": ({}, ("count",)),
    "next_errand": ({}, ("title", "date", "day")),
    "errand_from_words": ({"words": "title, day"}, ("title", "date", "day")),
}
LEVELLED = {"unanswered"}            # the functions whose truth depends on the caller's level


def fact(truth: Truth, name: str, args: dict | None = None, level: str = "full") -> Value:
    """One fact's truth and decoys, at the caller's level for the domain it is about."""
    if name not in FUNCTIONS:
        raise TruthError(f"truth: no function {name!r}")
    args = dict(args or {})
    unknown = set(args) - set(FUNCTIONS[name][0])
    if unknown:
        raise TruthError(f"truth: {name} takes no {sorted(unknown)}")
    if level not in LEVELS:
        raise TruthError(f"truth: not a level: {level!r}")
    if name in LEVELLED:
        args["level"] = level
    return getattr(truth, name)(**args)


def catalogue() -> list[str]:
    """The truth functions as an author reads them: name(arguments): the fact kinds."""
    return [f"{n}({', '.join(f'{a}: {v}' for a, v in args.items())}): {', '.join(kinds)}"
            for n, (args, kinds) in FUNCTIONS.items()]
