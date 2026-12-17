"""The page's server and its helpers.

    python -m web serve [--mode own|demo] [--listen ADDR] [--port N] [--dev] [--test] ...
        the built page and its API (in compose: the `page` service, on 0.0.0.0:8080 inside its
        internal networks; on this machine: 127.0.0.1 at ports.page_dev)
    python -m web names [--names FILE]
        the display names the page is given, as JSON (what /api/session hands the page)
    python -m web vm-link
        run inside the page's container by the action agent's VM controller (`docker exec -i`): it
        carries the page's start, stop and rebuild to the controller and its answers back (web/vm.py)
    python -m web approval-key
        run inside the page's container by the host side (`docker exec`): the public half of the key
        this page signs the owner's approvals of actions with (web/approvals.py, DR-68), as hex

With --gateway (compose: `http://gateway-for-page:7411`) the page's Approvals, Domains and Log
pages reach the gateway's page listener with the token the gateway left on their shared volume;
with --push and --push-key too (deploy/compose.push.yaml) the page keeps this device's push
subscription and hands each new card's id to the push sender. In development mode (--dev, which
trusts any peer on this machine) it starts beside a gateway only when that gateway answers that it
serves the made-up life (DR-33); deploy/compose.page-dev.yaml gives the page no gateway at all.

--demo-local (PDA_PAGE_DEMO_LOCAL=1; deploy/compose.page-demo.yaml, the installer's demo page) is
development mode with the demo's gateway: --mode demo alone, the gateway required and its health
answering that it serves the made-up life, a request with no identity header taken as the demo's
owner, any other identity refused, every change with an Origin of the page's own (DR-191), the Host its
published address alone (DR-196), and every peer refused but the one its published port's connections come
from (--demo-peer, PDA_PAGE_DEMO_PEER; default the gateway of the network it listens on: DR-195).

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
import threading
from functools import partial
from pathlib import Path

TOKEN_FILE = "/run/pda-gateway-page/page.token"   # the gateway's token for the page, on their shared volume
PUSH_DIR = "/var/lib/pda-push"                    # the subscriptions, on the volume the push sender reads


def gateway_token_mounted(token_file: str = TOKEN_FILE) -> bool:
    """Whether the gateway's token for the page is here, or its volume mounted (it may not be
    written yet): never in development mode (deploy/compose.page-dev.yaml takes the volume away)."""
    return Path(token_file).exists() or os.path.ismount(os.path.dirname(token_file))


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


def page_hosts(settings, *, dev: bool, port: int, hosts: list[str] | None = None,
               demo_local: bool = False) -> tuple[str, ...]:
    """The Host values the page answers to. The demo page: its published address on this computer alone,
    127.0.0.1 (and localhost, its name) at the published port (PDA_PAGE_PORT, else ports.page_dev), never the
    port it listens on inside its container nor the dev server's (DR-196). In development: 127.0.0.1 and
    localhost at the page's own ports alone (the published one, the one it listens on, the dev server's).
    Otherwise the sidecar's tailnet name: --host, PDA_PAGE_HOSTS, page.hosts, else `<page_hostname>.*.ts.net`."""
    if demo_local:
        published = int(_env("PDA_PAGE_PORT") or settings.get("ports.page_dev"))
        return (f"127.0.0.1:{published}", f"localhost:{published}")
    if dev:
        ports = {port, settings.get("ports.page_vite")}
        if _env("PDA_PAGE_PORT"):
            ports.add(int(_env("PDA_PAGE_PORT")))
        return tuple(f"{name}:{p}" for p in sorted(ports) for name in ("127.0.0.1", "localhost"))
    named = hosts or [h for h in (_env("PDA_PAGE_HOSTS") or "").split(",") if h.strip()] or settings.get("page.hosts")
    if named:
        return tuple(h.strip().lower() for h in named)
    return (f"{_env('PDA_PAGE_HOSTNAME') or settings.get('tunnel.page_hostname')}.*.ts.net",)


