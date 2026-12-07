"""G2, counts and freshness (docs/designs/gold-first.md: GF6, GF8; DR-258, DR-259, DR-262):

- a basics or full result begins with the summary's lines for the same records (the period's, and the person's
  where one is given), worked out exactly as summary works them out: the counts block equals a summary result's
  lines for the same request, at every level, in every domain (without Docker: the gateway's own reads and layouts
  over the stand-in store's gold; with Docker: through the gateway itself);
- the counts use summary's definitions at every level: at full a message's own "replied" is its thread's (DR-98),
  but the counts' "no reply yet" is the account's flag alone (DR-104), and the terms line says which is which;
- the counts hold no person and no words of a record: a count never reveals what the level withholds;
- every footer carries `data_as_of`: the oldest last good run of the domain's sources for mail and the calendar,
  `none` when one never ran well, the time given for errands and for a result that gives no records."""

from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo

import pytest

from demo import life
from gateway import core, records, words
from gateway.layouts import SUMMARY, counts, lay
from gateway.periods import Period
from gateway.placeholders import Session
from gateway.scrub import Own, Scrubber
from quality.tests.stand_in_store import Store
from store.catalog import terms

ZONE = ZoneInfo("Etc/GMT+7")
KEY = bytes(32)
NOW = dt.datetime(2026, 10, 5, 16, 0, tzinfo=dt.timezone.utc)
LIVES = [(7, dt.date(2026, 10, 5)), (3, dt.date(2026, 3, 30))]
PERSON = re.compile(r"\b(?:Person|Organisation|Place) [A-Z]{1,3}\b")


def _periods(anchor: dt.date) -> list[Period]:
    week = anchor - dt.timedelta(days=anchor.weekday())
    return [Period(anchor, anchor, "today"), Period(week, week + dt.timedelta(days=6), "the week"),
            Period(anchor - dt.timedelta(days=30), anchor, "a month"),
            Period(anchor - dt.timedelta(days=70), anchor + dt.timedelta(days=35), "the life (by week)")]


def _found(store, domain: str, period: Period | None) -> list[dict]:
    return (records.mail(store, period, ZONE, KEY) if domain == "mail" else
            records.calendar(store, period, ZONE, KEY) if domain == "calendar" else
            records.errands(store, period, KEY))


def _laid(store, domain, level, found, period, today, page=1):
    directory = records.directory(store, own=Own(every_calendar=True))
    return lay(domain, level, found, page, period=period, zone=ZONE, today=today, directory=directory,
               scrubber=Scrubber(directory, Session()))


def _as_summary(counts: list[str]) -> list[str]:
    """A result's counts without the two lines mail has above summary alone (DR-386: the days of received mail
    and the day with the most; gateway/tests/test_labelled_figures.py): what is left is summary's lines."""
    return [line for line in counts if not line.startswith(("Received by ", "The day with the most received: "))]


@pytest.mark.parametrize("seed,anchor", LIVES)
def test_the_counts_block_equals_the_summary_for_the_same_request(seed, anchor):
    """GF6: for every domain and period of two made-up lives, a basics and a full result's counts are a summary
    result's lines for the same records, line for line (pages past the first too); mail at full adds the terms
    line after them, and nothing else is added, but for mail's days of received mail above summary (DR-386),
    which summary itself never gets."""
    store = Store(life.make_life(seed, anchor), own=Own(every_calendar=True))
    for domain in ("mail", "calendar", "errands"):
        for period in [*_periods(anchor), *([None] if domain == "errands" else [])]:
            found = _found(store, domain, period)
            summary = _laid(store, domain, "summary", found, period, anchor)
            assert summary.lines and summary.counts == summary.lines and summary.head == []
            for level in ("basics", "full"):
                for page in (1, 2):
                    laid = _laid(store, domain, level, found, period, anchor, page)
                    assert _as_summary(laid.counts) == summary.lines, (domain, level, getattr(period, "label", None))
                    assert domain == "mail" or laid.counts == summary.lines
                    assert not any(line.startswith("Received by ") for line in summary.lines)
                    extra = [terms.full_line()] if (domain, level) == ("mail", "full") else []
                    # then what the level adds to the counts (DR-383: gateway/tests/test_detail.py), then the terms
                    assert laid.head == laid.counts + laid.detail + extra
                    # the calendar's may be two: each day's first event, and the first after the first day (DR-386)
                    assert len(laid.detail) <= (2 if domain == "calendar" else 1)
                    assert domain != "errands" or not laid.detail
                    assert not any(line in laid.lines for line in summary.lines), "the page's records come after"


