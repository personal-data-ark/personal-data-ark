"""The made-up life's commands.

    python -m demo generate [--seed N] [--anchor YYYY-MM-DD] [--out DIR] [--account NAME]
                            [--database DEMO_DB] [--user-database USER_DB]
        write the made-up life's files (standard library only; every value not given comes
        from the settings file: demo.seed, demo.anchor, demo.account, store.demo_database,
        store.database, and the folder paths.demo_life)
    python -m demo load [--test]
        generate, then load store_demo.sql into the settings' demo database through the dev
        override's port (deploy/compose.dev.yaml must be up); --test uses the tests' project's port

The SQL loads only into the demo database: it names the demo database and the user's own,
which must differ, and it refuses any database that is not the demo's or that lacks the mark
the store's init script puts on the demo database alone. `load` takes no other database: a
`--database` or `--user-database` other than the settings' is refused before anything is
written or any connection is opened.

The demo's own one command needs no Python on this machine:
    docker compose -f deploy/compose.yaml --profile demo up -d
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path


def _settings():
    from pda import settings  # needs PyYAML: only when a value is not given on the command line

    return settings.load()


def generate(seed: int, anchor: dt.date, out: Path, account: str = "demo", database: str = "store_demo",
             user_database: str = "store") -> dict:
    from demo import files, life

    files.check_databases(database, user_database)
    rendered = files.render(life.make_life(seed, anchor, account), database, user_database)
    files.write(rendered, out)
    return rendered


def load_sql(conn, sql: bytes) -> None:
    """Run the generated SQL on an open connection (it refuses any database but the demo's)."""
    conn.autocommit = True
    try:
        conn.execute(sql.decode("utf-8"))
    except Exception:
        conn.execute("rollback")  # the script's own transaction, left open by the error
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m demo", description="The made-up life.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("generate", "load"):
        p = sub.add_parser(name)
        p.add_argument("--seed", type=int)
        p.add_argument("--anchor", type=dt.date.fromisoformat)
        p.add_argument("--out", type=Path)
        p.add_argument("--account")
        p.add_argument("--database", help="the demo database (load: only the settings' store.demo_database)")
        p.add_argument("--user-database", help="the user's own database, which the SQL refuses")
    sub.choices["load"].add_argument("--test", action="store_true", help="the tests' project's port")
    args = parser.parse_args(argv)

    from demo import files

    needed = (args.seed, args.anchor, args.out, args.account, args.database, args.user_database)
    s = _settings() if args.command == "load" or None in needed else None
    if args.command == "load":
        demo_db, user_db = s.get("store.demo_database"), s.get("store.database")
        for flag, given, wanted in (("--database", args.database, demo_db),
                                    ("--user-database", args.user_database, user_db)):
            if given is not None and given != wanted:
                print(f"made-up life: refused: load writes only the settings' demo database ({demo_db}); "
                      f"{flag} {given} is not the settings' value", file=sys.stderr)
                return 2
    else:
        demo_db = args.database or s.get("store.demo_database")
        user_db = args.user_database or s.get("store.database")
    try:
        files.check_databases(demo_db, user_db)
    except files.DatabaseRefused as exc:
        print(f"made-up life: refused: {exc}", file=sys.stderr)
        return 2

    seed = args.seed if args.seed is not None else s.get("demo.seed")
    anchor = args.anchor or s.get("demo.anchor")
    out = args.out or s.path("demo_life")
    account = args.account or s.get("demo.account")

    try:
        rendered = generate(seed, anchor, out, account, demo_db, user_db)
    except files.FolderRefused as exc:
        print(f"made-up life: refused: {exc}", file=sys.stderr)
        return 2
    manifest = rendered["manifest.json"].decode("ascii")
    print(f"made-up life: seed {seed}, anchor {anchor.isoformat()}, written to {out}")
    if args.command == "generate":
        import json

        print("counts:", json.dumps(json.loads(manifest)["counts"], sort_keys=True))
        return 0

    from store import db

    with db.connect(s, demo_db, test=args.test) as conn:
        load_sql(conn, rendered["store_demo.sql"])
    print(f"made-up life: loaded into {demo_db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