def check_gateway(client, *, dev: bool, demo_local: bool = False) -> str | None:
    """Why this page's server must not start beside this gateway, or None (DR-33). Development
    trusts any peer on this machine, so it may reach a gateway only when that gateway answers that
    it serves the made-up life; one serving the user's own store, or one that cannot be asked, is
    refused. (The gateway refuses a development page's every request too, should it change.) The
    demo page (demo_local) is development mode, and says so."""
    if not dev and not demo_local:
        return None
    mode = client.mode()
    if mode != "demo" and demo_local:
        return ("the demo page (--demo-local, PDA_PAGE_DEMO_LOCAL) reaches the demo's gateway alone, and this "
                f"one answers {mode or 'nothing'}: it serves the made-up life beside a gateway started with "
                "--mode demo, never anything else")
    if mode != "demo":
        return ("development mode (--dev, PDA_PAGE_DEV) reaches a gateway only when it serves the made-up "
                f"life, and this one answers {mode or 'nothing'}: drop --gateway (PDA_PAGE_GATEWAY), or "
                "point it at a gateway started with --mode demo")
    return None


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
    demo_local = args.demo_local or _env("PDA_PAGE_DEMO_LOCAL") == "1"
    if demo_local and mode != "demo":
        # The demo page trusts any program on this machine: never in front of the user's own data (DR-191).
        print("page: refused: the demo page (--demo-local, PDA_PAGE_DEMO_LOCAL) serves the made-up life alone; "
              "--mode own is never served there", file=sys.stderr, flush=True)
        return 2
    if demo_local and args.owner is not None and args.owner != server.DEMO_OWNER:
        print(f"page: refused: the demo page admits the demo's owner alone ({server.DEMO_OWNER}), never --owner",
              file=sys.stderr, flush=True)
        return 2
    dev = args.dev or _env("PDA_PAGE_DEV") == "1" or demo_local
    if dev and mode != "demo":
        # Development trusts any peer on this machine: never in front of the user's own data.
        print("page: refused: development mode (--dev, PDA_PAGE_DEV) serves the made-up life alone; "
              "add --mode demo", file=sys.stderr, flush=True)
        return 2
    vm_link = args.vm_link or _env("PDA_PAGE_VM_LINK") == "1"
    if dev and vm_link:
        # Development trusts any local peer: the link would let one drive the real VM with no
        # sign-in (the review, M1). The dev override sets PDA_PAGE_VM_LINK to "".
        print("page: refused: the action agent VM's link (--vm-link, PDA_PAGE_VM_LINK) is never "
              "started in development mode", file=sys.stderr, flush=True)
        return 2
    gateway_url = args.gateway or _env("PDA_PAGE_GATEWAY")
    if demo_local and not gateway_url:
        print("page: refused: the demo page reaches the demo's gateway, and none is named (--gateway, "
              "PDA_PAGE_GATEWAY)", file=sys.stderr, flush=True)
        return 2
    if dev and not demo_local and gateway_token_mounted():
        # The dev override replaces the page's volumes (`!override`); a Docker Compose older than
        # 2.24.4 adds them instead, and the gateway's token for the page would be here.
        print(f"page: refused: development mode found the gateway's token for the page ({TOKEN_FILE}): "
              "this Docker Compose added the dev override's lists instead of replacing them (it needs 2.24.4 "
              "or later; `python -m pda.settings check` says which you have): update Docker",
              file=sys.stderr, flush=True)
        return 2
    if demo_local:
        owner = server.DEMO_OWNER
    port = args.port or settings.get("ports.page_dev")
    hosts = page_hosts(settings, dev=dev, port=port, hosts=args.host, demo_local=demo_local)
    demo_peer = (args.demo_peer or _env("PDA_PAGE_DEMO_PEER") or server.DEMO_PEER_GATEWAY).strip()
    shown = names_module.load(args.names, settings=settings)
    client = None
    if gateway_url:
        # Asked before the store: a page in development mode beside a gateway serving anything but the
        # made-up life is refused first.
        from web.gateway_client import GatewayClient

        client = GatewayClient(gateway_url, args.gateway_token_file or Path(_env("PDA_PAGE_GATEWAY_TOKEN") or TOKEN_FILE),
                               dev=dev, on_link=demo_local)
        refusal = check_gateway(client, dev=dev, demo_local=demo_local)
        if refusal:
            print(f"page: refused: {refusal}", file=sys.stderr, flush=True)
            return 2

    connect = partial(db.connect_service, settings, database, test=args.test)
    try:
        with connect() as conn:
            check_target(conn, mode=mode, database=database, user_database=user_database)
            refusal = db.own_store_refusal(conn, settings, "page") if mode == "own" else None
    except (TargetRefused, db.StoreRefused) as exc:
        print(f"page: refused: {exc}", file=sys.stderr, flush=True)
        return 2
    if refusal:
        print(refusal, file=sys.stderr, flush=True)
        return 2
    push_url, push_key, subscriptions = args.push or _env("PDA_PAGE_PUSH"), None, None
    key_file = args.push_key or (Path(_env("PDA_PAGE_PUSH_KEY")) if _env("PDA_PAGE_PUSH_KEY") else None)
    if push_url and key_file and client:
        from web import notices

        try:
            push_key = key_file.read_text(encoding="ascii").strip()
        except OSError:
            print("page: refused: the push key file cannot be read (python -m push keys makes it)", file=sys.stderr,
                  flush=True)
            return 2
        subscriptions = notices.Subscriptions(args.push_dir or Path(_env("PDA_PAGE_PUSH_DIR") or PUSH_DIR))
        notifier = notices.Notifier(client, push_url, subscriptions)
        threading.Thread(target=notifier.run, name="notifier", daemon=True).start()
    from web import approvals

    try:
        # The key that signs the owner's Do it once on an action card (DR-68), on the page's own volume.
        approver = approvals.load_or_make(args.approval_key_dir or Path(_env("PDA_PAGE_APPROVAL_DIR") or approvals.KEY_DIR))
        print(f"page: approvals are signed with the page's key, fingerprint {approver.fingerprint}", flush=True)
    except approvals.NoKey as exc:
        approver = None
        print(f"page: {exc}: an action card cannot be approved from this page", flush=True)
    vm_control = None
    if vm_link:
        from web import vm

        vm_control = vm.VmControl()
        vm.start_link(vm_control)   # the controller's link, on this container's loopback (DR-55)
    from web import quality

    # Model quality's cards: the demo's shipped card in demo mode (the one for the model the settings run,
    # DR-350), else the night's folder mounted read-only (PDA_PAGE_QUALITY_DIR, compose: /quality); never both
    # (DR-155).
    model = _env("PDA_PAGE_MODEL") or settings.get("assistant.model")     # compose: the settings' assistant.model
    quality_dir = quality.folder_for(mode, args.quality_dir or (Path(_env("PDA_PAGE_QUALITY_DIR"))
                                                                 if _env("PDA_PAGE_QUALITY_DIR") else None), model)
    # Set by deploy/compose.connector-dev.yaml alone, the connector only the mock AI signs in to; a page that is not
    # the demo page ignores it (DR-396)
    mock_ai = demo_local and _env("PDA_PAGE_MOCK_AI") == "1"
    config = server.Config(owner=owner or None, names=server.page_names(shown, mock_ai=mock_ai), connect=connect,
                           mode=mode,
                           today=today.isoformat() if today else None, trusted_peers=peers, dev=dev,
                           dist=args.dist or server.DIST, hosts=hosts, gateway=client, push_key=push_key,
                           subscriptions=subscriptions, vm=vm_control, approver=approver, quality_dir=quality_dir,
                           model=model, demo_local=demo_local, demo_peer=demo_peer)
    try:
        httpd = server.PageServer((args.listen, port), config)
    except ValueError as exc:
        print(f"page: refused: {exc}", file=sys.stderr, flush=True)
        return 2
    if demo_local:
        said = " (DEMO PAGE: any program on this machine is the demo's owner; the made-up life alone)"
        if httpd.demo_peer is None:
            # Fails closed (DR-195): the page answers nobody rather than any peer.
            print("page: the demo page cannot tell the address its published port's connections come from (no route "
                  f"table, or {args.listen} on no one network): EVERY REQUEST IS REFUSED (not-the-published-port); "
                  "PDA_PAGE_DEMO_PEER names it", file=sys.stderr, flush=True)
        else:
            print(f"page: the demo page answers its published port alone: connections from {httpd.demo_peer}",
                  flush=True)
    else:
        said = " (DEV: any peer is trusted; send the identity header yourself)" if dev else ""
    print(f"page: serving the {mode} page on {args.listen}:{port}{said}"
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
    s.add_argument("--demo-local", action="store_true",
                   help="the installer's demo page, --mode demo only: development's rules with the demo's gateway, "
                        "a request with no identity header taken as the demo's owner (PDA_PAGE_DEMO_LOCAL=1)")
    s.add_argument("--demo-peer",
                   help="--demo-local: the one address its published port's connections come from (default: "
                        "PDA_PAGE_DEMO_PEER, else `gateway`, the gateway of the network it listens on; DR-195)")
    s.add_argument("--host", action="append", help="a host name the page answers to (default: page.hosts)")
    s.add_argument("--test", action="store_true", help="the tests' store port (on this machine)")
    s.add_argument("--dist", type=Path, help="the built page (default: web/app/dist)")
    s.add_argument("--gateway", help="the gateway's page listener, http://name:port (default: PDA_PAGE_GATEWAY)")
    s.add_argument("--gateway-token-file", type=Path, help=f"the gateway's token for the page (default: {TOKEN_FILE})")
    s.add_argument("--push", help="the push sender, http://name:port (default: PDA_PAGE_PUSH; none: no notifications)")
    s.add_argument("--push-key", type=Path, help="the VAPID public key file (default: PDA_PAGE_PUSH_KEY)")
    s.add_argument("--push-dir", type=Path, help=f"where subscriptions are kept (default: {PUSH_DIR})")
    s.add_argument("--approval-key-dir", type=Path,
                   help="where the key that signs approvals of actions is kept (default: PDA_PAGE_APPROVAL_DIR, "
                        "else the page's volume)")
    s.add_argument("--quality-dir", type=Path,
                   help="--mode own: model quality's cards folder (default: PDA_PAGE_QUALITY_DIR, else /quality)")
    s.add_argument("--vm-link", action="store_true",
                   help="listen for the action agent's VM controller on this container's loopback (PDA_PAGE_VM_LINK=1)")
    n = sub.add_parser("names", help="the display names the page is given, as JSON")
    n.add_argument("--names", type=Path)
    sub.add_parser("vm-link", help="run by the VM's controller inside this container (docker exec -i): carries its lines")
    sub.add_parser("approval-key", help="run by the host side inside this container (docker exec): the public key "
                                        "that checks the page's approvals, as hex")
    args = parser.parse_args(argv)
    # pda.release's one shared check, for every subcommand (DR-130)
    from pda import release

    problem = release.gate("web", args.command, args)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    if args.command == "vm-link":
        from web import vm

        return vm.link_main()
    if args.command == "approval-key":
        from web import approvals

        found = approvals.public_key(Path(_env("PDA_PAGE_APPROVAL_DIR") or approvals.KEY_DIR))
        if found is None:
            print("page: no approval key yet (the page's server makes it at its start)", file=sys.stderr)
            return 1
        print(found)
        return 0
    return serve(args) if args.command == "serve" else show_names(args)


if __name__ == "__main__":
    sys.exit(main())
