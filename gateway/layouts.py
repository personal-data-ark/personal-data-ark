"""The records of one domain, laid out by code at a level (contract §5).

- `summary`: counts, totals and dates in aggregate; no person, no placeholder, no contact
  detail and no words of any record (PDA-13).
- `basics`: one line per record: its headline (subject, title), time and state, with people and
  personal places as placeholders, contact details as contact placeholders, and no body text
  (PDA-14). Free text (a subject, an event's summary and place, an errand's title) is never read
  against the store, whoever wrote it (DR-96, "item 6"; DR-75's rule for an outsider's words, now
  for all): capitalised words `[a person]`, contact details with no owner. The store's people
  appear as placeholders only through structured fields: a message's sender and recipients, an
  event's people (an invite's people counted, never placed, DR-75). Organisations appear as
  `Organisation A`, unless the user named their domain as safe to name.
- `full`: the records with real names, addresses and their words (notes, descriptions, a message's text:
  its plain-text body, DR-390).
A basics or full result begins with the summary's lines for the same records (`counts`: the period's, and the
person's where one is given), worked out exactly as summary works them out, with summary's definitions at every
level (G2, GF6): the same question gives the same counts whatever the level, but for one person's, which count the
records the level shows them on (DR-259, DR-302). At full, mail adds one terms line
after them (`store.catalog.terms.full_line`): its counts' "no reply yet" is the account's flag, each message's own
"replied" its thread's (DR-98, DR-104). Every term a layout writes is defined in store/catalog/terms.yaml (GF7).
Credentials are `[removed]` at every level (PDA-16). Each record is one numbered line, its words
on one line, so nothing in a record can pass for the result's own lines.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from dataclasses import dataclass, field

from gateway import periods
from gateway.placeholders import Deferred, Session, fill
from gateway.records import at_level, in_day_order, one_line, overdue
from gateway.scrub import Directory, Scrubber, full_text
from store.catalog import terms

PAGE = 20


@dataclass
class Laid:
    lines: list[str]
    records: int = 0                 # records given on this page
    total: int = 0                   # records in the period
    removed: int = 0                 # credentials removed
    contacts: int = 0                # contact details given as a placeholder
    persons: set = field(default_factory=set)
    # at full: each person the page showed in clear, (address, name shown, is the user): the read's
    # own record of whom it gave, which a worded answer's scrubber knows alone (ask.place, DR-39)
    shown: list = field(default_factory=list)
    # below full: the placeholders the page's structured fields gave (`Scrubber.given`), the only ones a
    # worded answer drawing on it may keep (DR-102)
    given: list = field(default_factory=list)
    # the summary's lines for the records of the result, at every level (GF6): code's counts, no person, no words
    counts: list = field(default_factory=list)
    # at basics and full, what the result gives before the page's records (GF6): those counts, then, for mail at
    # full, the terms line; none at summary, whose lines are the counts themselves (`core._text` places it)
    head: list = field(default_factory=list)
    # the numbers code itself wrote into the page beyond its counts lines (a thread's size, how many others, how
    # many more, the records in all on a page line): with the counts lines, the numbers the read gave an answer
    # (GF10: `ask.given_numbers`, DR-266 amended). Never a number from a record's own words.
    stated: list = field(default_factory=list)
    # at basics and full, what the level adds to the counts (DR-383): for mail, the senders who wrote most; for the
    # calendar, each day's first event. Worked out by code over all of the result's records, with people and
    # words exactly as this level's own lines show them; none at summary, which shows neither. In `head` after
    # the counts.
    detail: list = field(default_factory=list)
    # mail at full alone (DR-386): the "wrote most" line laid out a second time as basics lays it, on a session
    # that gives no placeholder ({lines, refs}: marks for its senders and whom each stands for, `Deferred`). A
    # worded answer whose names are held to placeholders gives it in its figures block with the answer's own
    # placeholders (`ask.distinct_figures`); no name or address is in it.
    placed: dict = field(default_factory=dict)


def paged(records: list[dict], page: int) -> tuple[list[dict], int, int]:
    """The page's records, the number of the first, and the number of pages."""
    pages = max(1, -(-len(records) // PAGE))
    start = (page - 1) * PAGE
    return records[start:start + PAGE], start + 1, pages


def _per_day(dates: list[dt.date], period: periods.Period | None, what: str = "", every: list | None = None) -> str:
    """The counts for each day (each week, past 31 days) as one line. `what`: what is counted, written before
    "by day" so the line's numbers cannot be read as another count's ("Received by day", DR-386). `every`: the
    days the line names, where they are more than the dates counted (a day with mail sent and none received is
    named with 0)."""
    counts = Counter(dates)
    named = sorted(set(every)) if every is not None else sorted(counts)
    # no period (a record set made by hand, the tests'): the span of the dates themselves
    span = period.days() if period else ((max(named) - min(named)).days + 1 if named else 0)
    lead = f"{what} by" if what else "By"
    if span <= 31:
        return f"{lead} day: " + (", ".join(f"{periods.day(d, None)}: {counts[d]}" for d in named) or "none") + "."
    weeks = Counter(d - dt.timedelta(days=d.weekday()) for d in dates)
    return f"{lead} week (from Monday): " + ", ".join(
        f"{w.isoformat()}: {weeks[w]}" for w in sorted({d - dt.timedelta(days=d.weekday()) for d in named})) + "."


def _most_received(dates: list[dt.date]) -> str | None:
    """The day the most messages were received on, a tie given as a tie (DR-386): code's answer to "which day
    brought the most mail in", so no model picks it from the days' counts. None when the received mail is on
    fewer than two days: there is nothing to compare."""
    counts = Counter(dates)
    if len(counts) < 2:
        return None
    most = max(counts.values())
    top = [d for d in sorted(counts) if counts[d] == most]
    if len(top) == 1:
        return f"The day with the most received: {periods.day(top[0], None)} ({most} received)."
    return (f"The day with the most received: a tie of {', '.join(periods.day(d, None) for d in top[:MOST_DAYS])}"
            + (f" and {len(top) - MOST_DAYS} more days" if len(top) > MOST_DAYS else "") + f" ({most} received each).")


# --- summary --------------------------------------------------------------------------------------------

def mail_summary(records: list[dict], period, zone, today, apart: bool = False) -> Laid:
    """`apart`: whether the days are also given for received mail alone (DR-386). Never at summary: the
    summary's days are received plus sent, as they were before the line had a name, and received by day beside
    them would give sent by day by subtraction, which summary never gave. Basics and full list each message
    with its day and its direction, so there the two lines give nothing the records do not."""
    received = [r for r in records if r["direction"] == "in"]
    senders = {(r["from_address"] or "").lower() for r in received}
    waiting = sum(1 for r in received if not r["answered"])
    lines = [f"{len(records)} messages: {len(received)} received, {len(records) - len(received)} sent.",
             f"{len(senders)} correspondents wrote; {waiting} received messages have no reply yet."]
    if records:
        # each line under the name of what it counts (DR-386): a line that said only "By day" was read as the
        # inbox, and its numbers are received plus sent
        every = [r["sent_at"].astimezone(zone).date() for r in records]
        lines.append(_per_day(every, period, "Received plus sent"))
        if apart:
            # after summary's own lines, so basics and full begin with them (PDA-59)
            came = [r["sent_at"].astimezone(zone).date() for r in records if r["direction"] == "in"]
            lines.append(_per_day(came, period, "Received", every))
            most = _most_received(came)
            if most:
                lines.append(most)
    return Laid(lines, total=len(records))


def calendar_summary(records: list[dict], period, zone, today) -> Laid:
    days = Counter()
    for r in records:
        first = r["start"].astimezone(zone).date() if not r["all_day"] else r["start"].date()
        days[max(first, period.first) if period else first] += 1
    all_day = sum(1 for r in records if r["all_day"])
    lines = [f"{len(records)} events on {len(days)} days ({all_day} all day)."]
    if records:
        busiest = max(sorted(days), key=lambda d: days[d])
        lines.append(f"The busiest day: {periods.day(busiest, None)} ({days[busiest]} events).")
        lines.append(_per_day(list(days.elements()), period))
    return Laid(lines, total=len(records))


def errands_summary(records: list[dict], period, zone, today, late_in_all: int | None = None) -> Laid:
    """`late_in_all`: for a read of one period, how many open errands are overdue among every errand (DR-386).
    A period's errands are those due in it, so its own "overdue" says nothing of the errands due before it: a
    read of today alone has none by definition. The line gives the number a question about overdue errands
    means, whatever period was read; a count, as a read of every errand gives it at any level."""
    state = Counter(r["state"] for r in records)
    open_ = [r for r in records if r["state"] == "open"]
    late = sum(1 for r in open_ if overdue(r, today))
    now = sum(1 for r in open_ if r["due_on"] == today)
    week = sum(1 for r in open_ if r["due_on"] and today < r["due_on"] <= today + dt.timedelta(days=7))
    later = sum(1 for r in open_ if r["due_on"] and r["due_on"] > today + dt.timedelta(days=7))
    undated = sum(1 for r in open_ if r["due_on"] is None)
    lines = [f"{len(records)} errands: {state['open']} open, {state['done']} done, {state['dropped']} dropped.",
             f"Open: {late} overdue, {now} due today, {week} due in the next 7 days, {later} due later, "
             f"{undated} with no date."]
    if period is not None and late_in_all is not None:
        lines[1] = "Of the errands due in this period, open: " + lines[1][len("Open: "):]
        lines.append(f"Of every errand, whatever the period: {late_in_all} overdue.")
    return Laid(lines, total=len(records))


SUMMARY = {"mail": mail_summary, "calendar": calendar_summary, "errands": errands_summary}


def counts(domain: str, records: list[dict], *, period, zone, today: dt.date, late_in_all: int | None = None,
           level: str = "summary") -> list[str]:
    """The counts lines for these records (GF6), whatever level the result is at: summary's own layout, over
    the records as summary reads them (`at_level(..., "summary", ...)`: a message's "replied" is the account's
    flag alone, no thread, DR-104), so they equal a summary result's lines for the same request, but for mail
    above summary, which has two lines more: the days of received mail alone and the day with the most
    (`mail_summary`, DR-386). The lines hold no person and no words of a record (PDA-13)."""
    return _summary(domain, at_level(domain, "summary", records), period, zone, today, late_in_all,
                    received=level != "summary").lines


def _summary(domain: str, records: list[dict], period, zone, today, late_in_all: int | None = None,
             received: bool = False) -> Laid:
    if domain == "errands":
        return errands_summary(records, period, zone, today, late_in_all)
    if domain == "mail":
        return mail_summary(records, period, zone, today, received)
    return SUMMARY[domain](records, period, zone, today)


# --- basics and full -------------------------------------------------------------------------------------

MOST_TOP = 5          # senders named in a tie for the most
MOST_THEN = 3         # senders named with the next count
MOST_DAYS = 7         # days whose first event is given
# What gives these lines their structure: a record's own words (a title, a sender's name at full) are written
# without them, so no record can pass for another entry, a count or a "Then:" of code's (DR-383).
_IN_A_TITLE = str.maketrans({'"': "'", ";": ","})
_IN_A_SENDER = str.maketrans({c: " " for c in '(),;:"'})


def _title(words_: str) -> str:
    return words_.translate(_IN_A_TITLE)


def _sender(label: str) -> str:
    return " ".join(label.translate(_IN_A_SENDER).split())

def _shown_name(directory: Directory, address: str, fallback: str | None = None) -> str:
    person = directory.get(address)
    name = (fallback or "").strip() or (person.shown_name if person else "")
    return full_text(one_line(name))[0]


def _named(directory: Directory, address: str | None, fallback: str | None = None) -> str:
    """A person at full: name and address (credentials out of the name too, PDA-16)."""
    if not address:
        return "someone"
    name = _shown_name(directory, address, fallback)
    return f"{name} <{address}>" if name and name != address else address


def _people(addresses: list[str], label, most: int = 5) -> str:
    """The first `most` people of a list, labelled, and how many more: only those shown are
    labelled, so no placeholder is given for someone the result does not show."""
    seen = list(dict.fromkeys((a or "").strip().lower() for a in addresses if a))
    more = len(seen) - most
    return ", ".join(dict.fromkeys(label(a) for a in seen[:most])) + (f" and {more} more" if more > 0 else "")


class Lines:
    """Lays one page out at basics or full for one session: each record's fields (`fields`), in
    the order a reader meets them (placeholders are given in that order), then its line (`line`)."""

    def __init__(self, level: str, directory: Directory, scrubber: Scrubber | None, zone, today: dt.date):
        self.level, self.directory, self.scrub, self.zone, self.today = level, directory, scrubber, zone, today
        self.removed = 0
        self.shown: list[tuple[str, str, bool]] = []      # at full: whom the page gave in clear
        self.stated: list[int] = []                       # the numbers these fields wrote themselves (Laid.stated)
        self.period = None                                # the read's period, where `lay` gives it (first_events)
        self.after = None                                 # the one day the question names, where the read holds it

    def people(self, addresses: list[str], most: int = 5) -> str:
        """`_people` with this page's labels, keeping how many more it says there are (Laid.stated)."""
        more = len(dict.fromkeys((a or "").strip().lower() for a in addresses if a)) - most
        if more > 0:
            self.stated.append(more)
        return _people(addresses, self.who, most)

    def words(self, value: str | None) -> str:
        """A record's free text at the level: below full, never read against the store, whoever
        wrote it (`Scrubber.words`, DR-96)."""
        if self.level == "full":
            text, n = full_text(one_line(value))
            self.removed += n
            return text
        return self.scrub.words(one_line(value))

    def who(self, address: str | None, name: str | None = None) -> str:
        if self.level != "full":
            return self.scrub.who(address, name)
        if address:
            person = self.directory.get(address)
            self.shown.append((address.strip().lower(), _shown_name(self.directory, address, name),
                               bool(person and person.is_self)))
        return _named(self.directory, address, name)

    def mail(self, r: dict) -> dict:
        f = {}
        # a thread's size only where the record carries one: at full alone (`records.at_level`, DR-104)
        size = r.get("thread_size") or 1
        thread = f" ({size} in the thread)" if size > 1 else ""
        if size > 1:
            self.stated.append(size)
        if self.level == "full":
            f["from"] = self.who(r["from_address"], r["from_name"])
            f["to"] = self.people(r["to_addresses"], 10) or "nobody"
            if r["cc_addresses"]:
                f["cc"] = self.people(r["cc_addresses"], 10)
        elif r["direction"] == "in":
            f["who"] = self.who(r["from_address"], r["from_name"])
        elif self.directory.own_mail(r):
            f["who"] = "the user to " + (self.people(r["to_addresses"], 3) or "nobody")
        else:
            # an `out` row that is not the sent folder's own copy: its recipients are its writer's to
            # name, so they are counted, never placed (DR-86)
            count = len(dict.fromkeys(a.strip().lower() for a in r["to_addresses"] or [] if a))
            self.stated.append(count)
            f["who"] = f"{self.who(r['from_address'], r['from_name'])} to {count} other" + ("s" if count != 1 else "")
        f["when"] = periods.moment(r["sent_at"], self.zone)
        f["subject"] = self.words(r["subject"])
        f["state"] = (("replied" if r["answered"] else "no reply yet") if r["direction"] == "in" else "sent") + thread
        if self.level == "full" and r.get("body"):
            # the message's text at full alone, as an event's description: on one line, credentials removed
            # (DR-390). Below full a row carries no body (`records.at_level`), and no layout reads one.
            f["text"] = self.words(r["body"])
        return f

    def calendar(self, r: dict) -> dict:
        f = {}
        if r["all_day"]:
            last = (r["end"] or r["start"]).date() - dt.timedelta(days=1)
            f["when"] = periods.day(r["start"].date(), None) + (
                f" to {periods.day(last, None)}" if last > r["start"].date() else "") + " (all day)"
        else:
            f["when"] = periods.moment(r["start"], self.zone) + (
                f"-{r['end'].astimezone(self.zone):%H:%M}" if r["end"] else "")
        people = [a for a in [r["organizer"], *r["attendees"]] if a]
        outsider = not self.directory.own_event(r)
        f["summary"] = self.words(r["summary"])
        if r["moved"]:
            f["moved"] = "moved"
        if r["location"]:
            f["location"] = self.words(r["location"])
        others = [a for a in people if not (self.directory.get(a) and self.directory.get(a).is_self)]
        if self.level == "full":
            if r["organizer"]:
                f["organiser"] = self.who(r["organizer"])
            if r["attendees"]:
                f["attendees"] = self.people(r["attendees"], 20)
            if r["description"]:
                f["description"] = self.words(r["description"])
        elif others and outsider:
            # an invite's people are the outsider's to write (any address, any number): counted,
            # never placed, so none of them is a placeholder the caller met elsewhere (DR-75)
            count = len(dict.fromkeys(a.strip().lower() for a in others))
            self.stated.append(count)
            f["with"] = f"{count} other" + ("s" if count != 1 else "")
        elif others:
            f["with"] = self.people(others)
        return f

    def errand(self, r: dict) -> dict:
        f = {"title": self.words(r["title"])}
        if r["due_on"] is None:
            f["due"] = "no date"
        else:
            f["due"] = f"due {periods.day(r['due_on'], None)}"
            if r["state"] == "open" and r["due_on"] == self.today:
                f["due"] += " (today)"
            elif overdue(r, self.today):
                f["due"] += " (overdue)"
        f["state"] = {"open": "open", "dropped": "dropped"}.get(r["state"])
        if r["state"] == "done":
            f["state"] = "done" + (f" on {periods.day(r['done_at'], self.zone)}" if r["done_at"] else "")
        if self.level == "full" and r["notes"]:
            f["notes"] = self.words(r["notes"])
        return f

    def _sender(self, address: str | None) -> tuple:
        """Who a sender is as a line shows them: a person (all of their addresses), an organisation (all of its
        domain's), the user, or no one known. Two addresses shown under one label count together."""
        if not address:
            return ("none",)
        person = self.directory.person_for(address)
        if person.is_self:
            return ("self",)
        return ("organisation", person.key.split("@", 1)[-1]) if person.is_org else ("person", person.key)

    def wrote_most(self, records: list[dict]) -> list[str]:
        """Who wrote most, over all of the result's received messages (DR-383): the senders with the most, a tie
        shown as a tie, then those with the next count. Each is labelled as this level's own lines label a
        sender (`who`), and only those the line shows are labelled. No line when nothing was received."""
        counted, first = Counter(), {}
        for r in records:
            if r["direction"] == "in":
                key = self._sender(r["from_address"])
                counted[key] += 1
                first.setdefault(key, r)
        if not counted:
            return []
        sizes = sorted(set(counted.values()), reverse=True)

        def those(size: int, most: int) -> str:
            keys = [k for k in counted if counted[k] == size]
            more = len(keys) - most
            if more > 0:
                self.stated.append(more)
            labels = [_sender(self.who(first[k]["from_address"], first[k]["from_name"])) for k in keys[:most]]
            return ", ".join(labels) + (f" and {more} more" if more > 0 else "")

        top = [k for k in counted if counted[k] == sizes[0]]
        # the numbers code worked out for the line (`Laid.stated`): an answer may say them; the line's own text
        # is never read for numbers, since a sender's name is a record's words (ask.given_numbers)
        self.stated += [sizes[0], *sizes[1:2], *([len(top)] if sizes[0] == 1 and len(top) > 1 else [])]
        if len(top) == 1:
            line = f"Wrote most: {those(sizes[0], MOST_TOP)} ({sizes[0]} messages)."
        elif sizes[0] == 1:
            # everyone wrote once: no one is named for it, and no placeholder is given for it
            return [f"Wrote most: a tie of all {len(top)} senders (1 messages each)."]
        else:
            line = f"Wrote most: a tie of {those(sizes[0], MOST_TOP)} ({sizes[0]} messages each)."
        if len(sizes) > 1:
            line += f" Then: {those(sizes[1], MOST_THEN)} ({sizes[1]})."
        return [line]

    def first_events(self, records: list[dict]) -> list[str]:
        """Each day's first event, over all of the result's events in the order a page lists them (DR-383): the
        day and time it begins and its title as this level's own lines show them, for the first `MOST_DAYS`
        days with events. What "the next event after a day" needs, so no model picks it from a page."""
        days: dict[dt.date, list[dict]] = {}
        for r in records:
            day = r["start"].date() if r["all_day"] else r["start"].astimezone(self.zone).date()
            days.setdefault(day, []).append(r)
        if not days:
            return []
        # the titles' credentials and contact details are counted and held where the records' own lines give
        # them, never a second time here
        kept = (self.removed, self.scrub and (self.scrub.removed, self.scrub.contacts, len(self.scrub.held)))

        firsts: dict[dt.date, str] = {}

        def first_of(day: dt.date) -> str:
            if day in firsts:             # written once: its count of others is stated once, its title read once
                return firsts[day]
            r = days[day][0]
            same = sum(1 for other in days[day][1:] if other["all_day"] == r["all_day"] and other["start"] == r["start"])
            if same:
                self.stated.append(same)
            when = f"{periods.day(day, None)} (all day)" if r["all_day"] else periods.moment(r["start"], self.zone)
            firsts[day] = f'{when} "{_title(self.words(r["summary"]))}"' + (f" and {same} more" if same else "")
            return firsts[day]

        parts = [first_of(day) for day in sorted(days)[:MOST_DAYS]]
        # a read of more than one day: the first event after a day, said outright (DR-386). The day is the one
        # the question names where it names exactly one and the read holds it and days past it (`after`, from
        # gateway/asked.py: "what comes next after 13 October" read as the month); otherwise the read's first
        # day, which is the day asked only where the model began its read there (the profiles say so)
        after = []
        if self.period is not None and self.period.last > self.period.first:
            since = self.after if self.after and self.period.first <= self.after < self.period.last else self.period.first
            later = [day for day in sorted(days) if day > since]
            if later:
                after = [f"The first event after {periods.day(since, None)}: {first_of(later[0])}."]
        self.removed = kept[0]
        if self.scrub:
            self.scrub.removed, self.scrub.contacts = kept[1][0], kept[1][1]
            del self.scrub.held[kept[1][2]:]
        more = len(days) - MOST_DAYS
        if more > 0:
            self.stated.append(more)
        return ["The first event of each day: " + "; ".join(parts)
                + (f"; and {more} more days" if more > 0 else "") + ".", *after]

    def detail(self, domain: str, records: list[dict]) -> list[str]:
        return {"mail": self.wrote_most, "calendar": self.first_events}.get(domain, lambda _: [])(records)

    def fields(self, domain: str, r: dict) -> dict:
        return {"mail": self.mail, "calendar": self.calendar, "errands": self.errand}[domain](r)

    @staticmethod
    def line(domain: str, f: dict) -> str:
        if domain == "mail":
            if "who" in f:
                return f'{f["who"]} - {f["when"]} - "{f["subject"]}" - {f["state"]}'
            parts = [f"From: {f['from']}", f"To: {f['to']}"] + ([f"Cc: {f['cc']}"] if "cc" in f else [])
            line = " - ".join(parts + [f["when"], f'"{f["subject"]}"', f["state"]])
            if "text" in f:
                line += f' - text: "{f["text"]}"'
            return line
        if domain == "calendar":
            line = f'{f["when"]} - "{f["summary"]}"' + (" (moved)" if "moved" in f else "")
            if "location" in f:
                line += f" at {f['location']}"
            if "organiser" in f:
                line += f" - organiser: {f['organiser']}"
            if "attendees" in f:
                line += f" - attendees: {f['attendees']}"
            if "description" in f:
                line += f' - description: "{f["description"]}"'
            if "with" in f:
                line += f" - with {f['with']}"
            return line
        line = f'"{f["title"]}" - {f["due"]} - {f["state"]}'
        if "notes" in f:
            line += f' - notes: "{f["notes"]}"'
        return line


def lay(domain: str, level: str, records: list[dict], page: int, *, period, zone, today: dt.date,
        directory: Directory, scrubber: Scrubber, late_in_all: int | None = None,
        after: dt.date | None = None) -> Laid:
    """The body of a result: the records of a page at a level (records already chosen), each as the
    level reads it (`records.at_level`: below full a message has no thread and "replied" is the
    server's flag alone, DR-104). At basics and full the result begins with the summary's lines for all of
    the records (`counts`, GF6), then, for mail at full, the terms line: `Laid.head`, which the result places
    before the page's records (`core._text`); `lines` are the page's records alone, as before G2."""
    found, records = records, at_level(domain, level, records)
    if domain == "calendar":
        records = in_day_order(records, zone)      # an all-day event at its date's start (DR-127)
    if level == "summary":
        laid = _summary(domain, records, period, zone, today, late_in_all)
        laid.counts = list(laid.lines)
        return laid
    chosen, first, pages = paged(records, page)
    lines = Lines(level, directory, scrubber, zone, today)
    lines.period, lines.after = period, after
    summed = counts(domain, found, period=period, zone=zone, today=today, late_in_all=late_in_all, level=level)
    # before the page's own lines, as the result shows it (`head` comes first): placeholders are given in the
    # order a reader meets them, so a new session's first is A and the rest follow in reading order (PDA-26)
    detail = lines.detail(domain, records)
    body, stated = [], []
    for i, r in enumerate(chosen):
        if scrubber is not None:
            scrubber.record = first + i
        body.append(f"{first + i}. {lines.line(domain, lines.fields(domain, r))}")
    head = summed + detail + ([terms.full_line()] if domain == "mail" and level == "full" else [])
    placed = {}
    if domain == "mail" and level == "full" and detail:
        # who wrote most, once more as basics lays it (DR-386): placeholders alone, each a mark until a worded
        # answer gives it its own session's letter; nothing of it enters this result or this session
        deferred = Deferred()
        again = Lines("basics", directory, Scrubber(directory, deferred), zone, today).wrote_most(records)
        placed = {"lines": again, "refs": [list(ref) for ref in deferred.refs]}
    if body and pages > 1:
        more = f" Ask for page {page + 1} for more." if page < pages else ""
        body.append(f"Page {page} of {pages} ({len(records)} records).{more}")
        stated.append(len(records))
    elif not body and records:
        body.append(f"Page {page} is past the last ({pages} pages, {len(records)} records).")
        stated.append(len(records))
    return Laid(body, records=len(chosen), total=len(records),
                removed=lines.removed + (scrubber.removed if scrubber else 0),
                contacts=scrubber.contacts if scrubber else 0, shown=lines.shown,
                given=list(scrubber.given) if scrubber else [], counts=list(summed), head=head,
                stated=lines.stated + stated, detail=detail, placed=placed)


def beyond(domain: str, given: str, asked: str, records: list[dict], page: int, *, zone, today: dt.date,
           directory: Directory, session: Session) -> tuple[list[dict], list[tuple[str, str]]]:
    """What a ticket holds for a request beyond the level given (PDA-29, PDA-35), and the
    (kind, key) each of its marks stands for. From summary: each record of the page as its line at
    the level asked, laid out on a `Deferred` session, so its people and places are marks the
    caller was never shown, given placeholders only when the detail is released (`release`).
    From basics to full: for each record only the fields full adds or shows otherwise (names,
    addresses, notes, descriptions), never the rest of the page again; nothing is laid out on the
    session itself. Credentials stay removed (PDA-16)."""
    if domain == "calendar":
        records = in_day_order(records, zone)      # as `lay` pages them (DR-127)
    chosen, first, _ = paged(records, page)
    out = []
    if given == "summary":
        deferred = Deferred()
        lines = Lines(asked, directory, Scrubber(directory, deferred), zone, today)
        for i, r in enumerate(at_level(domain, asked, chosen)):
            out.append({"record": first + i, "line": lines.line(domain, lines.fields(domain, r))})
        return out, list(deferred.refs)
    shown = Lines(given, directory, Scrubber(directory, session.fork()), zone, today)   # thrown away
    more = Lines(asked, directory, None, zone, today)
    for i, (r, r_asked) in enumerate(zip(at_level(domain, given, chosen), at_level(domain, asked, chosen))):
        was, now = shown.fields(domain, r), more.fields(domain, r_asked)
        # A line's own `when` and `state` are the page, never what full adds (since DR-104 below full has
        # no thread and "replied" is the server's flag alone, so `state` may read otherwise at full: still
        # not held).
        added = {k: v for k, v in now.items() if k not in ("when", "state") and was.get(k) != v}
        if added:
            out.append({"record": first + i, "fields": added})
    return out, []


def release(held: dict, session: Session) -> dict:
    """A ticket's detail as it leaves once the user released it (`get_answer`): the marks of a level
    ticket from summary become the session's own placeholders, given now in order of appearance; a
    contact ticket's labels are given again in the collecting session (the same as shown, when that
    is the session that asked; in another session of the caller, that session's own letters, never
    the asking session's); every other detail leaves as it was held."""
    if held.get("kind") == "contacts":
        return held | {"contacts": [_relabel(c, session) for c in held.get("contacts") or []]}
    refs = [tuple(r) for r in held.get("refs") or []]
    if held.get("kind") != "level" or not refs:
        return held
    records = [{**r, "line": fill(r["line"], refs, session)} if "line" in r else r for r in held["records"]]
    return {k: v for k, v in held.items() if k != "refs"} | {"records": records}


def _relabel(item: dict, session: Session) -> dict:
    """A held contact detail's placeholder as the collecting session labels it (a detail held
    before labels were kept in tickets keeps the one it was held with)."""
    if "label" not in item:
        return item
    of = item.get("of")
    owner = session.placeholder(*of) if isinstance(of, list) and len(of) == 2 else of
    placeholder = f"[{item['label']} of {owner}]" if owner else f"[{item['label']}]"
    return {"record": item.get("record"), "placeholder": placeholder, "value": item["value"]}
