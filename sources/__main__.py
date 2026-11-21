"""The sources' commands.

    python -m sources run [--once | --every MINUTES] [--reference-date YYYY-MM-DD] [--test]
        read every source the settings configure (sources.mail, sources.calendars) into the
        user's database, then rebuild silver and gold; --every repeats it (the compose service)
    python -m sources run --demo [...]
        the same for the made-up life, into the demo database only: its mailbox on the fake IMAP
        server and its calendar file (the compose `sources` service passes the demo's names)
    python -m sources checksums [--demo] [--test]
        each table's row count and checksum: run twice, compare, and nothing should differ
    python -m sources fake-imap --maildir DIR [--listen ADDR] [--port N] [--cert FILE --key FILE]
        the fake IMAP server over a Maildir, read-only (the demo's, and the tests')

Inside the compose project the store is reached at PDA_STORE_HOST (the service name `store`);
on this machine, through the dev override's port on 127.0.0.1 (--test: the tests' port).
Nothing printed names a message, a person or a secret: counts only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import time

UTC = dt.timezone.utc


def connect(settings, database: str, *, test: bool = False):
    """The store: inside compose, the `store` service on its own network (PDA_STORE_HOST, never
    a name of this machine); else the dev override's port (store/db.py)."""
    from store import db

    try:
        return db.connect_service(settings, database, test=test)
    except db.StoreRefused as exc:
        raise SystemExit(f"sources: {exc}") from None


def _plan(args, settings):
    from demo import files
    from sources import config

    if args.demo:
        database = args.database or settings.get("store.demo_database")
        user_database = args.user_database or settings.get("store.database")
        files.check_databases(database, user_database)
        anchor = args.anchor or settings.get("demo.anchor")
        account = args.account or settings.get("demo.account")
        mail, calendars = config.demo_sources(
            account, imap_host=args.imap_host or config.DEMO_IMAP_HOST, imap_port=args.imap_port or config.DEMO_IMAP_PORT,
            ca_file=args.ca_file or config.DEMO_CA_FILE, ics_file=args.ics_file or config.DEMO_ICS_FILE)
        plan = config.Plan(mail, calendars, args.timezone or settings.get("demo.timezone"),
                           settings.get("sources.calendar_days_back"), settings.get("sources.calendar_days_ahead"),
                           anchor, dt.datetime.combine(anchor, dt.time(), UTC), demo=True)
        return plan, database, user_database
    for flag in ("database", "user_database", "anchor", "account"):
        if getattr(args, flag) is not None:
            raise SystemExit(f"sources: --{flag.replace('_', '-')} is for --demo only; your own run writes "
                             "the settings' store.database")
    mail, calendars = config.configured(settings)
    plan = config.Plan(mail, calendars, args.timezone or settings.get("sources.timezone"),
                       settings.get("sources.calendar_days_back"), settings.get("sources.calendar_days_ahead"),
                       settings.get("sources.reference_date"), None, demo=False)
    return plan, settings.get("store.database"), settings.get("store.database")


def _once(args, settings) -> int:
    from sources import runner

    plan, database, user_database = _plan(args, settings)
    with connect(settings, database, test=args.test) as conn:
        if not plan.demo:
            from store import db

            # Your own accounts into your own store: never with a password every clone shares.
            refusal = db.own_store_refusal(conn, settings, "sources")
            if refusal:
                raise SystemExit(refusal)         # the schedule stops: no later run would differ
        runner.check_target(conn, demo=plan.demo, database=database, user_database=user_database)
        report = runner.run(conn, plan, reference_date=args.reference_date)
    for line in report.lines():
        print(line, flush=True)
    return 0 if report.ok else 1


