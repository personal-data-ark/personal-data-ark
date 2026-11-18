"""The store's tables as `gateway.records` reads them, in memory and without Docker: the quality life
rendered and imported as the demo loads it (bronze mail and calendar rows, silver mail, errands), and a
connection whose `execute` answers the selects `records.mail`, `records.calendar`, `records.errands`
and `records.directory` make, by the table each names. So a test calls the gateway's own functions,
and follows them when they change, rather than copying their calls."""

from __future__ import annotations

import datetime as dt
from collections import Counter

from demo import files as demo_files
from sources.mail_imap import patterns

TABLES = ("silver.mail", "bronze.mail_messages", "bronze.calendar_events", "errands.errands")


class _Column:
    def __init__(self, name: str):
        self.name = name


class _Cursor:
    def __init__(self, rows: list[dict]):
        names = list(dict.fromkeys(k for r in rows for k in r))
        self.description = [_Column(n) for n in names]
        self._rows = [tuple(r.get(n) for n in names) for r in rows]

    def fetchall(self) -> list[tuple]:
        return list(self._rows)


class Store:
    """One made life's tables. Each select returns every column of the table it names (the gateway
    reads its own by name), filtered as the gateway's `where` asks: mail by `sent_at`, errands by
    `due_on`."""

    def __init__(self, made):
        loaded = dt.datetime.combine(made.anchor, dt.time(), dt.timezone.utc)
        files = demo_files.render(made)
        bronze = demo_files.mail_rows(made, files, loaded)
        silver = patterns.silver_rows([dict(r) for r in bronze], {made.account: {"Sent"}}, {})
        sizes = Counter(r["thread_key"] for r in silver)
        for r in silver:
            r["thread_size"] = sizes[r["thread_key"]]
        events = demo_files.event_rows(made, demo_files.calendar_bytes(made)[1], loaded)
        for e in events:
            e.setdefault("exdates", None)
        errands = [{"errand_id": i, **r} for i, r in enumerate(demo_files.errand_rows(made), start=1)]
        self.tables = {"silver.mail": silver, "bronze.mail_messages": bronze,
                       "bronze.calendar_events": events, "errands.errands": errands}

    def execute(self, sql: str, params=()):
        table = next(t for t in TABLES if f"from {t}" in sql)
        rows = self.tables[table]
        if params and table == "silver.mail":
            rows = [r for r in rows if params[0] <= r["sent_at"] < params[1]]
        elif params and table == "errands.errands":
            rows = [r for r in rows if r["due_on"] is not None and params[0] <= r["due_on"] <= params[1]]
        return _Cursor(rows)
