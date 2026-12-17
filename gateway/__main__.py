"""The gateway's commands.

    python -m gateway serve [--mode own|demo] [--today D] [--local-port N] [--token-file F] [--test] ...
        the gateway: copies the settings' new callers in, then answers the local listener on the
        container's loopback (in compose: the `gateway` service, on the internal store network)
        and, with --page-bind, the page listener (gateway/page_api.py) on the network it shares
        with the page's server alone; with --connector-bind, the connector listener
        (gateway/connector_api.py) on the network it shares with the connector alone
    python -m gateway stdio --caller ID [--api URL] [--token-file F] [--demo-only]
    python -m gateway health [--api URL] [--token-file F]
        the running gateway's health from its local listener, inside its container: one line of JSON,
        {"ok": true, "mode": "demo" | "own" | "unmarked"} (the served database's mark); what the demo
        installer reads through `docker compose exec -T gateway` (docs/designs/install.md, section 5.5)
        the local MCP entry, run inside the gateway's container by a client on this machine; with
        --demo-only it serves a gateway that says `demo` alone (the demo installer's line, DR-235)
    python -m gateway serve --mode demo --conformance FIXTURE ...
        the conformance mode (stage H2, gateway/conformance.py): the fixture's callers, a short lapse
        and the suite's controls on the container's loopback; refused unless it serves the made-up life
    python -m gateway conformance ACTION [ARGS]
        one of those controls, run inside the gateway's container by the conformance suite
    python -m gateway act-link
        the act link (stage K, gateway/act_link.py), run inside the gateway's container by the host
        side (`python -m action_agent host`): approved actions out, their reports back
    python -m gateway rotate-secrets [--assistant-keys DIR]
        run inside the gateway's container: each assistant profile's token and API key made anew (the
        files named, never a value); then restart the gateway and the profiles (DR-84). The
        connector's secret is made anew at each start of the gateway

Values come from the flags, then the environment the compose file sets (PDA_GATEWAY_*), then the
settings file; `connector.clients` comes from PDA_CONNECTOR_CLIENTS when it is set (the connector's own value,
which deploy/compose.connector.yaml passes to both: DR-238). The gateway serves one database: the user's own (`own`, which must carry the
user's store mark) or the made-up life's (`demo`, which must carry the demo's mark and is never the
user's), and refuses to start otherwise.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
import threading
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

LOCAL_PORT = 7410                                 # the local listener, on the container's loopback alone
TOKEN_FILE = Path("/run/pda-gateway/local.token")  # a tmpfs only the gateway's user reads
SWEEP_EVERY = 60                                  # seconds between lapse-and-wipe sweeps of the tickets
PAGE_PORT = 7411                                  # the page listener, on the gateway-page network alone
PAGE_TOKEN_FILE = Path("/run/pda-gateway-page/page.token")  # a volume the page's server alone also mounts


class TargetRefused(ValueError):
    """A database the gateway will not serve."""


def check_target(conn, *, mode: str, database: str, user_database: str) -> None:
    from demo.files import DEMO_DATABASE_MARK
    from store import USER_DATABASE_MARK

    current = conn.execute("select current_database()").fetchone()[0]
    mark = conn.execute("select coalesce(shobj_description((select oid from pg_database "
                        "where datname = current_database()), 'pg_database'), '')").fetchone()[0]
    if current != database:
        raise TargetRefused(f"gateway: connected to {current}, but this gateway serves {database} only")
    if mode == "demo" and (current == user_database or mark != DEMO_DATABASE_MARK):
        raise TargetRefused(f"gateway: {current} is not the made-up life's database (its mark is missing)")
    if mode == "own" and mark != USER_DATABASE_MARK:
        raise TargetRefused(f"gateway: {current} does not carry the user's store mark (see store/README.md)")


def served_mode(conn) -> str:
    """What the database this connection serves is, by its mark: `demo` (the made-up life's),
    `own` (the user's) or `unmarked`. The page listener reports this, never the flag it was given."""
    from demo.files import DEMO_DATABASE_MARK
    from store import USER_DATABASE_MARK

    mark = conn.execute("select coalesce(shobj_description((select oid from pg_database "
                        "where datname = current_database()), 'pg_database'), '')").fetchone()[0]
    return {DEMO_DATABASE_MARK: "demo", USER_DATABASE_MARK: "own"}.get(mark, "unmarked")


def health(api_url: str, token_file: Path) -> int:
    """One line of JSON: the local listener's health ({"ok", "mode"}), or {"ok": false} when it does not answer.
    Its own container's loopback alone; the mode and nothing else of what it serves."""
    import json
    import urllib.parse
    import urllib.request

    try:
        where = urllib.parse.urlsplit(api_url)
        if where.scheme != "http" or where.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError    # the bearer token goes to this container's own loopback over http, nowhere else
        token = token_file.read_text(encoding="ascii").strip()
        request = urllib.request.Request(api_url.rstrip("/") + "/v1/health",
                                         headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(request, timeout=10) as answer:  # nosec B310  # scheme and host checked above: http on loopback alone
            said = json.loads(answer.read(4096).decode("utf-8"))
        mode = said.get("mode") if isinstance(said, dict) else None
        if mode not in ("demo", "own", "unmarked"):
            raise ValueError
    except (OSError, ValueError, UnicodeDecodeError):
        print(json.dumps({"ok": False}))
        return 1
    print(json.dumps({"ok": True, "mode": mode}))
    return 0


def page_bind_address(name: str) -> str:
    from gateway import page_api

    return page_api.bind_address(name)


# A container left on a network compose has since made again is attached to nothing there, and its
# own name on that network does not resolve. This happens to the connector network when its settings
# change under a running install: adding deploy/compose.funnel.yaml (a fixed subnet) to a stage-H
# install, or stage I's own change to it (no address of this machine on it), without taking it down.
CONNECTOR_NETWORK_GONE = (
    "gateway: its address on the connector network ({name}) does not resolve: the gateway is not on that network. "
    "If the connector network's settings have just changed (an update of the Ark, or deploy/compose.funnel.yaml "
    "added to an install that ran without it), compose made the network again and left this container off it: "
    "take the project down once (`docker compose ... down`, which keeps every volume) and start it again with "
    "the same files (deploy/README.md, \"Going live\").")


def connector_bind_address(name: str) -> str:
    """The gateway's own address on the connector network, by its alias there; a clear stop when the
    alias does not resolve (CONNECTOR_NETWORK_GONE)."""
    import socket

    try:
        return page_bind_address(name)
    except socket.gaierror:
        raise SystemExit(CONNECTOR_NETWORK_GONE.format(name=name)) from None


def _env(name: str) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else None


def configure(args, settings):
    """(mode, database, user database, today, zone) from the flags, the environment and the settings."""
    mode = args.mode or _env("PDA_GATEWAY_MODE") or settings.get("gateway.mode")
    if mode not in ("own", "demo"):
        raise SystemExit("gateway: --mode must be own or demo")
    user_database = args.database or settings.get("store.database")
    database = (args.demo_database or settings.get("store.demo_database")) if mode == "demo" else user_database
    if mode == "demo" and database == user_database:
        raise SystemExit("gateway: the demo's database must not be the user's own")
    today = args.today or (dt.date.fromisoformat(_env("PDA_GATEWAY_TODAY")) if _env("PDA_GATEWAY_TODAY") else None)
    if today is None:
        today = (args.anchor or settings.get("demo.anchor")) if mode == "demo" else settings.get("gateway.today")
    if today is None:
        today = dt.date.today()  # your own data's "today", when you pinned none; the demo never comes here
    zone = ZoneInfo(args.timezone or (settings.get("demo.timezone") if mode == "demo" else settings.get("sources.timezone")))
    return mode, database, user_database, today, zone


def named_organisations(settings, mode: str) -> dict:
    """The organisations a caller below full may see by name, each with the label it is shown
    by: the user's mapping; the demo adds its own made-up companies under their names."""
    named = dict(settings.get("gateway.named_organisations") or {})
    if mode == "demo":
        from demo import life
        named |= {address.split("@", 1)[1]: org for org, address, _ in life.SERVICES}
    return named


def _sweeper(gateway, stop: threading.Event) -> None:
    while not stop.wait(SWEEP_EVERY):
        try:
            gateway.sweep()
        except Exception as exc:  # noqa: BLE001 - the next call sweeps too
            print(f"gateway: the ticket sweep failed ({type(exc).__name__})", file=sys.stderr, flush=True)


def terms_refusal() -> str | None:
    """The catalog's terms, from the code it ships with, read at start (GF7, DR-260): the refusal's words when
    terms.yaml cannot be read as the results need it (a file that is no YAML, not UTF-8, or lacks a term the code
    reads), or when the connector's stdlib copy, pda/terms.json, is not the same terms (DR-261); None when both
    are good."""
    from pda import tools
    from store.catalog import terms

    try:
        described = terms.described(terms.load())
    except (OSError, terms.TermsError) as exc:
        reason = exc if isinstance(exc, terms.TermsError) else f"could not be read ({type(exc).__name__})"
        return f"gateway: refused: store/catalog/terms.yaml: {reason}"
    try:
        copy = tools.shipped_terms()
    except tools.TermsCopyError as exc:
        return f"gateway: refused: {exc}"
    if copy != described:
        return ("gateway: refused: pda/terms.json is not the terms of store/catalog/terms.yaml; write it again with "
                "`python -m store.catalog.terms`")
    return None


def serve(args) -> int:
    import psycopg

    from pda import settings as settings_module
    from store import db
    from gateway import api, conformance, core, rules

    settings = settings_module.load()
    try:
        # connector.clients as the connector reads it (deploy/compose.connector.yaml passes both the one variable):
        # its door's callers and the callers seeded follow the clients the connector serves (DR-238).
        settings = settings_module.with_connector_clients(settings, os.environ.get("PDA_CONNECTOR_CLIENTS"))
    except settings_module.SettingsError as exc:
        print(f"gateway: refused: PDA_CONNECTOR_CLIENTS: {exc}", file=sys.stderr, flush=True)
        return 2
    mode, database, user_database, today, zone = configure(args, settings)
    refusal = terms_refusal()
    if refusal:
        print(refusal, file=sys.stderr, flush=True)
        return 2
    fixture_file = args.conformance or _env("PDA_GATEWAY_CONFORMANCE")
    fixture_callers: list = []
    connect = partial(db.connect_service, settings, database, test=args.test)
    try:
        with connect() as conn:
            check_target(conn, mode=mode, database=database, user_database=user_database)
            reported = served_mode(conn)
            if reported != mode:
                raise TargetRefused(f"gateway: {database} is marked {reported}, not {mode}")
            refusal = db.own_store_refusal(conn, settings, "gateway") if mode == "own" else None
            if refusal:
                print(refusal, file=sys.stderr, flush=True)
                return 2
            if fixture_file:
                conformance.check(reported)       # the made-up life alone, before anything is written (DR-46)
                fixture_callers = conformance.load(fixture_file)
            try:
                added = rules.seed(conn, settings)
            except psycopg.errors.CheckViolation:
                # a store made before the level none, not migrated (DR-391): the gateway serves the callers it
                # has, says why in one line, and never stops over it (no restart loop)
                added = []
                print("gateway: the data store was made before the level none (DR-391): run `python -m store "
                      "migrate`; the settings' new callers are added at the next start after it", file=sys.stderr,
                      flush=True)
            seeded = rules.seed_assistant(conn) if args.assistant_bind else None
            if seeded == "added":
                added.append(rules.ASSISTANT)
            elif seeded == "repaired":
                print(f"gateway: the caller {rules.ASSISTANT} was an outside or local caller from before the "
                      "assistant; it is the assistant's own now (its levels kept), and never admitted at a door",
                      file=sys.stderr, flush=True)
            if fixture_file:
                reserved = {*settings.get("callers"), settings.get("connector.caller"), rules.ASSISTANT}
                added += conformance.seed(conn, fixture_callers, reserved=reserved)
    except (TargetRefused, db.StoreRefused, conformance.ConformanceRefused) as exc:
        print(f"gateway: refused: {exc}", file=sys.stderr, flush=True)
        return 2
    assistant = chat = None
    if args.assistant_bind:
        from assistant.client import API_PORT, HermesClient
        from gateway import assistant_api

        assistant = HermesClient(f"http://{args.assistant_ask_host}:{API_PORT}", args.assistant_keys / "ask" / "api.key",
                                 name="ask")
        chat = HermesClient(f"http://{args.assistant_chat_host}:{API_PORT}", args.assistant_keys / "chat" / "api.key",
                            name="chat")
    gateway = core.Gateway(core.Config(connect=connect, today=today, zone=zone,
                                       named_organisations=named_organisations(settings, mode),
                                       assistant=assistant, chat=chat, bodies=mode == "demo"))   # DR-398
    if fixture_file:
        import json

        gateway.config.lapse = conformance.LAPSE
        gateway.conformance = True
        controls = conformance.ConformanceListener(("127.0.0.1", conformance.PORT), gateway,
                                                   api.make_token(conformance.TOKEN_FILE), fixture_callers,
                                                   json.loads(Path(fixture_file).read_text(encoding="utf-8")))
        threading.Thread(target=controls.serve_forever, name="conformance-controls", daemon=True).start()
        print(f"gateway: CONFORMANCE MODE (the made-up life alone): the fixture's callers "
              f"{', '.join(c['id'] for c in fixture_callers)}, a card lapses after "
              f"{int(conformance.LAPSE.total_seconds())} s, the controls on 127.0.0.1:{conformance.PORT} in this "
              "container alone", flush=True)
    if args.assistant_bind:
        bind = page_bind_address(args.assistant_bind)
        for identity in ("chat", "ask"):
            # Closed until Hermes says it runs nothing: a run from before this start reads as no one.
            gateway.leases.hold(identity)
            assistant_api.serve(gateway, identity, bind, key_dir=args.assistant_keys)
    from gateway import act_link

    # The act link (stage K): approved actions for the host side, on this container's loopback alone.
    act_link.start(gateway, api.make_token(args.act_link_token_file), args.act_link_port)
    stop = threading.Event()
    threading.Thread(target=_sweeper, args=(gateway, stop), name="ticket-sweep", daemon=True).start()
    token = api.make_token(args.token_file)
    listener = api.LocalListener(("127.0.0.1", args.local_port), gateway, token, connect, mode=reported)
    if args.page_bind:
        from gateway import page_api

        page = page_api.PageListener((page_api.bind_address(args.page_bind), args.page_port), gateway,
                                     api.make_token(args.page_token_file), trusted_peers=args.page_peer or
                                     (page_api.PAGE_PEER,), mode=reported)
        threading.Thread(target=page.serve_forever, name="page-listener", daemon=True).start()
        print(f"gateway: the page listener is on {args.page_bind}:{args.page_port} (the page's server alone)",
              flush=True)
    connector_bind = args.connector_bind or os.environ.get("PDA_GATEWAY_CONNECTOR_BIND")
    if connector_bind:
        from gateway import connector_api
        from gateway.assistant_api import ensure_secret

        # The connector's one internal port (DR-43): its network alone, its peer alone, the secret, made
        # anew at each start (the connector reads it at each request; round 1 review, crypto-auth L2, DR-84).
        secret = ensure_secret(args.connector_secret_file, renew=True)
        door = connector_api.ConnectorListener((connector_bind_address(connector_bind), args.connector_port), gateway,
                                               secret, trusted_peers=args.connector_peer or (connector_api.PEER,),
                                               callers=connector_door_callers(settings, fixture_callers),
                                               mode=reported,
                                               public_url=settings.connector_public_url()
                                               or settings_module.NO_PUBLIC_URL)
        gateway.connector_set_up = True
        gateway.connector_public_url = settings.connector_public_url()
        threading.Thread(target=door.serve_forever, name="connector-listener", daemon=True).start()
        print(f"gateway: the connector listener is on {connector_bind}:{args.connector_port} (the connector "
              "alone, with its secret)", flush=True)
    print(f"gateway: serving the {mode} store on the local listener (127.0.0.1:{args.local_port}, "
          f"this container alone); today is {today.isoformat()}; callers added: {', '.join(added) or 'none'}",
          flush=True)
    try:
        listener.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        listener.server_close()
    return 0


def connector_door_callers(settings, fixture_callers=()) -> tuple[str, ...]:
    """The callers the connector door serves: the connector's own, the caller of each client
    `connector.clients` chooses that enrols one of its own (DR-176; PDA_CONNECTOR_CLIENTS when set, the
    connector's own value: DR-238), and the conformance fixture's callers
    while that mode is on. Every other caller is refused there (403 `not-the-connectors-caller`)."""
    return (*settings.connector_callers(), *(c["id"] for c in fixture_callers))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m gateway", description="The Ark's gateway.")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("serve", help="the gateway and its local listener")
    s.add_argument("--mode", choices=("own", "demo"))
    s.add_argument("--database", help="the user's own database (default: store.database)")
    s.add_argument("--demo-database", help="--mode demo: the demo's database (default: store.demo_database)")
    s.add_argument("--today", type=dt.date.fromisoformat, help="pin the reference date (default: gateway.today)")
    s.add_argument("--anchor", type=dt.date.fromisoformat, help="--mode demo: the made-up life's today")
    s.add_argument("--timezone", help="the zone days are counted in (default: sources.timezone; demo: demo.timezone)")
    s.add_argument("--local-port", type=int, default=LOCAL_PORT)
    s.add_argument("--token-file", type=Path, default=TOKEN_FILE)
    s.add_argument("--test", action="store_true", help="the tests' store port (on this machine)")
    s.add_argument("--page-bind", help="the page listener's address, or the gateway's name on the page's network")
    s.add_argument("--page-port", type=int, default=PAGE_PORT)
    s.add_argument("--page-token-file", type=Path, default=PAGE_TOKEN_FILE)
    s.add_argument("--page-peer", action="append", help="the page's server's name there (default: page-for-gateway)")
    s.add_argument("--assistant-bind", help="the assistant's doors' address, or the gateway's name on the assistant's "
                   "network (deploy/compose.assistant.yaml); without it, ask answers unavailable and there is no chat")
    s.add_argument("--assistant-keys", type=Path, default=Path("/run/pda-assistant"))
    s.add_argument("--connector-bind", help="the connector listener's address, or the gateway's name on the "
                   "connector's network (stage H; default: PDA_GATEWAY_CONNECTOR_BIND)")
    s.add_argument("--connector-port", type=int, default=7414)
    s.add_argument("--connector-secret-file", type=Path, default=Path("/run/pda-connector/secret"))
    s.add_argument("--connector-peer", action="append", help="the connector's name there (default: "
                   "connector-for-gateway)")
    s.add_argument("--conformance", type=Path, help="the conformance mode, with the suite's fixture file (stage H2; "
                   "the made-up life alone; default: PDA_GATEWAY_CONFORMANCE)")
    s.add_argument("--act-link-port", type=int, default=7417)
    s.add_argument("--act-link-token-file", type=Path, default=Path("/run/pda-gateway/act-link.token"))
    s.add_argument("--assistant-chat-host", default="assistant")
    s.add_argument("--assistant-ask-host", default="assistant-ask")
    t = sub.add_parser("stdio", help="the local MCP entry, for a client on this machine")
    t.add_argument("--caller", required=True, help="the local caller this client is (its own contract and levels)")
    t.add_argument("--api", default=f"http://127.0.0.1:{LOCAL_PORT}")
    t.add_argument("--token-file", type=Path, default=TOKEN_FILE)
    t.add_argument("--demo-only", action="store_true",
                   help="serve only a gateway whose health says demo (the made-up life): the demo installer's line")
    h = sub.add_parser("health", help="the running gateway's health, in its container (the installer's read)")
    h.add_argument("--api", default=f"http://127.0.0.1:{LOCAL_PORT}")
    h.add_argument("--token-file", type=Path, default=TOKEN_FILE)
    c = sub.add_parser("conformance", help="one of the conformance suite's controls (conformance mode alone)")
    c.add_argument("action", choices=("status", "window-open", "consent", "ticket", "caller", "switch"))
    c.add_argument("values", nargs="*", help="consent CODE allow|refuse; ticket ID send-once|not-this-time; "
                   "caller ID on|off; switch on|off")
    c.add_argument("--api", default="http://127.0.0.1:7415")
    c.add_argument("--token-file", type=Path, default=Path("/run/pda-gateway/conformance.token"))
    sub.add_parser("act-link", help="the act link, run inside the gateway's container by the host side (stage K)")
    r = sub.add_parser("rotate-secrets", help="new secrets for the assistant's profiles (in the gateway's container); "
                       "then restart the gateway and the profiles")
    r.add_argument("--assistant-keys", type=Path, default=Path("/run/pda-assistant"))
    args = parser.parse_args(argv)
    # pda.release's one shared check, for every subcommand (DR-130)
    from pda import release

    problem = release.gate("gateway", args.command, args)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    if args.command == "rotate-secrets":
        from gateway import assistant_api

        renewed = assistant_api.rotate(args.assistant_keys)
        for name in renewed:
            print(f"rotate-secrets: {name} made anew")
        if not renewed:
            print("rotate-secrets: no assistant profile's secrets here (the assistant is not set up)")
            return 0
        print("rotate-secrets: now restart the gateway and the assistant's profiles (deploy/README.md, \"Rotating "
              "the services' secrets\"); the connector's secret is made anew at each start of the gateway")
        return 0
    if args.command == "act-link":
        from gateway import act_link
        return act_link.link_main()
    if args.command == "serve":
        return serve(args)
    if args.command == "health":
        return health(args.api, args.token_file)
    if args.command == "conformance":
        from gateway import conformance
        return conformance.control(args.action, args.values, args.api, args.token_file)
    from gateway import stdio
    return stdio.run(args.caller, args.api, args.token_file, args.demo_only)


if __name__ == "__main__":
    sys.exit(main())
