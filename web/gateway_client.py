"""The page's server's way to the gateway: its page listener (gateway/page_api.py), JSON over HTTP on
the internal network the two share alone, with the token the gateway made at its start (read from
the volume they alone mount, again at each request, so a restarted gateway's new token is used).

A page's server in development mode (dev=True) says so on every request (`X-Ark-Page-Dev: 1`), and a
gateway serving the user's own store refuses it (DR-33); `mode()` asks the gateway which store it
serves, so the page's server can refuse to start beside one serving the user's own.

The demo page (`--demo-local`, deploy/compose.page-demo.yaml) has an ordinary network for its published
port, where Docker's name server asks the outside for a name it does not hold: while the gateway is down, a
machine on the LAN calling itself `gateway-for-page` would be sent the gateway's token and the page's
requests. So there (on_link=True) the name is resolved at each request and every address it gives must be on
a network this container is directly on (its route table), never this machine and never a network's first
address, as the store's address is judged (store/db.py, `vetted_store_host`); the connection goes to that
address itself (DR-193).
"""

from __future__ import annotations

import http.client
import json
import socket
import sys
from pathlib import Path
from urllib.parse import urlsplit

TIMEOUT = 10


class GatewayError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


def _resolve(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]


def _route_gateways(routes: Path) -> set | None:
    """The addresses this container's IPv4 routes go through (the default route's: the bridge of its way out);
    None where the table cannot be read."""
    import ipaddress

    try:
        lines = routes.read_text(encoding="ascii").splitlines()[1:]
    except OSError:
        return None
    hops = set()
    for line in lines:
        fields = line.split()
        if len(fields) >= 8 and int(fields[2], 16) != 0:
            hops.add(ipaddress.IPv4Address(bytes.fromhex(fields[2])[::-1]))
    return hops


def on_link_address(host: str, *, resolver=_resolve, routes: Path | None = None, routes6: Path | None = None) -> str:
    """The address to reach the gateway at, when every address `host` resolves to is on a network this
    container is directly on, is not on the network a route leaves through nor a route's gateway (the way
    out, and its bridge: this machine's) and does not reach this machine; GatewayError(503, "no-gateway") otherwise, and where the route tables
    cannot be read (fails closed: the demo page runs in its container alone)."""
    from pda import addresses
    from store.db import ROUTES, connected_networks

    try:
        found = [addresses.parse(a.split("%", 1)[0]) for a in resolver(host)]
    except (OSError, UnicodeError):
        raise GatewayError(503, "no-gateway") from None
    networks = connected_networks(routes or ROUTES, routes6)
    hops = _route_gateways(routes or ROUTES)
    if not found or networks is None or hops is None or any(ip is None for ip in found):
        raise GatewayError(503, "no-gateway")
    # The network a route leaves through (the page's way out, `page-demo`) is where an answer from outside could
    # point, and its first address is this machine's bridge: never there. The internal networks (`gateway-page`,
    # `store`) have no bridge address (inhibit_ipv4), so Docker gives their first address to a container, the
    # gateway's included (DR-193, amended).
    outward = [n for n in networks if any(h.version == n.version and h in n for h in hops)]
    for ip in found:
        home = [n for n in networks if n.version == ip.version and ip in n]
        if (addresses.reaches_this_machine(ip) or ip.is_multicast or not home or ip in hops
                or any(ip in n for n in outward)
                or (ip.version == 6 and any(ip == n.network_address + 1 for n in home))):
            sys.stderr.write("page: the gateway's name resolved off the networks this container is on: not reached\n")
            raise GatewayError(503, "no-gateway")
    return str(found[0])


class GatewayClient:
    def __init__(self, base_url: str, token_file: Path, timeout: float = TIMEOUT, *, dev: bool = False,
                 on_link: bool = False, resolver=_resolve, routes: Path | None = None):
        url = urlsplit(base_url)
        if url.scheme != "http" or not url.hostname:
            raise ValueError("page: the gateway's address must be http://name:port on the internal network")
        self.host, self.port, self.token_file, self.timeout = url.hostname, url.port or 80, Path(token_file), timeout
        self.dev = dev
        self.on_link, self._resolver, self._routes = on_link, resolver, routes

    def mode(self) -> str | None:
        """The store the gateway serves ("own" or "demo"), or None when it cannot be told."""
        try:
            found = self.request("GET", "/v1/health")
        except GatewayError:
            return None
        mode = found.get("mode") if isinstance(found, dict) else None
        return mode if mode in ("own", "demo") else None

    def request(self, method: str, path: str, body: dict | None = None, *, timeout: float | None = None):
        """The gateway's JSON answer; GatewayError with its status and code otherwise (503
        `no-gateway` when it cannot be reached or its token cannot be read)."""
        try:
            token = self.token_file.read_text(encoding="ascii").strip()
        except OSError:
            raise GatewayError(503, "no-gateway") from None
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        if self.dev:
            headers["X-Ark-Page-Dev"] = "1"
        if data is not None:
            headers["Content-Type"] = "application/json"
        target = self.host
        if self.on_link:
            target = on_link_address(self.host, resolver=self._resolver, routes=self._routes)
            headers["Host"] = f"{self.host}:{self.port}"
        conn = http.client.HTTPConnection(target, self.port, timeout=timeout or self.timeout)
        try:
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
            raw = resp.read(4_000_000)
            status = resp.status
        except OSError:
            raise GatewayError(503, "no-gateway") from None
        finally:
            conn.close()
        try:
            found = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise GatewayError(502, "bad-gateway") from None
        if status != 200:
            code = found.get("error") if isinstance(found, dict) and isinstance(found.get("error"), str) else "failed"
            raise GatewayError(status, code)
        return found