@pytest.mark.parametrize("level", ["basics", "full"])
def test_a_persons_counts_are_the_summary_of_that_persons_records(level):
    """GF6 with a person: the counts are summary's lines over exactly the records the person selects at the
    level (at basics, what the basics line shows), so they say nothing about records the result does not give."""
    anchor = dt.date(2026, 10, 5)
    store = Store(life.make_life(7, anchor), own=Own(every_calendar=True))
    period = _periods(anchor)[3]
    directory = records.directory(store, own=Own(every_calendar=True))
    found = _found(store, "mail", period)
    senders = sorted({r["from_address"].lower() for r in found if r["direction"] == "in" and r["from_address"]
                      and not directory.person_for(r["from_address"]).is_org
                      and not directory.person_for(r["from_address"]).is_self})
    assert senders
    for key in senders[:4]:
        chosen = records.involving("mail", found, key, directory, level)
        laid = _laid(store, "mail", level, chosen, period, anchor)
        assert _as_summary(laid.counts) == _laid(store, "mail", "summary", chosen, period, anchor).lines
        assert laid.counts[0].startswith(f"{len(chosen)} messages:")
        assert laid.total == len(chosen)


def test_at_full_the_counts_keep_the_accounts_flag_and_the_records_their_thread():
    """GF6, DR-98, DR-104: at full a message's own state is its thread's ("replied" where a reply the account
    proves is in the store), while the counts' "no reply yet" is the account's flag alone, as at every level; the
    terms line says which is which. Here every received message is answered by its thread and none by its flag."""
    anchor = dt.date(2026, 10, 5)
    store = Store(life.make_life(7, anchor), own=Own(every_calendar=True))
    period = _periods(anchor)[3]
    found = [dict(r, answered=True, answered_flag=False) for r in _found(store, "mail", period)]
    received = sum(1 for r in found if r["direction"] == "in")
    summary = _laid(store, "mail", "summary", found, period, anchor)
    assert f"{received} received messages have no reply yet." in summary.lines[1]
    for level in ("basics", "full"):
        laid = _laid(store, "mail", level, found, period, anchor)
        assert _as_summary(laid.counts) == summary.lines
    full = _laid(store, "mail", "full", found, period, anchor)
    assert any(line.endswith(" - replied") or " - replied (" in line for line in full.lines)
    assert full.head[-1] == terms.full_line() and full.head[-1].startswith("Terms: in the counts, \"no reply yet\"")
    basics = _laid(store, "mail", "basics", found, period, anchor)
    assert not any(" - replied" in line for line in basics.lines), "below full, the flag alone"


@pytest.mark.parametrize("domain", ["mail", "calendar", "errands"])
def test_the_counts_hold_no_person_and_no_words_of_a_record(domain):
    """The counts are summary-level lines at every level (PDA-13): no placeholder, no name, no address, no word of
    any record's text, whatever the level they come with (so they widen nothing)."""
    anchor = dt.date(2026, 10, 5)
    made = life.make_life(7, anchor)
    store = Store(made, own=Own(every_calendar=True))
    period = _periods(anchor)[3]
    found = _found(store, domain, period if domain != "errands" else None)
    words_of = set()
    # the counts' own fixed words (the catalog's terms: "by week (from Monday)"...) are not a record's
    fixed = {w for t in terms.load() for w in terms.key(t.term).split()} | {"week", "open", "have", "wrote"}
    for r in found:
        for k in ("subject", "summary", "location", "description", "title", "notes", "from_name", "from_address",
                  "organizer"):
            if r.get(k):
                words_of |= {w for w in re.findall(r"[A-Za-z@.]{4,}", r[k]) if w.lower() not in fixed}
    for level in ("basics", "full"):
        laid = _laid(store, domain, level, found, period if domain != "errands" else None, anchor)
        held = "\n".join(laid.counts)
        assert not PERSON.search(held) and "@" not in held and '"' not in held
        assert not [w for w in words_of if re.search(rf"(?<![A-Za-z]){re.escape(w)}(?![A-Za-z])", held)]


