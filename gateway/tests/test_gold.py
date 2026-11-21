"""G1, gold is what's read (docs/designs/gold-first.md: GF1, GF2, GF4, GF12; DR-240 to DR-245), without Docker:

- nothing in `gateway/` names a layer below gold (a static test: the gateway's code, its tests and its README);
- the gateway's reads over gold, built by the sources' own code (`sources.gold`, the stand-in store of the quality
  checks), give exactly what the gateway worked out from silver and bronze before: the calendar's occurrences for a
  period (the sources' recurrence rules, now run once at build for the window), and the people directory (now
  `gold.people`, built once by the sources where the gateway built it on every call);
- a period reaching past gold's calendar window is answered for the part inside, with one fixed line naming it.

The store's side (the grant, the schema, migrate, a real build) is in store/tests and sources/tests (Docker)."""

from __future__ import annotations

import datetime as dt
import re
import subprocess
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from demo import files as demo_files
from demo import life
from gateway import core, records, words
from gateway.periods import Period
from gateway.scrub import Directory, Own
from quality.tests.stand_in_store import Store
from sources import people
from sources.calendar_ics import pipeline
from sources.mail_imap import patterns

REPO = Path(__file__).resolve().parents[2]
ZONE = ZoneInfo("Etc/GMT+7")
KEY = bytes(32)
LIVES = [(7, dt.date(2026, 10, 5)), (11, dt.date(2026, 10, 5)), (3, dt.date(2026, 3, 30))]


# A schema-qualified name of a layer below gold, or of the page's errands schema (read through `gold.errands`), bare or
# quoted, with or without blanks around the dot; never `gold.errands`, a method called on a string, or a sentence's
# end. G1's review, L8. (The samples below spell the schemas through `{s}`, so this file passes its own test.)
BELOW_GOLD = re.compile(r'(?<![\w.])"?(?:bronze|silver|errands)"?\s*\.\s*"?[a-z_][a-z_0-9]*\b"?(?!\()')


@pytest.mark.parametrize("schema", ["bronze", "silver", "errands"])
def test_the_walls_pattern_catches_each_spelling(schema):
    for named in ('select * from {s}.mail', 'from "{s}"."mail"', '"{s}".calendar_events', 'from {s} . mail',
                  'insert into {s}.errands (title)', 'from {s} . "errands"', '{s}.x'):
        assert BELOW_GOLD.search(named.format(s=schema)), named
    for fine in ('from gold.{s}', '"{s}".split()', 'mail, calendar and {s}. The records', 'made.{s}', 'gold.mail'):
        assert not BELOW_GOLD.search(fine.format(s=schema)), fine


def test_nothing_in_the_gateway_names_bronze_or_silver():
    """GF1, GF4: the gateway reads gold alone. Every file of `gateway/` git knows (tracked or new), code, tests
    and README alike, is free of `bronze.`, `silver.` and `errands.` (a schema-qualified name of a layer below gold,
    or of the page's table, which the gateway reads as `gold.errands`), bare or quoted (`BELOW_GOLD`)."""
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "gateway"], cwd=REPO,
                            capture_output=True, text=True, check=True).stdout.split()
    assert "gateway/records.py" in listed and "gateway/scrub.py" in listed and "gateway/conformance.py" in listed
    below = BELOW_GOLD
    found = [f"{name}:{n}" for name in listed if Path(REPO / name).suffix in (".py", ".md", ".sql", ".txt", ".yaml")
             for n, line in enumerate((REPO / name).read_text(encoding="utf-8").splitlines(), start=1)
             if below.search(line)]
    assert found == []
    assert re.search(r"\bfrom gold\.mail_messages\b", (REPO / "gateway" / "records.py").read_text(encoding="utf-8"))


def _bronze_events(made):
    loaded = dt.datetime.combine(made.anchor, dt.time(), dt.timezone.utc)
    events = demo_files.event_rows(made, demo_files.calendar_bytes(made)[1], loaded)
    for e in events:
        e["exdates"] = list(e.get("exdates") or [])
    return events


