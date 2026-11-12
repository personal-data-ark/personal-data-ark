"""The page's server and its helpers.

    python -m web serve [--mode own|demo] [--listen ADDR] [--port N] [--dev] [--test] ...
        the built page and its API (in compose: the `page` service, on 0.0.0.0:8080 inside its
        internal networks; on this machine: 127.0.0.1 at ports.page_dev)
    python -m web names [--names FILE]
        the display names the page is given, as JSON (what /api/session hands the page)

Values come from the flags, then the environment the compose file sets (PDA_PAGE_*), then the
settings file. The server writes one database: the user's own (`own`, which must carry the
user's store mark) or the made-up life's (`demo`, which must carry the demo's mark and is never
the user's), and refuses to start otherwise.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from functools import partial


class TargetRefused(ValueError):
    """A database the page's server will not write."""


def check_target(conn, *, mode: str, database: str, user_database: str) -> None:
    """Write the database this mode is for, and only when it carries that database's mark."""
    from demo.files import DEMO_DATABASE_MARK
    from store import USER_DATABASE_MARK

    current = conn.execute("select current_database()").fetchone()[0]
    mark = conn.execute("select coalesce(shobj_description((select oid from pg_database "
                        "where datname = current_database()), 'pg_database'), '')").fetchone()[0]
    if current != database:
        raise TargetRefused(f"page: connected to {current}, but this page writes {database} only")
    if mode == "demo":
        if current == user_database or mark != DEMO_DATABASE_MARK:
            raise TargetRefused(f"page: {current} is not the made-up life's database (its mark is missing); "
                                "the demo page writes only the database the store made for it")
    elif mark != USER_DATABASE_MARK:
        raise TargetRefused(f"page: {current} does not carry the user's store mark; the page writes only the "
                            "database the store made for you (a store made before the mark: see store/README.md)")


def _env(name: str) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else None


def page_hosts(settings, *, dev: bool, port: int, hosts: list[str] | None = None) -> tuple[str, ...]:
    """The Host values the page answers to. In development: 127.0.0.1 and localhost at the page's
    own ports alone (the published one, the one it listens on, the dev server's). Otherwise the
    sidecar's tailnet name: --host, PDA_PAGE_HOSTS, page.hosts, else `<page_hostname>.*.ts.net`."""
    if dev:
        ports = {port, settings.get("ports.page_vite")}
        if _env("PDA_PAGE_PORT"):
            ports.add(int(_env("PDA_PAGE_PORT")))
        return tuple(f"{name}:{p}" for p in sorted(ports) for name in ("127.0.0.1", "localhost"))
    named = hosts or [h for h in (_env("PDA_PAGE_HOSTS") or "").split(",") if h.strip()] or settings.get("page.hosts")
    if named:
        return tuple(h.strip().lower() for h in named)
    return (f"{_env('PDA_PAGE_HOSTNAME') or settings.get('tunnel.page_hostname')}.*.ts.net",)


def serve(args) -> int:
    from pda import names as names_module
    from pda import settings as settings_module
    from store import db
    from web import server

    settings = settings_module.load()
    mode = args.mode or _env("PDA_PAGE_MODE") or settings.get("page.mode")
    if mode not in ("own", "demo"):
        raise SystemExit("page: --mode must be own or demo")
    user_database = args.database or settings.get("store.database")
    database = (args.demo_database or settings.get("store.demo_database")) if mode == "demo" else user_database
    if mode == "demo" and database == user_database:
        raise SystemExit("page: the demo's database must not be the user's own")
    owner = args.owner if args.owner is not None else _env("PDA_PAGE_OWNER") or settings.get("page.owner_login")
    today = args.today or (dt.date.fromisoformat(_env("PDA_PAGE_TODAY")) if _env("PDA_PAGE_TODAY") else None)
    if today is None:
        today = (args.anchor or settings.get("demo.anchor")) if mode == "demo" else settings.get("page.today")
    peers = tuple(args.trusted_peer or (_env("PDA_PAGE_TRUSTED_PEERS") or "page-sidecar").split(","))
    dev = args.dev or _env("PDA_PAGE_DEV") == "1"
    if dev and mode != "demo":
        # Development trusts any peer on this machine: never in front of the user's own data.
        print("page: refused: development mode (--dev, PDA_PAGE_DEV) serves the made-up life alone; "
              "add --mode demo", file=sys.stderr, flush=True)
        return 2
    port = args.port or settings.get("ports.page_dev")
    hosts = page_hosts(settings, dev=dev, port=port, hosts=args.host)
    shown = names_module.load(args.names, settings=settings)

    connect = partial(db.connect_service, settings, database, test=args.test)
    try:
        with connect() as conn:
            check_target(conn, mode=mode, database=database, user_database=user_database)
    except (TargetRefused, db.StoreRefused) as exc:
        print(f"page: refused: {exc}", file=sys.stderr, flush=True)
        return 2
    config = server.Config(owner=owner or None, names=server.page_names(shown), connect=connect, mode=mode,
                           today=today.isoformat() if today else None, trusted_peers=peers, dev=dev,
                           dist=args.dist or server.DIST, hosts=hosts)
    httpd = server.PageServer((args.listen, port), config)
    print(f"page: serving the {mode} page on {args.listen}:{port}"
          f"{' (DEV: any peer is trusted; send the identity header yourself)' if dev else ''}"
          f"{'' if owner else ' (no owner is set: every request is refused)'}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


def show_names(args) -> int:
    from pda import names as names_module
    from pda import settings as settings_module
    from web import server

    shown = names_module.load(args.names, settings=settings_module.load())
    print(json.dumps(server.page_names(shown), ensure_ascii=False, indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    from pathlib import Path

    parser = argparse.ArgumentParser(prog="python -m web", description="The Ark's web page.")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("serve", help="serve the built page and its API")
    s.add_argument("--mode", choices=("own", "demo"), help="own: your store; demo: the made-up life")
    s.add_argument("--listen", default="127.0.0.1", help="the address to listen on (compose: 0.0.0.0)")
    s.add_argument("--port", type=int, help="default: ports.page_dev")
    s.add_argument("--owner", help="the one tailnet login admitted (default: page.owner_login)")
    s.add_argument("--names", type=Path, help="the display names file (default: the settings' paths.names, else your own theme)")
    s.add_argument("--today", type=dt.date.fromisoformat, help="pin the page's today (default: page.today)")
    s.add_argument("--anchor", type=dt.date.fromisoformat, help="--mode demo: the made-up life's today")
    s.add_argument("--database", help="the user's own database (default: store.database)")
    s.add_argument("--demo-database", help="--mode demo: the demo's database (default: store.demo_database)")
    s.add_argument("--trusted-peer", action="append", help="the sidecar's name or address (default: page-sidecar)")
    s.add_argument("--dev", action="store_true", help="DEVELOPMENT ONLY, --mode demo only: trust any peer")
    s.add_argument("--host", action="append", help="a host name the page answers to (default: page.hosts)")
    s.add_argument("--test", action="store_true", help="the tests' store port (on this machine)")
    s.add_argument("--dist", type=Path, help="the built page (default: web/app/dist)")
    n = sub.add_parser("names", help="the display names the page is given, as JSON")
    n.add_argument("--names", type=Path)
    args = parser.parse_args(argv)
    return serve(args) if args.command == "serve" else show_names(args)


if __name__ == "__main__":
    sys.exit(main())
