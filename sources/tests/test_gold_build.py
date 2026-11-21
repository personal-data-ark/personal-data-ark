"""Gold's build, without the store (G1's review): the tables are emptied in the order the gateway reads them, so a
rebuild and a gateway call never deadlock (L4, DR-248); the occurrences are inserted in batches and a run keeps at
most so many, the rest counted and said (L7, DR-249)."""

from __future__ import annotations

import datetime as dt
import inspect
import re

from gateway import records
from gateway.scrub import Directory
from sources import gold, people
from sources.calendar_ics import pipeline

UTC = dt.timezone.utc


class _Cur:
    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, params=()):
        self.conn.statements.append(sql)

    def executemany(self, sql, rows):
        self.conn.batches.append((sql.split()[2], len(rows)))


class _Conn:
    """Enough of a connection for a rebuild: an empty store, every statement kept."""

    def __init__(self):
        self.statements, self.batches = [], []

    def execute(self, sql, params=()):
        self.statements.append(sql)
        return type("R", (), {"description": [], "fetchall": lambda _: []})()

    def cursor(self):
        return _Cur(self)


def _daily(calendar: str, uid: str, since: dt.datetime) -> dict:
    return {"calendar": calendar, "uid": uid, "recurrence_id": None, "summary": "Made-up stand-up", "location": None,
            "description": None, "organizer": None, "attendees": [], "starts_at": since,
            "ends_at": since + dt.timedelta(minutes=15), "all_day": False, "rrule": "FREQ=DAILY", "status": None,
            "start_tzid": None, "exdates": [], "sha256": "0" * 64}


def test_a_rebuild_empties_its_tables_in_one_statement_in_the_gateways_read_order():
    """L4: one TRUNCATE per rebuild, its tables in `gold.LOCK_ORDER`, which is the order the gateway first reads them
    in (`Directory.load`: people, then messages, then occurrences; `records`: the window after the occurrences)."""
    conn = _Conn()
    gold.rebuild(conn, people.Own(), "UTC", dt.date(2026, 10, 5))
    truncates = [s for s in conn.statements if s.lower().startswith("truncate")]
    assert truncates == ["truncate gold.people, gold.mail_messages",
                         "truncate gold.calendar_occurrences, gold.calendar_window"]
    load = inspect.getsource(Directory.load)
    read = [m.group(0) for m in re.finditer(r"gold\.(people|mail_messages|calendar_occurrences)\b", load)]
    assert list(dict.fromkeys(read)) == list(gold.LOCK_ORDER[:3])
    source = inspect.getsource(records)
    assert source.index("from gold.calendar_occurrences") < source.index("from gold.calendar_window")


def test_the_occurrences_go_in_batches_and_a_run_keeps_at_most_its_cap(monkeypatch):
    """L7: rows are made one at a time and inserted `BATCH` at a time; past `MOST_OCCURRENCES`, the rest are left
    out, counted in one warning, and their calendar marked failed (the runner then records it so)."""
    monkeypatch.setattr(gold, "BATCH", 4)
    monkeypatch.setattr(gold, "MOST_OCCURRENCES", 10)
    since = dt.datetime(2026, 1, 1, 9, tzinfo=UTC)
    events = [_daily("a", "one", since), _daily("b", "two", since)]
    monkeypatch.setattr(gold, "_events", lambda conn: events)
    conn = _Conn()
    out = gold.rebuild_calendar(conn, people.Own(), "UTC", dt.date(2026, 10, 5), days_back=3, days_ahead=3)
    assert out["gold.calendar_occurrences"] == 10, "7 days of the first, 3 of the second"
    assert [n for table, n in conn.batches if table == "gold.calendar_occurrences"] == [4, 4, 2]
    assert out["failed"] == ["b"] and out["warnings"] == ["4 occurrences past the run's cap of 10 were left out"]
    rows = gold.occurrence_rows(events, people.side_of([], events), "UTC", since, since + dt.timedelta(days=2), [],
                                set())
    assert not isinstance(rows, list), "made one at a time"
    assert len(list(rows)) == 4


def test_the_cap_holds_whatever_a_feed_holds():
    """L7: a feed of many daily series over a wide window keeps the cap, never more, and says how many it left."""
    since = dt.datetime(2025, 1, 1, 9, tzinfo=UTC)
    events = [_daily("feed", f"u{n}", since) for n in range(50)]
    warnings, failed = [], set()
    found = pipeline.event_occurrences(events, since, since + dt.timedelta(days=100), warnings, None, failed, most=1234)
    assert len(found) == 1234 and failed == {"feed"}
    assert warnings == [f"{50 * 100 - 1234} occurrences past the run's cap of 1234 were left out"]
    assert pipeline.event_occurrences(events, since, since + dt.timedelta(days=100), [], None, set()) != found