def _periods(anchor: dt.date) -> list[Period]:
    days = [Period(anchor + dt.timedelta(days=n), anchor + dt.timedelta(days=n), f"d{n}") for n in range(-80, 45)]
    weeks = [Period(anchor + dt.timedelta(days=n), anchor + dt.timedelta(days=n + 6), f"w{n}") for n in range(-84, 42, 7)]
    return days + weeks + [Period(anchor - dt.timedelta(days=70), anchor + dt.timedelta(days=35), "the life")]


@pytest.mark.parametrize("seed,anchor", LIVES)
def test_the_calendar_read_from_gold_is_the_calendar_worked_out_from_bronze(seed, anchor):
    """GF2, GF12: for every day and week of the made-up life, `records.calendar` over gold's occurrences gives the
    occurrences the sources' rules give for that period straight from bronze (how the gateway read them before G1),
    the same records in the same order: start, end, all day, moved, the words and the people."""
    made = life.make_life(seed, anchor)
    store = Store(made, own=Own(every_calendar=True))
    events = _bronze_events(made)
    for period in _periods(anchor):
        start, end = period.bounds(ZONE)
        direct = pipeline.event_occurrences(events, start, end, [], ZONE)
        expected = sorted((e["calendar"], e["summary"], e["location"], b, f, a, bool(e["recurrence_id"]),
                           tuple(e["attendees"])) for e, b, f, a in direct)
        got = records.calendar(store, period, ZONE, KEY)
        assert sorted((r["calendar"], r["summary"], r["location"], r["start"], r["end"], r["all_day"], r["moved"],
                       tuple(r["attendees"])) for r in got) == expected, period.label
        side = people.side_of(store.tables["gold.mail_messages"], events, Own(every_calendar=True))
        assert sorted(r["own_event"] for r in got) == sorted(side.event(e) for e, _b, _f, _a in direct)


@pytest.mark.parametrize("seed,anchor", LIVES)
def test_the_directory_read_from_gold_is_the_one_built_from_the_rows(seed, anchor):
    """GF2, DR-241: `gold.people` (built by the sources) read back by `Directory.load` holds the people, their
    names, who is the user and who an organisation, the outsiders' names, the correspondents and the streets that
    the directory built straight from silver's and bronze's rows holds (how the gateway built it on every call)."""
    made = life.make_life(seed, anchor)
    own = Own(every_calendar=True)
    store = Store(made, own=own)
    loaded = dt.datetime.combine(made.anchor, dt.time(), dt.timezone.utc)
    bronze = demo_files.mail_rows(made, demo_files.render(made), loaded)
    silver = patterns.silver_rows([dict(r) for r in bronze], {made.account: {"Sent"}}, {})
    texts = [w for r in store.tables["gold.errands"] for w in (r["title"], r["notes"])]
    built = Directory.from_rows(mail=silver, headers=bronze, events=_bronze_events(made), texts=texts, own=own)
    read = records.directory(store, own=own)

    def shape(d: Directory):
        return ({k: (sorted(p.names), p.is_self, p.is_org) for k, p in d.people.items()}, list(d.people),
                d.correspondents, d.shadow, d.streets, d.selves, d.tokens, d.locals)
    assert shape(read) == shape(built)
    assert read.selves == {made.me.email}


# The directory each life gives by main's rules before G1 (`gateway.scrub.Directory.from_rows` at 38eea94, over silver
# and bronze built straight from the life), as a SHA-256 of its shape (`_canonical`) with its counts: people,
# correspondents, streets. Worked out once from that commit's own code; `gold.people` read back must give the same, so a
# rule that drifts in `sources.people` (which both sides of the test above share) is caught (G1's review, L8).
PRE_G1_DIRECTORY = {
    7: (30, 29, 0, "b2d82cd9bae1b771a566539513b25d5f3dd2787258373a7b0786fe86a2149790"),
    11: (31, 30, 0, "5260a30585f08c4f85c715f63021c9c94e32ebec326d0a756828bd35b8014685"),
    3: (31, 30, 0, "19603e6a14baa6a786d8f3d4005b4ec51b597d66ac5439e2dd4fc904ea4f427d"),
}


def _canonical(d: Directory) -> dict:
    return {"people": [[k, sorted(p.names), p.is_self, p.is_org] for k, p in d.people.items()],
            "correspondents": sorted(d.correspondents), "shadow": sorted(d.shadow), "streets": sorted(d.streets),
            "selves": sorted(d.selves), "tokens": sorted([k, sorted(v)] for k, v in d.tokens.items()),
            "locals": sorted(d.locals.items())}


