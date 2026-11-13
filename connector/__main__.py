"""The connector's command.

    python -m connector serve --public-url https://<name> [--port 7440] [--state-dir /state]
                              [--gateway http://gateway-for-connector:7414]
                              [--secret-file /run/pda-connector/secret] [--caller claude]
                              [--trusted-proxy <address or network>]...

In compose (deploy/compose.connector.yaml) it runs in its own container, on the `connector`
network (internal) with the gateway alone, as an unprivileged user with a read-only file system:
its state (clients and hashed tokens) in its own volume, the gateway's secret read-only from the
volume the two share. It needs no database credential and holds none. `--public-url` is the
address callers reach it at (Part I's tunnel: https, the connector's own name); plain http is
taken on 127.0.0.1 alone, for tests (the local override publishes there). `--trusted-proxy`
(default: PDA_CONNECTOR_TRUSTED_PROXIES, comma-separated, from connector.trusted_proxies) names the
proxies whose X-Forwarded-For the rate limits believe; none by default.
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m connector", description="The Ark's internet-facing connector.")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("serve", help="serve MCP and OAuth behind the guards")
    s.add_argument("--public-url", required=True)
    s.add_argument("--bind", default="0.0.0.0", help="the address inside the container (its internal network)")
    s.add_argument("--port", type=int, default=PORT)
    s.add_argument("--state-dir", type=Path, default=Path("/state"))
    s.add_argument("--gateway", default="http://gateway-for-connector:7414")
    s.add_argument("--secret-file", type=Path, default=Path("/run/pda-connector/secret"))
    s.add_argument("--caller", default="claude", help="the caller a sign-in enrols (the settings' outside caller)")
    s.add_argument("--trusted-proxy", action="append", help="a proxy whose X-Forwarded-For is believed (default: "
                   "PDA_CONNECTOR_TRUSTED_PROXIES, comma-separated; none)")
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

    public = check_public(args.public_url)
    built = build_app(public, args.caller, GatewayLink(args.gateway, args.secret_file),
                      Store(args.state_dir / "connector.sqlite"), trusted_proxies=trusted)
    print(f"connector: serving {public} on {args.bind}:{args.port}, as {args.caller}", file=sys.stderr, flush=True)
    # No access log (its lines carry query strings); no Server or Date header; headers capped at 16 KB.
    uvicorn.Server(uvicorn.Config(built.app, host=args.bind, port=args.port, access_log=False, server_header=False,
                                  date_header=False, log_level="warning", lifespan="on", timeout_keep_alive=15,
                                  timeout_graceful_shutdown=2, limit_concurrency=200,
                                  h11_max_incomplete_event_size=16_384, proxy_headers=False)).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