def _independent(store, domain: str, period: Period | None, today: dt.date) -> list[str]:
    """The counts' first lines worked out here from the planted gold rows themselves, not by any layout (G2's
    review, L3): mail by its sent day in the zone, errands by due date, the calendar's occurrences as read."""
    if domain == "mail":
        rows = [r for r in store.tables["gold.mail_messages"]
                if period is None or period.first <= r["sent_at"].astimezone(ZONE).date() <= period.last]
        received = [r for r in rows if r["direction"] == "in"]
        senders = {(r["from_address"] or "").lower() for r in received}     # no sender: one, together (L4)
        waiting = sum(1 for r in received if not r["answered_flag"])        # the account's flag alone (DR-104)
        return [f"{len(rows)} messages: {len(received)} received, {len(rows) - len(received)} sent.",
                f"{len(senders)} correspondents wrote; {waiting} received messages have no reply yet."]
    if domain == "errands":
        rows = [r for r in store.tables["gold.errands"] if period is None
                or (r["due_on"] is not None and period.first <= r["due_on"] <= period.last)]
        state = [r["state"] for r in rows]
        live = [r["due_on"] for r in rows if r["state"] == "open"]
        soon = today + dt.timedelta(days=7)
        return [f"{len(rows)} errands: {state.count('open')} open, {state.count('done')} done, "
                f"{state.count('dropped')} dropped.",
                f"Open: {sum(1 for d in live if d and d < today)} overdue, {live.count(today)} due today, "
                f"{sum(1 for d in live if d and today < d <= soon)} due in the next 7 days, "
                f"{sum(1 for d in live if d and d > soon)} due later, {live.count(None)} with no date."]
    rows = _found(store, "calendar", period)
    days = set()
    for r in rows:
        first = r["start"].date() if r["all_day"] else r["start"].astimezone(ZONE).date()
        days.add(max(first, period.first) if period else first)
    return [f"{len(rows)} events on {len(days)} days ({sum(1 for r in rows if r['all_day'])} all day)."]


@pytest.mark.parametrize("seed,anchor", LIVES)
def test_the_counts_equal_a_count_made_from_the_planted_records(seed, anchor):
    """G2's review, L3: the counts at every level are not only summary's own lines again, but what a count made
    here from the planted gold rows gives, for each domain and period."""
    store = Store(life.make_life(seed, anchor), own=Own(every_calendar=True))
    for domain in ("mail", "calendar", "errands"):
        for period in [*_periods(anchor), *([None] if domain == "errands" else [])]:
            expected = _independent(store, domain, period, anchor)
            found = _found(store, domain, period)
            for level in ("summary", "basics", "full"):
                laid = _laid(store, domain, level, found, period, anchor)
                assert laid.counts[:len(expected)] == expected, (domain, level, getattr(period, "label", None))
    assert any(r["direction"] == "in" for r in store.tables["gold.mail_messages"])


class _Conn(Store):
    """The stand-in store as `core.Gateway._details` reads it: gold's tables, and a commit that keeps nothing."""

    def commit(self):
        pass


def test_a_person_filter_through_the_gateway_gives_that_persons_counts():
    """G2's review, L3: a person filter driven through `core.Gateway._details` (no Docker): the result's counts
    are a count made here of exactly the records the placeholder's person is on, at basics."""
    from types import SimpleNamespace

    anchor = dt.date(2026, 10, 5)
    own = Own(every_calendar=True)
    store = _Conn(life.make_life(7, anchor), own=own)
    gateway = core.Gateway(core.Config(connect=None, today=anchor, zone=ZONE, clock=lambda: NOW, own=own,
                                       log=lambda conn, entry: None))
    contract = SimpleNamespace(levels={"mail": ("basics", "never")}, name="c@1", caller="c")
    session = Session()
    asked = {"domain": "mail", "purpose": "p", "period": "2026-07-27/2026-11-09"}

    def call(**more):
        return gateway._details(store, contract, session, dict(asked, **more), {"crossed": {}, "session_id": "s"},
                                NOW)

    first = call()
    shown = sorted({p for p in PERSON.findall(first.text) if p.startswith("Person ")})
    assert shown, "the first page names someone to filter by"
    found = records.mail(store, Period(dt.date(2026, 7, 27), dt.date(2026, 11, 9), "p"), ZONE, KEY)
    directory = records.directory(store, own=own)
    for placeholder in shown[:3]:
        result = call(person=placeholder)
        chosen = records.involving("mail", found, session.lookup(placeholder)[1], directory, "basics")
        received = [r for r in chosen if r["direction"] == "in"]
        lines = _block(result)
        assert lines[0] == f"{len(chosen)} messages: {len(received)} received, {len(chosen) - len(received)} sent."
        assert lines[1] == (f"{len({(r['from_address'] or '').lower() for r in received})} correspondents wrote; "
                            f"{sum(1 for r in received if not r['answered_flag'])} received messages have no reply "
                            "yet.")
        assert 0 < len(chosen) < len(found) and result.fields["data_as_of"] == "2026-10-05T00:00:00Z"