def run(args) -> int:
    from demo.files import DatabaseRefused
    from pda import settings as settings_module
    from sources.config import SourceError

    settings_module.load()            # a settings file that cannot be read stops the schedule before its first run
    while True:
        try:
            # read again at each run (cheap), so a change of an address or of `own_events` is the next run's,
            # with no restart (DR-246); a file that turned unreadable is that run's refusal, the schedule goes on
            code = _once(args, settings_module.load())
        except (SourceError, DatabaseRefused, settings_module.SettingsError) as exc:
            print(f"sources: refused: {exc}", file=sys.stderr, flush=True)
            code = 2
        except Exception as exc:  # noqa: BLE001 - the schedule keeps going; the next run may succeed
            # The kind alone: an error's text may carry a server's words or a calendar's address.
            later = f"; trying again in {args.every} minutes" if args.every is not None else ""
            print(f"sources: the run failed ({type(exc).__name__}){later}", file=sys.stderr, flush=True)
            code = 1
        if args.every is None:
            return code
        time.sleep(args.every * 60)  # the clock paces the schedule; no result depends on it


def checksums(args) -> int:
    from pda import settings as settings_module
    from sources import runner

    settings = settings_module.load()
    database = settings.get("store.demo_database" if args.demo else "store.database")
    with connect(settings, database, test=args.test) as conn:
        for table, (count, digest) in runner.checksums(conn).items():
            print(f"{table}\t{count}\t{digest}")
    return 0


# Allowed by pda.release's list (DR-130), and run in the fake IMAP server's container, which mounts sources/
# alone: the shared check is asked of every other subcommand (a test holds the two lists together).
CONTAINER_ONLY = frozenset({"fake-imap"})


def main(argv: list[str] | None = None) -> int:
    # Nothing is imported before the command is known: the fake server runs in a bare Python
    # container, without the store's or the settings' packages.
    parser = argparse.ArgumentParser(prog="python -m sources", description="The Ark's sources.")
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="read every source into bronze; rebuild silver and gold")
    when = r.add_mutually_exclusive_group()
    when.add_argument("--once", action="store_true", help="one run (the default)")
    when.add_argument("--every", type=int, metavar="MINUTES", help="run, then again every MINUTES")
    r.add_argument("--demo", action="store_true", help="the made-up life, into the demo database only")
    r.add_argument("--test", action="store_true", help="the tests' project's port (on this machine)")
    r.add_argument("--reference-date", type=dt.date.fromisoformat, help="count the calendar's window from this day")
    r.add_argument("--timezone", help="the zone days and weeks are counted in (default: the settings')")
    r.add_argument("--database", help="--demo: the demo database (never the user's)")
    r.add_argument("--user-database", help="--demo: the user's own database, which the demo refuses")
    r.add_argument("--anchor", type=dt.date.fromisoformat, help="--demo: the made-up life's anchor")
    r.add_argument("--account", help="--demo: the made-up mailbox's and calendar's short name")
    # Where the demo's mailbox and calendar are (defaults: the compose network's; tests change them).
    r.add_argument("--imap-host", help=argparse.SUPPRESS)
    r.add_argument("--imap-port", type=int, help=argparse.SUPPRESS)
    r.add_argument("--ca-file", help=argparse.SUPPRESS)
    r.add_argument("--ics-file", help=argparse.SUPPRESS)
    c = sub.add_parser("checksums", help="each table's row count and checksum")
    c.add_argument("--demo", action="store_true")
    c.add_argument("--test", action="store_true")
    f = sub.add_parser("fake-imap", help="the fake IMAP server over a Maildir (demo and tests)")
    f.add_argument("--maildir", required=True)
    f.add_argument("--listen", default="127.0.0.1")
    f.add_argument("--port", type=int, default=1143)
    f.add_argument("--cert")
    f.add_argument("--key")
    args = parser.parse_args(argv)
    if args.command not in CONTAINER_ONLY:
        # pda.release's one shared check, for every subcommand (DR-130)
        from pda import release

        problem = release.gate("sources", args.command, args)
        if problem:
            print(problem, file=sys.stderr)
            return 2
    if args.command == "fake-imap":
        if bool(args.cert) != bool(args.key):
            parser.error("--cert and --key go together")
        from sources.mail_imap import fake_server

        return fake_server.main(args)
    if args.command == "checksums":
        return checksums(args)
    if args.every is not None and args.every < 1:
        parser.error("--every must be 1 or more minutes")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
