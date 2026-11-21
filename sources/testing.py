"""Made-up records planted into the tests' store, as the sources would have read them, and gold built again over
them (G1): for the gateway's tests, which plant a message or an event to see how the gateway reads it, and read
gold alone (a test holds that `gateway/` names no layer below gold). The tests' demo database alone; never a
store with anyone's data. The columns are the layers' own (silver.mail's, bronze.calendar_events'); every value is
a bound parameter."""

from __future__ import annotations

import datetime as dt

from sources import gold
from sources.calendar_ics import ics
from sources.mail_imap import patterns
from sources.people import Own


def _insert(conn, table: str, allowed: tuple[str, ...], row: dict) -> None:
    columns = [c for c in row if c in allowed]
    if len(columns) != len(row):
        raise ValueError(f"{table} has no column {sorted(set(row) - set(allowed))}")
    conn.execute(f"insert into {table} ({', '.join(columns)}) values ({', '.join('%s' for _ in columns)})",  # nosec B608  # the table is one of two constants and every column is checked against that table's own list; every value is a bound parameter
                 [row[c] for c in columns])


def plant(conn, *, own: Own, timezone: str, reference: dt.date, mail=(), events=()) -> None:
    """Add `mail` (silver.mail rows) and `events` (bronze.calendar_events rows), then build gold again."""
    for row in mail:
        _insert(conn, "silver.mail", patterns.SILVER, row)
    for row in events:
        _insert(conn, "bronze.calendar_events", ics.COLUMNS, row)
    gold.rebuild(conn, own, timezone, reference)


def plant_errand(conn, title: str, notes: str | None = None, due_on: str | dt.date | None = None) -> int:
    """An errand as the page would have written it (the made-up life's `demo` source), which the gateway reads through
    the view `gold.errands` at once; its id."""
    return conn.execute("insert into errands.errands (title, notes, due_on, source) values (%s, %s, %s, 'demo') "
                        "returning errand_id", (title, notes, due_on)).fetchone()[0]


def unplant_errands(conn, ids) -> None:
    """Take planted errands away (by their ids)."""
    conn.execute("delete from errands.errands where errand_id = any(%s)", (list(ids),))


def unplant(conn, *, own: Own, timezone: str, reference: dt.date, account: str | None = None,
            calendar: str | None = None) -> None:
    """Take a planted account's messages and a planted calendar's events away, then build gold again."""
    if account is not None:
        conn.execute("delete from silver.mail where account = %s", (account,))
    if calendar is not None:
        conn.execute("delete from bronze.calendar_events where calendar = %s", (calendar,))
    gold.rebuild(conn, own, timezone, reference)