def test_counts_are_summarys_layout_over_the_records_as_summary_reads_them():
    """GF6 by construction: `counts` is summary's own layout over `at_level(..., "summary", ...)`, for each domain."""
    anchor = dt.date(2026, 10, 5)
    store = Store(life.make_life(7, anchor), own=Own(every_calendar=True))
    period = _periods(anchor)[2]
    for domain in SUMMARY:
        found = _found(store, domain, period)
        assert counts(domain, found, period=period, zone=ZONE, today=anchor) == \
            _laid(store, domain, "summary", found, period, anchor).lines


def test_a_basics_result_text_begins_with_the_counts_then_its_records():
    """The result's own text (`core._text`): the heading, the records' marker, the counts, then the records."""
    anchor = dt.date(2026, 10, 5)
    store = Store(life.make_life(7, anchor), own=Own(every_calendar=True))
    period = _periods(anchor)[1]
    found = _found(store, "mail", period)
    laid = _laid(store, "mail", "basics", found, period, anchor)
    text = core.Gateway._text(None, "mail", "basics", period, laid.lines, None, None, head=laid.head)
    lines = text.splitlines()
    start = lines.index(words.BEGIN) + 1
    assert lines[start:start + len(laid.counts)] == laid.counts
    assert lines[start + len(laid.counts):start + len(laid.head)] == laid.detail and len(laid.detail) == 1
    assert lines[start + len(laid.head)].startswith("1. ")
    empty = core.Gateway._text(None, "mail", "basics", period, [], None, None, head=["0 messages: 0 received, 0 sent."])
    assert empty.splitlines()[2:4] == ["0 messages: 0 received, 0 sent.", words.NO_RECORDS]


# --- data_as_of (GF8) -------------------------------------------------------------------------------------------


class _Runs:
    """`gold.source_runs` alone, as `records.data_as_of` reads it."""

    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params=()):
        assert "from gold.source_runs where kind = %s" in sql
        rows = [(r["last_good"],) for r in self.rows if r["kind"] == params[0]]
        return type("C", (), {"description": [type("D", (), {"name": "last_good"})], "fetchall": lambda s: rows})()


def test_data_as_of_is_the_oldest_last_good_run_of_the_domains_sources():
    """GF8: mail and the calendar, the oldest last good run of every source of that kind; `none` when one has never
    run well, or none has run; errands, the time given. The sources' names and failures never show."""
    t1 = dt.datetime(2026, 10, 5, 9, 30, 15, 123, tzinfo=dt.timezone.utc)
    t2 = dt.datetime(2026, 10, 5, 3, 0, tzinfo=ZONE)
    runs = _Runs([{"kind": "mail", "last_good": t1}, {"kind": "mail", "last_good": t2},
                  {"kind": "calendar", "last_good": t1}])
    assert records.data_as_of(runs, "mail", NOW) == "2026-10-05T09:30:15Z"
    assert records.data_as_of(runs, "calendar", NOW) == "2026-10-05T09:30:15Z"
    assert records.data_as_of(runs, "errands", NOW) == words.given_at(NOW) == "2026-10-05T16:00:00Z"
    assert records.data_as_of(_Runs([{"kind": "mail", "last_good": t1}, {"kind": "mail", "last_good": None}]),
                              "mail", NOW) == "none"
    assert records.data_as_of(_Runs([]), "calendar", NOW) == "none"
    store = Store(life.make_life(7, dt.date(2026, 10, 5)))
    assert records.data_as_of(store, "mail", NOW) == "2026-10-05T00:00:00Z"


def test_data_as_of_is_never_later_than_the_time_given():
    """G2's review, L5 (PDA-60): a run recorded ahead of the gateway's clock (a demo's anchor in the future, clock
    skew) reads as the time given, never later."""
    ahead = NOW + dt.timedelta(days=3)
    runs = _Runs([{"kind": "mail", "last_good": ahead}, {"kind": "calendar", "last_good": NOW + dt.timedelta(seconds=1)},
                  {"kind": "calendar", "last_good": ahead}])
    assert records.data_as_of(runs, "mail", NOW) == words.given_at(NOW)
    assert records.data_as_of(runs, "calendar", NOW) == words.given_at(NOW)
    store = Store(life.make_life(7, dt.date(2026, 10, 9)))       # the demo's anchor after the gateway's today
    assert records.data_as_of(store, "calendar", NOW) == "2026-10-05T16:00:00Z"


