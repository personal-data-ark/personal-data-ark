"""The store's gold as `gateway.records` reads it, in memory and without Docker: the quality life rendered and
imported as the demo loads it (bronze mail and calendar rows, silver mail, errands), gold built from those by the
sources' own code (`sources.gold`, as a run builds it: G1), and a connection whose `execute` answers the selects
`records.mail`, `records.calendar`, `records.calendar_window`, `records.errands`, `records.directory` and
`records.data_as_of` make, by the table each names (the sources' runs: one good run of each, at the life's load,
G2). So a test calls the gateway's own functions, and follows them when they change, rather than
copying their calls."""

from __future__ import annotations

import datetime as dt
import re

from demo import files as demo_files
from demo import life as demo_life
from sources import gold, people
from sources.mail_imap import patterns

TABLES = ("gold.mail_messages", "gold.calendar_occurrences", "gold.calendar_window", "gold.people", "gold.errands",
          "gold.source_runs")


class _Column:
    def __init__(self, name: str):
        self.name = name


class _Cursor:
    def __init__(self, rows: list[dict], names: list[str] | None = None):
        names = names or list(dict.fromkeys(k for r in rows for k in r))
        self.description = [_Column(n) for n in names]
        self._rows = [tuple(r.get(n) for n in names) for r in rows]

    def fetchall(self) -> list[tuple]:
        return list(self._rows)


class Store:
    """One made life's gold. Each select returns every column of the table it names (the gateway reads its own
    by name), filtered as the gateway's `where` asks: mail by `sent_at`, the occurrences by their start and end,
    errands by `due_on`, the user's own side by its flag. `own`: what the sources take as the user's own (DR-87;
    the demo's run: every calendar), none by default, as the quality checks have always read it."""

    def __init__(self, made, timezone: str = demo_life.TZ_NAME, own: people.Own = people.Own()):
        loaded = dt.datetime.combine(made.anchor, dt.time(), dt.timezone.utc)
        files = demo_files.render(made)
        bronze = demo_files.mail_rows(made, files, loaded)
        silver = patterns.silver_rows([dict(r) for r in bronze], {made.account: {"Sent"}}, {})
        events = demo_files.event_rows(made, demo_files.calendar_bytes(made)[1], loaded)
        for e in events:
            e["exdates"] = list(e.get("exdates") or [])
        side = people.side_of(silver, events, own)
        first, last, start, end = gold.window(timezone, made.anchor)
        errands = [{"errand_id": i, **r} for i, r in enumerate(demo_files.errand_rows(made), start=1)]
        self.tables = {
            "gold.mail_messages": gold.mail_rows(silver, side),
            "gold.calendar_occurrences": list(gold.occurrence_rows(events, side, timezone, start, end, [], set())),
            "gold.calendar_window": [{"one": True, "first_day": first, "last_day": last, "timezone": timezone,
                                      "events": len(events)}],
            "gold.people": people.people_rows(silver, bronze, events, own, side),
            "gold.errands": [{k: r[k] for k in ("errand_id", "title", "notes", "due_on", "state", "done_at")}
                             for r in errands],
            # as the runner writes it after a run (GF8): one row per configured source, each read without failure
            "gold.source_runs": [{"kind": kind, "source": "demo", "last_try": loaded, "last_good": loaded,
                                  "failed": False} for kind in ("mail", "calendar")],
        }

    def execute(self, sql: str, params=()):
        table = next(t for t in TABLES if f"from {t}" in sql)
        rows = self.tables[table]
        if params and table == "gold.mail_messages":
            rows = [r for r in rows if params[0] <= r["sent_at"] < params[1]]
        elif params and table == "gold.calendar_occurrences":
            rows = [r for r in rows if r["starts_at"] < params[0] and (r["ends_at"] or r["starts_at"]) >= params[1]]
        elif params and table == "gold.source_runs":
            rows = [r for r in rows if r["kind"] == params[0]]
        elif params and table == "gold.errands":
            rows = [r for r in rows if r["due_on"] is not None and params[0] <= r["due_on"] <= params[1]]
        if "where own_side" in sql:
            rows = [r for r in rows if r["own_side"]]
        if "where own_event" in sql:
            rows = [r for r in rows if r["own_event"]]
        names = re.split(r"\sfrom\s+gold\.", sql.split("select", 1)[1], maxsplit=1)[0].replace("distinct", "")
        names = [n.strip() for n in names.split(",")]
        if names == ["*"] or any(" " in n for n in names):
            return _Cursor(rows)
        if "distinct" in sql:
            rows = [dict(t) for t in dict.fromkeys(tuple((n, r.get(n)) for n in names) for r in rows)]
        if "order by ordinal" in sql:
            rows = sorted(rows, key=lambda r: r["ordinal"])
        return _Cursor(rows, names)
