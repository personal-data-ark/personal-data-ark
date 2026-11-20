"""The connector's command.

    python -m connector serve --public-url https://<name> [--port 7440] [--state-dir /state]
                              [--gateway http://gateway-for-connector:7414]
                              [--secret-file /run/pda-connector/secret] [--caller claude]
                              [--trusted-proxy <address or network>]...
                              [--conformance-caller ID]...

In compose (deploy/compose.connector.yaml) it runs in its own container, on the `connector`
network (internal) with the gateway alone, as an unprivileged user with a read-only file system:
its state (clients and hashed tokens) in its own volume, the gateway's secret read-only from the
volume the two share. It needs no database credential and holds none. `--public-url` is the
address callers reach it at (Part I's tunnel: https, the connector's own name); plain http is
taken on 127.0.0.1 alone, for tests (the local override publishes there). `--trusted-proxy`
(default: PDA_CONNECTOR_TRUSTED_PROXIES, comma-separated, from connector.trusted_proxies) names the
proxies whose X-Forwarded-For the rate limits believe; none by default. An https public address
needs one (DR-41): behind a tunnel every caller would otherwise be the tunnel's one address, sharing
one rate limit, and the spike close could never fire. The exceptions: plain http on 127.0.0.1 (the
local test override) and the placeholder under `.invalid` (no one reaches it; the guard answers no
other name), which in turn takes no trusted proxy (a tunnel without its public address set). `--conformance-caller` (default:
PDA_CONNECTOR_CONFORMANCE_CALLERS, comma-separated; only deploy/compose.conformance.yaml sets it)
adds the conformance suite's client for that fixture caller, served only while the gateway's
conformance mode is on (stage H2, DR-46). The dev override's connector (plain http on 127.0.0.1) also lists the
demo's mock AI (`DEMO_MOCK`, DR-209), which `python -m demo.narrate` signs in with; any other connector never does
(`providers_for`).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from urllib.parse import urlparse

PORT = 7440


def check_public(url: str) -> str:
    p = urlparse(url)
    if p.path not in ("", "/") or p.query or p.fragment or p.username or p.password or not p.hostname:
        raise SystemExit("connector: --public-url is the address alone (scheme and name), with no path")
    if p.scheme != "https" and not (p.scheme == "http" and p.hostname == "127.0.0.1"):
        raise SystemExit("connector: --public-url must be https (plain http on 127.0.0.1 alone, for tests)")
    return url.rstrip("/")


def check_proxies(public: str, trusted: tuple) -> None:
    """An https public address needs a trusted proxy (the tunnel's sidecar); the placeholder takes none."""
    host = (urlparse(public).hostname or "").lower()
    placeholder = host == "invalid" or host.endswith(".invalid")
    if urlparse(public).scheme == "https" and not placeholder and not trusted:
        raise SystemExit("connector: an https public address needs connector.trusted_proxies (the tunnel's "
                         "sidecar, set by deploy/compose.funnel.yaml): without it every caller counts as the "
                         "tunnel's one address (DR-41)")
    if placeholder and trusted:
        raise SystemExit("connector: a tunnel's proxy is trusted but the public address is the placeholder: set "
                         "tunnel.tailnet in settings.yaml and write deploy/.env (deploy/README.md, \"The connector "
                         "on the internet\")")


def is_dev(public: str) -> bool:
    """Plain http (on 127.0.0.1 alone, check_public): the dev override, deploy/compose.connector-dev.yaml."""
    return urlparse(public).scheme == "http"


def providers_for(public: str, fixture_callers=()) -> tuple:
    """The clients this connector lists: `PROVIDERS`; the demo's mock AI for the dev override's connector alone (plain
    http on 127.0.0.1, which starts only beside a gateway serving the made-up life: DR-209); and the conformance
    suite's clients named."""
    from connector.oauth import DEMO_MOCK, PROVIDERS, conformance_providers

    found = urlparse(public)
    dev = found.scheme == "http" and found.hostname == "127.0.0.1"
    return PROVIDERS + ((DEMO_MOCK,) if dev else ()) + conformance_providers(fixture_callers)


def check_dev(link, tries: int = 15, pause: float = 2.0) -> None:
    """The dev override's connector serves the made-up life alone: it starts only beside a gateway that
    answers that it serves the made-up life (as the page's dev override, DR-33), and that gateway is
    the only kind that answers it (the link says it is a dev connector on every request)."""
    import asyncio
    import time

    from connector.link import LinkError

    for _ in range(tries):
        try:
            found = asyncio.run(link.health())
        except LinkError:
            time.sleep(pause)
            continue
        if found.get("mode") == "demo":
            return
        raise SystemExit("connector: plain http (the dev override) serves the made-up life alone, and this gateway "
                         "serves your own store: refused (DR-33)")
    raise SystemExit("connector: plain http (the dev override) needs the gateway to say it serves the made-up life, "
                     "and the gateway could not be asked")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m connector", description="The Ark's internet-facing connector.")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("serve", help="serve MCP and OAuth behind the guards")
    s.add_argument("--public-url", required=True)
    s.add_argument("--bind", default="0.0.0.0", help="the address inside the container (its internal network)")  # nosec B104  # inside its container, on its internal network alone (DR-41)
    s.add_argument("--port", type=int, default=PORT)
    s.add_argument("--state-dir", type=Path, default=Path("/state"))
    s.add_argument("--gateway", default="http://gateway-for-connector:7414")
    s.add_argument("--secret-file", type=Path, default=Path("/run/pda-connector/secret"))
    s.add_argument("--caller", default="claude", help="the caller a sign-in enrols (the settings' outside caller)")
    s.add_argument("--trusted-proxy", action="append", help="a proxy whose X-Forwarded-For is believed (default: "
                   "PDA_CONNECTOR_TRUSTED_PROXIES, comma-separated; none)")
    s.add_argument("--conformance-caller", action="append", help="a conformance fixture caller whose client is added "
                   "(default: PDA_CONNECTOR_CONFORMANCE_CALLERS, comma-separated; none)")
    args = parser.parse_args(argv)
    import os

    from connector.guard import trusted_networks

    proxies = args.trusted_proxy or [x for x in os.environ.get("PDA_CONNECTOR_TRUSTED_PROXIES", "").split(",") if x.strip()]
    try:
        trusted = trusted_networks(proxies)
    except ValueError:
        raise SystemExit("connector: a trusted proxy must be an IP address or network") from None

    import uvicorn

    from connector.app import build_app
    from connector.link import GatewayLink
    from connector.store import Store

    fixture_callers = args.conformance_caller or [
        x.strip() for x in os.environ.get("PDA_CONNECTOR_CONFORMANCE_CALLERS", "").split(",") if x.strip()]

    public = check_public(args.public_url)
    check_proxies(public, trusted)
    if is_dev(public):
        check_dev(GatewayLink(args.gateway, args.secret_file, dev=True, public=public))
    built = build_app(public, args.caller, GatewayLink(args.gateway, args.secret_file, dev=is_dev(public), public=public),
                      Store(args.state_dir / "connector.sqlite"), trusted_proxies=trusted,
                      providers=providers_for(public, fixture_callers))
    print(f"connector: serving {public} on {args.bind}:{args.port}, as {args.caller}", file=sys.stderr, flush=True)
    if is_dev(public):
        print("connector: the demo's mock AI may sign in too (the dev override, beside the made-up life alone)",
              file=sys.stderr, flush=True)
    if fixture_callers:
        print(f"connector: the conformance suite's clients for {', '.join(fixture_callers)}, while the gateway's "
              "conformance mode is on", file=sys.stderr, flush=True)
    # No access log (its lines carry query strings); no Server or Date header; headers capped at 16 KB.
    uvicorn.Server(uvicorn.Config(built.app, host=args.bind, port=args.port, access_log=False, server_header=False,
                                  date_header=False, log_level="warning", lifespan="on", timeout_keep_alive=15,
                                  timeout_graceful_shutdown=2, limit_concurrency=200,
                                  h11_max_incomplete_event_size=16_384, proxy_headers=False)).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