def test_an_answer_drawn_on_several_reads_is_as_of_the_oldest():
    assert records.oldest(["2026-10-05T09:00:00Z", "2026-10-04T23:59:59Z", "2026-10-05T16:00:00Z"]) == \
        "2026-10-04T23:59:59Z"
    assert records.oldest(["2026-10-05T09:00:00Z", "none"]) == "none"
    assert records.oldest([]) is None and records.oldest([None]) is None


def test_every_footer_carries_data_as_of_last():
    """§3.2: `data_as_of` after `given_at`, in every footer: given, or the time given where nothing is."""
    plain = words.parse_footer("x\n" + words.footer(status="refused", now=NOW, reason="no-purpose", contract="c@1"))
    assert list(plain)[-2:] == ["given_at", "data_as_of"] and plain["data_as_of"] == plain["given_at"]
    given = words.parse_footer("x\n" + words.footer(status="ok", now=NOW, contract="c@1", level="basics",
                                                    data_as_of="2026-10-05T00:00:00Z"))
    assert given["data_as_of"] == "2026-10-05T00:00:00Z"
    from pda import tools
    assert words.parse_footer(tools.unavailable(NOW))["data_as_of"] == "2026-10-05T16:00:00Z"


# --- through the gateway (Docker: the tests' store) ---------------------------------------------------------------

def _block(result) -> list[str]:
    lines = result.text.split("\n" + words.FOOTER_LINE + "\n")[0].splitlines()
    return lines[lines.index(words.BEGIN) + 1:lines.index(words.END)]


@pytest.mark.parametrize("domain", ["mail", "calendar", "errands"])
def test_through_the_gateway_basics_and_full_begin_with_the_summarys_counts(gateway, caller, domain):
    """GF6 through `get_details`: the same request at summary, basics and full; the basics and full blocks begin
    with the summary's block, line for line."""
    from gateway.tests.conftest import ALL, details
    name = caller(**{domain: ("full", "never")})
    period = {"period": ALL} if domain != "errands" else {}
    summary = details(gateway, name, domain=domain, level="summary", **period)
    assert summary.fields["level"] == "summary"
    head = _block(summary)
    for level in ("basics", "full"):
        result = details(gateway, name, domain=domain, level=level, **period)
        assert result.fields["level"] == level and _block(result)[:len(head)] == head
        assert _block(result)[len(head) + (1 if (domain, level) == ("mail", "full") else 0)].startswith("1. ")


def test_through_the_gateway_every_footer_carries_data_as_of(gateway, caller, life_store):
    """GF8 through `get_details`: mail and the calendar give the oldest last good run of their sources, errands
    and a refusal the time given."""
    from gateway.tests.conftest import ALL, details
    settings = life_store.settings
    good = dt.datetime(2026, 10, 5, 6, 0, tzinfo=dt.timezone.utc)
    with life_store.connect(settings.get("store.demo_database"), autocommit=True) as conn:
        kept = conn.execute("select kind, source, last_try, last_good, failed from gold.source_runs").fetchall()
        conn.execute("delete from gold.source_runs")
        conn.execute("insert into gold.source_runs (kind, source, last_try, last_good) values "
                     "('mail', 'demo', %s, %s), ('mail', 'second', %s, %s), ('calendar', 'demo', %s, null)",
                     (NOW, NOW, NOW, good, NOW))
    try:
        name = caller(mail=("basics", "ask"), calendar=("basics", "never"), errands=("basics", "ask"))
        assert details(gateway, name, domain="mail", period=ALL).fields["data_as_of"] == "2026-10-05T06:00:00Z"
        assert details(gateway, name, domain="calendar", period=ALL).fields["data_as_of"] == "none"
        live = details(gateway, name, domain="errands")
        assert live.fields["data_as_of"] == live.fields["given_at"]
        refused = details(gateway, name, domain="health")
        assert refused.fields["data_as_of"] == refused.fields["given_at"]
        assert words.parse_footer(refused.text)["data_as_of"] == refused.fields["given_at"]
    finally:
        # the rows as they were before (G2's review, L9): the next test reads the store's own runs again
        with life_store.connect(settings.get("store.demo_database"), autocommit=True) as conn:
            conn.execute("delete from gold.source_runs")
            for row in kept:
                conn.execute("insert into gold.source_runs (kind, source, last_try, last_good, failed) "
                             "values (%s, %s, %s, %s, %s)", tuple(row))