@pytest.mark.parametrize("seed,anchor", LIVES)
def test_the_directory_read_from_gold_is_mains_directory_before_g1(seed, anchor):
    """L8: a fixed expectation, not the shared rules run twice: the directory `gold.people` gives for each made-up
    life is the one main's pre-G1 gateway built from the rows."""
    import hashlib
    import json

    own = Own(every_calendar=True)
    shape = _canonical(records.directory(Store(life.make_life(seed, anchor), own=own), own=own))
    digest = hashlib.sha256(json.dumps(shape, sort_keys=True, default=str, ensure_ascii=True).encode()).hexdigest()
    assert (len(shape["people"]), len(shape["correspondents"]), len(shape["streets"]), digest) == PRE_G1_DIRECTORY[seed]


# Which events are the user's own (DR-87), by main's pre-G1 gateway (`_made_by` at 38eea94) over each life's events
# that are not cancelled: (events, own, SHA-256 of the sorted ((uid, recurrence id), own) pairs). An invite organised
# by someone else (the dentist's, a colleague's) is not own, in the demo's calendar too. Worked out from that commit.
PRE_G1_OWN_EVENTS = {
    7: (31, 13, "fcd8fc27cd7d9092c0b12690514387497e2f3328832322845cb4e5ca0d62f3ad"),
    11: (31, 13, "eeeb3beab48e11489396df41080db523b80577f3d7636a65bd9afcf55d5045f8"),
    3: (31, 15, "6672eb3e9d6b5afa78e7d57cdf05b29832838995a78934ad697ceb9188c5e7d9"),
}


@pytest.mark.parametrize("seed,anchor", LIVES)
def test_own_event_in_gold_is_mains_rule_before_g1(seed, anchor):
    """The coordinator's Docker run: `own_event` on gold's occurrences is, event by event, what main's gateway decided
    per call before G1 (not every demo event: invites organised by others are not the user's)."""
    import hashlib

    occ = Store(life.make_life(seed, anchor), own=Own(every_calendar=True)).tables["gold.calendar_occurrences"]
    own = {(o["uid"], o["recurrence_id"] or ""): o["own_event"] for o in occ}
    digest = hashlib.sha256(repr(sorted(own.items())).encode()).hexdigest()
    assert (len(own), sum(own.values()), digest) == PRE_G1_OWN_EVENTS[seed]


def test_a_period_past_the_calendar_window_says_so_in_fixed_words():
    """GF12: inside the window, no line; reaching past either end, the one fixed line naming the window; before
    the sources' first build (no window), none."""
    window = (dt.date(2025, 8, 31), dt.date(2027, 11, 9))
    inside = Period(dt.date(2026, 10, 1), dt.date(2026, 10, 31), "October")
    assert core.window_line(window, inside) is None
    assert core.window_line(window, Period(window[0], window[1] - dt.timedelta(days=500), "edge")) is None
    line = "The calendar is kept from 2025-08-31 to 2027-11-09: this period is answered for its days inside those dates alone."
    for past in (Period(dt.date(2027, 11, 1), dt.date(2027, 11, 30), "late"),
                 Period(dt.date(2025, 8, 30), dt.date(2025, 9, 5), "early"),
                 Period(dt.date(2028, 1, 1), dt.date(2028, 1, 7), "beyond")):
        assert core.window_line(window, past) == line
    assert core.window_line(None, inside) is None
    assert words.CALENDAR_WINDOW.format(first="2025-08-31", last="2027-11-09") == line


def test_the_calendar_past_the_window_is_answered_for_the_part_inside():
    """GF12 through the read itself: a period half past the window gives the window's part alone."""
    made = life.make_life(7, dt.date(2026, 10, 5))
    store = Store(made, own=Own(every_calendar=True))
    first, last = records.calendar_window(store)
    assert (first, last) == (dt.date(2025, 8, 31), dt.date(2027, 11, 9))
    across = Period(last - dt.timedelta(days=6), last + dt.timedelta(days=7), "across the end")
    inside = Period(last - dt.timedelta(days=6), last, "the window's last week")
    assert records.calendar(store, across, ZONE, KEY) == records.calendar(store, inside, ZONE, KEY)
