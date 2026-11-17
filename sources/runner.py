"""The pipeline runner: every configured source into bronze, then silver and gold rebuilt.

One run: each mailbox and each calendar is brought in step with bronze in its own transaction
(a source that fails leaves its earlier rows, and the run goes on and says so); rows of a
mailbox or calendar no longer configured are deleted; then silver.mail and gold.mail_patterns
are rebuilt from bronze in one transaction, and gold.calendar_days in another. Whatever goes
wrong in one source or one rebuild, of whatever kind, is that step's failure, reported in the
Ark's own words or by the error's kind alone (never its text, which may carry a server's words
or a calendar's address); the other steps still run. Durable tables (errands, gateway)
are never touched. A second run against unchanged sources changes nothing: unchanged bronze rows
are left alone, and the rebuilt tables come out the same (`checksums()` proves it).

**Where it writes.** The demo writes the demo database only: by name (the settings' or the
compose file's demo database, never the user's own) and only when the database carries the mark
the store's first start puts on the demo database alone. The user's run writes the user's
database only, and only when it carries the user's store mark (never the demo's).

**The reference date** (the calendar's window is counted from it) is, in order: the one given
(`--reference-date`); the demo's anchor in the demo; `sources.reference_date` when it is a
date, or today's date in the configured zone when it is `today` (the user's choice for their
own accounts; never the demo's or the tests'); else the day of the newest message in bronze,
the data's own "now". Nothing else reads the clock, but the `loaded_at` stamp of a user's run.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from sources.calendar_ics import pipeline as calendar_pipeline
from sources.config import Plan, SourceError
from sources.mail_imap import bronze as mail_bronze
from sources.mail_imap import patterns
from sources.mail_imap.client import ReadOnlyMailbox
from store import USER_DATABASE_MARK

UTC = dt.timezone.utc
TABLES = ("bronze.mail_messages", "bronze.calendar_events", "silver.mail", "gold.mail_patterns",
          "gold.calendar_days")
DURABLE = ("errands.errands", "gateway.callers", "gateway.contracts", "gateway.levels", "gateway.log",
           "gateway.tickets", "gateway.cards")


class TargetRefused(SourceError):
    """A database this run will not write."""


@dataclass
class Report:
    reference_date: dt.date | None = None
    sources: dict[str, dict] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)
    rebuilt: dict[str, object] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.failed

    def lines(self) -> list[str]:
        """What happened, in counts: never a subject, an address or a secret."""
        out = [f"sources: reference date {self.reference_date}"]
        for name, stats in self.sources.items():
            out.append(f"sources: {name}: " + ", ".join(f"{k} {len(v) if isinstance(v, list) else v}"
                                                        for k, v in stats.items()))
        for name, why in self.failed.items():
            out.append(f"sources: {name}: FAILED: {why}")
        out.append("sources: rebuilt " + ", ".join(f"{k} {v}" for k, v in self.rebuilt.items() if k != "warnings"))
        return out


def demo_mark() -> str:
    from demo.files import DEMO_DATABASE_MARK

    return DEMO_DATABASE_MARK


def check_target(conn, *, demo: bool, database: str, user_database: str) -> None:
    """Refuse to write any database but the one this run is for (see the module's note)."""
    current = conn.execute("select current_database()").fetchone()[0]
    mark = conn.execute("select coalesce(shobj_description((select oid from pg_database "
                        "where datname = current_database()), 'pg_database'), '')").fetchone()[0]
    if current != database:
        raise TargetRefused(f"sources: connected to {current}, but this run writes {database} only")
    if demo:
        if current == user_database:
            raise TargetRefused(f"sources: the demo never writes the user's database ({user_database})")
        if mark != demo_mark():
            raise TargetRefused(f"sources: {current} does not carry the demo database's mark; the demo writes "
                                "only the database the store made for it")
    elif mark == demo_mark():
        raise TargetRefused(f"sources: {current} is the demo's database; your own sources write {user_database}")
    elif mark != USER_DATABASE_MARK:
        raise TargetRefused(f"sources: {current} does not carry the user's store mark; your own sources write only "
                            "the database the store made for you (a store made before the mark: see store/README.md)")


def resolve_reference(conn, plan: Plan, given: dt.date | None) -> dt.date:
    if given is not None:
        return given
    if isinstance(plan.reference_date, dt.date):
        return plan.reference_date
    zone = ZoneInfo(plan.timezone)
    if plan.reference_date == "today" and not plan.demo:
        return dt.datetime.now(zone).date()
    newest = conn.execute("select max(received_at) from bronze.mail_messages").fetchone()[0]
    if newest is None:
        raise SourceError("sources: no reference date: no message has been read; set sources.reference_date "
                          "to a date or to today, or give --reference-date")
    return newest.astimezone(zone).date()


def run(conn, plan: Plan, *, reference_date: dt.date | None = None, opener=ReadOnlyMailbox) -> Report:
    """One run over an open connection (its writes are committed source by source)."""
    report = Report()
    loaded_at = plan.loaded_at or dt.datetime.now(UTC).replace(microsecond=0)
    if not conn.autocommit:
        conn.commit()
        conn.autocommit = True  # so each `transaction()` below is its own, committed at its end
    for account in plan.mail:
        name = f"mail {account.account}"
        _guarded(report, name, lambda a=account: mail_bronze.sync_account(conn, a, loaded_at, opener=opener), conn)
    for source in plan.calendars:
        name = f"calendar {source.calendar}"
        _guarded(report, name, lambda s=source: calendar_pipeline.load_calendar(conn, s, plan.timezone, loaded_at),
                 conn)
    with conn.transaction():
        cur = conn.cursor()
        cur.execute("delete from bronze.mail_messages where not (account = any(%s))",
                    ([a.account for a in plan.mail],))
        cur.execute("delete from bronze.calendar_events where not (calendar = any(%s))",
                    ([c.calendar for c in plan.calendars],))
    report.reference_date = resolve_reference(conn, plan, reference_date)
    _guarded(report, "rebuild of the mail patterns", lambda: patterns.rebuild(
        conn, {a.account: set(a.sent_folders) for a in plan.mail},
        {a.account: set(a.addresses) for a in plan.mail}, plan.timezone), conn, into=report.rebuilt)
    days = _guarded(report, "rebuild of the calendar's days", lambda: calendar_pipeline.rebuild_days(
        conn, plan.timezone, report.reference_date, plan.days_back, plan.days_ahead), conn, into=report.rebuilt)
    for calendar in (days or {}).get("failed", []):
        report.failed.setdefault(f"calendar {calendar}", "an event's days could not be worked out; it was left "
                                                         "out, and the calendar's other days were kept")
    return report


def _guarded(report: Report, name: str, step, conn, into: dict | None = None):
    """One step in its own transaction. Whatever goes wrong becomes that step's failure, in the
    Ark's own words (a SourceError's) or by the exception's kind alone: never its text, which may
    carry a server's words, a calendar's address or a record's contents. The other steps go on."""
    try:
        with conn.transaction():
            result = step()
    except SourceError as exc:  # the Ark's own words, which name no secret, subject or address
        report.failed[name] = str(exc)
        return None
    except Exception as exc:  # noqa: BLE001 - one bad source never stops the others
        report.failed[name] = f"failed ({type(exc).__name__}); nothing of this run was kept for it"
        return None
    if into is None:
        report.sources[name] = result
    else:
        into.update({k: v for k, v in result.items() if k != "failed"})
    return result


def checksums(conn, tables=TABLES + DURABLE) -> dict[str, tuple[int, str]]:
    """Each table's row count and an md5 over its rows in a fixed order: equal means unchanged."""
    out = {}
    for table in tables:
        out[table] = tuple(conn.execute(
            f"select count(*), md5(coalesce(string_agg(t::text, E'\\n' order by t::text), '')) from {table} t"  # nosec B608  # the table names are the module's own constants
        ).fetchone())
    return out
