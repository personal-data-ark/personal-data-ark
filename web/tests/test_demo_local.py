"""The demo page (`--demo-local`; docs/designs/install.md, section 4.2 and Part 3.1; DR-191, DR-193), in process
and with no store or Docker: the server on 127.0.0.1 with a stand-in for the demo's gateway. A request with no
identity header is the demo's owner and any other identity is refused; another Host is refused; a change without
the page's header, without an Origin or with another Origin is refused before it reaches the gateway; reads and
changes that pass reach the gateway as a development page's. The server refuses `--mode own`, a gateway whose
health is `own` or absent, and no gateway at all, before the store is asked; and the gateway's name must resolve
on a network the page's container is directly on, so a machine on the LAN taking the name is never reached.
Every peer but the one its published port's connections come from (its network's gateway, from its route table)
is refused before anything else, and every peer where that cannot be told (DR-195); the Host is the published
address alone (DR-196); the server's own guard wants the gateway client's on-link check (DR-193)."""

from __future__ import annotations

import contextlib
import http.client
import json
import threading
from dataclasses import replace
from pathlib import Path

import pytest

from pda import names
from web import gateway_client, server
from web.__main__ import main as web_main
from web.gateway_client import GatewayClient, GatewayError, on_link_address
from web.tests.conftest import Client

REPO = Path(__file__).resolve().parents[2]
CALLER = "/api/callers/nobody"


class StandInGateway:
    """The demo's gateway as the page's server sees it: its health, and each request recorded."""

    def __init__(self, mode: str | None = "demo", dev: bool = True, on_link: bool = True):
        self.health, self.dev, self.on_link, self.seen = mode, dev, on_link, []

    def mode(self):
        return self.health

    def request(self, method, path, body=None, *, timeout=None):
        self.seen.append((method, path, body))
        if path.startswith("/v1/page/callers/"):
            raise GatewayError(404, "not-found")   # the gateway's own answer: the change reached it
        if path.startswith("/v1/page/cards"):
            return {"cards": []}
        return {"answered": path}


def _never(*args, **kwargs):
    raise AssertionError("the store is never asked here")


def _config(**changes) -> server.Config:
    shown = server.page_names(names.load(REPO / "names.example.yaml"))
    base = server.Config(owner=server.DEMO_OWNER, names=shown, connect=_never, mode="demo", dev=True,
                         demo_local=True, gateway=StandInGateway(), trusted_peers=("10.9.9.9",),
                         today="2026-10-05", dist=REPO / "build" / "no-such-dist",
                         demo_peer="127.0.0.1")   # the tests' requests come from this machine's loopback
    return replace(base, **changes)


@pytest.fixture
def demo_page():
    started = []

    def make(listen="127.0.0.1", **changes):
        httpd = server.PageServer((listen, 0), _config(**changes))
        port = httpd.server_address[1]
        httpd.config = replace(httpd.config, hosts=(f"127.0.0.1:{port}", f"localhost:{port}"))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        started.append(httpd)
        return Client(port), httpd.config.gateway

    yield make
    for httpd in started:
        httpd.shutdown()
        httpd.server_close()


def _origin(client: Client, host: str = "127.0.0.1") -> list[tuple[str, str]]:
    return [("Origin", f"http://{host}:{client.port}")]


# --- who is admitted --------------------------------------------------------------------------------------------

def test_a_request_with_no_identity_header_is_the_demos_owner(demo_page):
    client, _ = demo_page()
    reply = client.get("/api/session", login=None)
    assert reply.status == 200
    assert reply.json["owner"] == server.DEMO_OWNER and reply.json["mode"] == "demo"
    assert client.get("/api/session", login=server.DEMO_OWNER).status == 200
    assert client.get("/api/session", login="DEMO-OWNER").status == 200       # ASCII case alone, as every login


@pytest.mark.parametrize("headers", [
    [("Tailscale-User-Login", "owner@example.org")],
    [("Tailscale-User-Login", "someone-else@example.org")],
    [("Tailscale-User-Login", "")],
    [("Tailscale-User-Login", server.DEMO_OWNER), ("Tailscale-User-Login", server.DEMO_OWNER)],
    [("Tailscale-User-Login", server.DEMO_OWNER), ("Tailscale-User-Login", "someone-else@example.org")],
    [("Tailscale-User-Login", "d\xe9mo-owner")],                        # not ASCII: never a match
], ids=["owner-login", "another", "empty", "two-of-the-demo-owner", "two", "not-ascii"])
def test_any_identity_header_but_the_demo_owners_is_refused(demo_page, headers):
    client, gateway = demo_page()
    for path in ("/api/session", "/api/domains", "/"):
        reply = client.get(path, login=None, headers=headers)
        assert reply.status == 403 and reply.json["error"] == "not-the-owner", (path, headers)
    assert gateway.seen == []


def test_another_host_is_refused(demo_page):
    client, gateway = demo_page()
    port = client.port
    assert client.get("/api/session", login=None, headers=[("Host", f"localhost:{port}")]).status == 200
    for host in ("rebound.example", f"rebound.example:{port}", "127.0.0.1:1", f"127.0.0.2:{port}",
                 f"ark-page.example-tailnet.ts.net:{port}", ""):
        reply = client.get("/api/domains", login=None, headers=[("Host", host)])
        assert reply.status == 403 and reply.json["error"] == "not-this-host", host
    reply = client.get("/api/domains", login=None, headers=[("Host", "rebound.example"),
                                                             ("X-Forwarded-Host", f"127.0.0.1:{port}")])
    assert reply.status == 403
    reply = client.get("/api/domains", login=None, headers=[("X-Forwarded-Host", "rebound.example")])
    assert reply.status == 403
    assert gateway.seen == []


# --- changes ----------------------------------------------------------------------------------------------------

def test_a_change_from_the_page_reaches_the_gateway_as_the_demos_owner(demo_page):
    client, gateway = demo_page()
    reply = client.patch(CALLER, {"on": True}, login=None, headers=_origin(client))
    assert reply.status == 404 and reply.json["error"] == "not-found"            # the gateway's own answer
    assert gateway.seen == [("PATCH", "/v1/page/callers/nobody", {"on": True})]
    reply = client.patch(CALLER, {"on": True}, login=None, headers=[*_origin(client, "localhost"),
                                                                     ("Sec-Fetch-Site", "same-origin")])
    assert reply.status == 404 and len(gateway.seen) == 2


@pytest.mark.parametrize("case", ["no-page-header", "no-origin", "other-origin", "null-origin", "other-port",
                                  "cross-site", "not-json"])
def test_a_change_without_the_pages_header_or_with_another_origin_is_refused(demo_page, case):
    client, gateway = demo_page()
    port = client.port
    headers = {"no-origin": [], "other-origin": [("Origin", "http://rebound.example")],
               "null-origin": [("Origin", "null")], "other-port": [("Origin", "http://127.0.0.1:1")],
               "cross-site": [*_origin(client), ("Sec-Fetch-Site", "cross-site")]}.get(case, _origin(client))
    if case == "no-page-header":
        reply = client.request("PATCH", CALLER, body={"on": True}, login=None, write_headers=False,
                               headers=[*headers, ("Content-Type", "application/json")])
    elif case == "not-json":
        reply = client.request("PATCH", CALLER, body={"on": True}, login=None, write_headers=False,
                               headers=[*headers, ("Content-Type", "text/plain"), ("X-Ark-Request", "page")])
    else:
        reply = client.patch(CALLER, {"on": True}, login=None, headers=headers)
    assert reply.status == (415 if case == "not-json" else 403), (case, port)
    assert reply.json["error"] == ("json-only" if case == "not-json" else "not-from-the-page")
    assert gateway.seen == []


def test_every_write_route_wants_the_origin_before_anything_is_done(demo_page):
    client, gateway = demo_page()
    for method, path, body in (("POST", "/api/errands", {"title": "x"}), ("PATCH", "/api/errands/1", {"state": "done"}),
                               ("POST", "/api/chat", {"messages": []}), ("PATCH", "/api/connector", {"on": False}),
                               ("POST", "/api/cards/c-0123456789abcdef/answer", {"answer": "not-this-time"}),
                               ("POST", "/api/vm", {"action": "start"}),
                               ("POST", "/api/push/subscribe", {"endpoint": "x"})):
        reply = client.request(method, path, body=body, login=None)
        assert reply.status == 403 and reply.json["error"] == "not-from-the-page", path
    assert gateway.seen == []                                     # and the store was never asked (_never)


def test_approvals_domains_chat_and_the_log_are_the_gateways(demo_page):
    client, gateway = demo_page()
    for path in ("/api/cards", "/api/domains", "/api/log", "/api/connector"):
        assert client.get(path, login=None).status == 200, path
    assert client.post("/api/chat", {"messages": [{"role": "user", "text": "hi"}]}, login=None,
                       headers=_origin(client)).status == 200
    assert [p for _, p, _ in gateway.seen] == ["/v1/page/cards?state=all", "/v1/page/domains", "/v1/page/log?most=50",
                                               "/v1/page/connector", "/v1/page/chat"]


# --- what the server is given -----------------------------------------------------------------------------------

@pytest.mark.parametrize("changes, said", [
    ({"mode": "own"}, "made-up life"),
    ({"dev": False}, "development mode on the made-up life"),
    ({"gateway": None}, "needs the demo's gateway"),
    ({"gateway": StandInGateway(dev=False)}, "as a development page"),
    ({"owner": "owner@example.org"}, "demo's owner alone"),
    ({"owner": None}, "demo's owner alone"),
    ({"vm": object()}, "never the VM's link"),
    ({"gateway": StandInGateway(on_link=False)}, "only on its own networks"),      # the review, L3 (DR-193)
    ({"demo_peer": "0.0.0.0"}, "peer is `gateway` or one address"),
    ({"demo_peer": "224.0.0.1"}, "peer is `gateway` or one address"),
    ({"demo_peer": "page-for-demo"}, "peer is `gateway` or one address"),
])
def test_the_server_refuses_a_demo_page_off_its_rules(changes, said):
    with pytest.raises(ValueError, match=said):
        server.PageServer(("127.0.0.1", 0), _config(**changes))


def test_the_flag_changes_nothing_off_the_demo_page(demo_page):
    """A page that is not the demo page still wants an identity header: none is 401, as before (DR-33's
    second layer for the user's own page is not touched)."""
    client, _ = demo_page(demo_local=False, owner="owner@example.org")
    assert client.get("/api/session", login=None).status == 401
    assert client.get("/api/session", login="owner@example.org").status == 200
    # and with no Origin, a change of a development page is still let through to its gateway, as before
    reply = client.patch(CALLER, {"on": True}, login="owner@example.org")
    assert reply.status == 404


# --- the entry point: refused before the store ------------------------------------------------------------------

@pytest.fixture
def no_store(monkeypatch):
    from store import db

    monkeypatch.setattr(db, "connect_service", _never)


@pytest.mark.parametrize("argv, env", [
    (["serve", "--demo-local", "--mode", "own"], {}),
    (["serve", "--mode", "own"], {"PDA_PAGE_DEMO_LOCAL": "1"}),
    (["serve", "--demo-local"], {"PDA_PAGE_MODE": "own"}),
], ids=["flag", "environment", "mode-from-environment"])
def test_the_demo_page_refuses_mode_own(argv, env, monkeypatch, capsys, no_store):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert web_main([*argv, "--gateway", "http://gateway-for-page:7411"]) == 2
    assert "the demo page (--demo-local, PDA_PAGE_DEMO_LOCAL) serves the made-up life alone" in capsys.readouterr().err


@pytest.mark.parametrize("health", ["own", "unmarked", None])
def test_the_demo_page_refuses_a_gateway_whose_health_is_not_demo(health, monkeypatch, capsys, no_store):
    asked = []

    def mode(self):
        asked.append((self.dev, self.on_link))
        return health

    monkeypatch.setattr(GatewayClient, "mode", mode)
    assert web_main(["serve", "--demo-local", "--mode", "demo", "--gateway", "http://gateway-for-page:7411"]) == 2
    err = capsys.readouterr().err
    assert "reaches the demo's gateway alone, and this one answers" in err and (health or "nothing") in err
    assert asked == [(True, True)]           # asked as a development page's, its name vetted on the network


def test_the_demo_page_refuses_no_gateway_and_another_owner(monkeypatch, capsys, no_store):
    monkeypatch.delenv("PDA_PAGE_GATEWAY", raising=False)
    assert web_main(["serve", "--demo-local", "--mode", "demo"]) == 2
    assert "none is named" in capsys.readouterr().err
    assert web_main(["serve", "--demo-local", "--mode", "demo", "--owner", "you@example.org",
                     "--gateway", "http://gateway-for-page:7411"]) == 2
    assert "admits the demo's owner alone" in capsys.readouterr().err
    monkeypatch.setenv("PDA_PAGE_VM_LINK", "1")
    assert web_main(["serve", "--demo-local", "--mode", "demo", "--gateway", "http://gateway-for-page:7411"]) == 2
    assert "never started in development mode" in capsys.readouterr().err


def test_the_demo_page_starts_with_its_rules_beside_the_demos_gateway(monkeypatch, tmp_path, capsys):
    """With the gateway's token mounted (the demo page keeps it, unlike the dev override) and the gateway
    answering demo: the server is made with demo-local's rules and the page's dev role's store."""
    from store import db
    from web import __main__ as page_main

    made = {}

    class Made:
        demo_peer = None          # no route table here: the real server would refuse every peer

        def __init__(self, address, config):
            made["address"], made["config"] = address, config

        def serve_forever(self):
            return None

        def server_close(self):
            return None

    @contextlib.contextmanager
    def connect(*args, **kwargs):
        made["store"] = args[1]
        yield object()

    monkeypatch.setattr(GatewayClient, "mode", lambda self: "demo")
    monkeypatch.setattr(db, "connect_service", connect)
    monkeypatch.setattr(page_main, "check_target", lambda conn, **kw: None)
    monkeypatch.setattr(page_main, "gateway_token_mounted", lambda token_file=None: True)
    monkeypatch.setattr(server, "PageServer", Made)
    for name in ("PDA_PAGE_PORT", "PDA_PAGE_DEMO_PEER"):
        monkeypatch.delenv(name, raising=False)
    argv = ["serve", "--demo-local", "--mode", "demo", "--listen", "page-for-demo", "--port", "8080",
            "--gateway", "http://gateway-for-page:7411", "--approval-key-dir", str(tmp_path / "key")]
    assert web_main(argv) == 0
    config = made["config"]
    assert made["address"] == ("page-for-demo", 8080) and made["store"] == "store_demo"
    assert config.demo_local and config.dev and config.mode == "demo" and config.owner == server.DEMO_OWNER
    assert config.gateway.dev and config.gateway.on_link and config.vm is None
    # the published address alone (the review, L4; DR-196): ports.page_dev, never 8080 inside nor the dev server's
    assert config.hosts == ("127.0.0.1:7403", "localhost:7403")
    assert config.demo_peer == server.DEMO_PEER_GATEWAY
    said = capsys.readouterr()
    assert "DEMO PAGE: any program on this machine is the demo's owner" in said.out
    assert "EVERY REQUEST IS REFUSED" in said.err                     # it fails closed, and says so
    monkeypatch.setenv("PDA_PAGE_PORT", "7499")
    monkeypatch.setenv("PDA_PAGE_DEMO_PEER", "172.30.0.1")
    assert web_main(argv) == 0
    assert made["config"].hosts == ("127.0.0.1:7499", "localhost:7499")
    assert made["config"].demo_peer == "172.30.0.1"
    assert web_main([*argv, "--demo-peer", "10.0.0.7"]) == 0 and made["config"].demo_peer == "10.0.0.7"
    capsys.readouterr()
    # the dev override's page is still refused where the gateway's token is mounted
    assert web_main(["serve", "--dev", "--mode", "demo"]) == 2


# --- the gateway's name, on the page's own networks (DR-193) ----------------------------------------------------

ROUTE_HEADER = "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"


def _hex(address: str) -> str:
    return bytes(int(p) for p in address.split("."))[::-1].hex().upper()


@pytest.fixture
def routes(tmp_path):
    """A demo page's route table: `gateway-page` (172.21.0.0/16, internal) and `page-demo` (172.30.0.0/16, its
    way out, with the default route through 172.30.0.1)."""
    path = tmp_path / "route"
    path.write_text(ROUTE_HEADER
                    + f"eth2\t00000000\t{_hex('172.30.0.1')}\t0003\t0\t0\t0\t00000000\t0\t0\t0\n"
                    + f"eth0\t{_hex('172.21.0.0')}\t00000000\t0001\t0\t0\t0\t{_hex('255.255.0.0')}\t0\t0\t0\n"
                    + f"eth2\t{_hex('172.30.0.0')}\t00000000\t0001\t0\t0\t0\t{_hex('255.255.0.0')}\t0\t0\t0\n",
                    encoding="ascii")
    (tmp_path / "ipv6_route").write_text("", encoding="ascii")
    return path


def _resolver(*found):
    def resolve(name):
        if not found:
            raise OSError("no such name")
        return list(found)
    return resolve


@pytest.mark.parametrize("address", [
    "172.21.0.3",
    "172.21.0.1",     # the internal network has no bridge address (inhibit_ipv4): Docker gives its first to a container
])
def test_the_gateways_name_on_the_pages_network_passes(routes, address):
    assert on_link_address("gateway-for-page", resolver=_resolver(address), routes=routes) == address


@pytest.mark.parametrize("found", [
    ("192.168.1.50",),                 # a machine on the LAN calling itself gateway-for-page
    ("203.0.113.14",),                 # the internet
    ("172.30.0.1",),                   # the way out's bridge: this machine's
    ("172.30.0.7",),                   # on the way out's network (page-demo), where an outside answer could point
    ("127.0.0.1",), ("0.0.0.0",), ("::1",), ("169.254.1.1",), ("224.0.0.1",),
    ("172.21.0.3", "192.168.1.50"),    # every address must pass
    (),                                # does not resolve
    ("not-an-address",),
], ids=lambda f: "+".join(f) or "unresolved")
def test_the_gateways_name_off_the_pages_networks_is_never_reached(routes, found, capsys):
    with pytest.raises(GatewayError) as refused:
        on_link_address("gateway-for-page", resolver=_resolver(*found), routes=routes)
    assert (refused.value.status, refused.value.code) == (503, "no-gateway")


def test_with_no_route_table_the_gateway_is_never_reached(tmp_path):
    with pytest.raises(GatewayError):
        on_link_address("gateway-for-page", resolver=_resolver("172.21.0.3"), routes=tmp_path / "missing")


def test_the_client_connects_to_the_vetted_address_with_the_gateways_name_as_host(routes, tmp_path, monkeypatch):
    token = tmp_path / "page.token"
    token.write_text("made-up-token", encoding="ascii")
    opened = []

    class Connection:
        def __init__(self, host, port, timeout):
            opened.append((host, port))

        def request(self, method, path, body=None, headers=None):
            opened.append(dict(headers))

        def getresponse(self):
            class Response:
                status = 200

                def read(self, most):
                    return json.dumps({"ok": True, "mode": "demo"}).encode()
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(gateway_client.http.client, "HTTPConnection", Connection)
    client = GatewayClient("http://gateway-for-page:7411", token, dev=True, on_link=True,
                           resolver=_resolver("172.21.0.3"), routes=routes)
    assert client.mode() == "demo"
    assert opened[0] == ("172.21.0.3", 7411)
    assert opened[1]["Host"] == "gateway-for-page:7411" and opened[1]["X-Ark-Page-Dev"] == "1"
    opened.clear()
    lan = GatewayClient("http://gateway-for-page:7411", token, dev=True, on_link=True,
                        resolver=_resolver("192.168.1.50"), routes=routes)
    assert lan.mode() is None and opened == []                  # no connection, no token sent
    # off the demo page, the name is passed to http.client as before
    GatewayClient("http://gateway-for-page:7411", token).mode()
    assert opened[0] == ("gateway-for-page", 7411) and "Host" not in opened[1]


# --- the one peer: the published port's (DR-195) ----------------------------------------------------------------

def test_a_peer_but_the_published_ports_is_refused_before_anything_else(demo_page, capsys):
    """A machine on the LAN routed to the container's address, or another container: whatever it sends (the
    page's Host, an Origin, the demo owner's header), it is refused with its own code, before the Host is
    looked at, and nothing reaches the gateway."""
    client, gateway = demo_page(demo_peer="127.0.0.9")
    port = client.port
    for method, path, headers in (("GET", "/api/session", []), ("GET", "/", []),
                                  ("GET", "/api/domains", [("Host", "rebound.example")]),
                                  ("GET", "/api/session", [("Tailscale-User-Login", server.DEMO_OWNER)]),
                                  ("PATCH", CALLER, _origin(client))):
        reply = client.request(method, path, login=None, headers=headers,
                               body={"on": True} if method == "PATCH" else None)
        assert reply.status == 403 and reply.json["error"] == "not-the-published-port", (method, path, port)
    assert gateway.seen == []
    assert "refused a peer off the published port (127.0.0.1)" in capsys.readouterr().err


def _route_table(tmp_path, *networks):
    path = tmp_path / "route"
    path.write_text(ROUTE_HEADER + "".join(
        f"eth{i}\t{_hex(net)}\t00000000\t0001\t0\t0\t0\t{_hex(mask)}\t0\t0\t0\n"
        for i, (net, mask) in enumerate(networks)), encoding="ascii")
    (tmp_path / "ipv6_route").write_text("", encoding="ascii")
    return path


@pytest.mark.parametrize("bound, expected", [
    ("172.30.0.5", "172.30.0.1"),          # on `page-demo`: its gateway, where docker-proxy connects from
    ("172.21.0.4", "172.21.0.1"),          # the network it is bound on, whichever that is
    ("::ffff:172.30.0.5", "172.30.0.1"),   # as an IPv4-mapped address
    ("0.0.0.0", None),                     # every address: no one network (so --listen 0.0.0.0 answers nobody)
    ("10.1.1.1", None),                    # on no network of the route table
    ("172.30.0.1", None),                  # the gateway's own address: never itself
    ("page-for-demo", None),               # not an address
])
def test_the_peer_is_the_gateway_of_the_network_the_page_is_bound_on(routes, bound, expected):
    assert server.demo_peer_address(bound, routes=routes) == expected


def test_the_peer_fails_closed_and_may_be_named(routes, tmp_path):
    assert server.demo_peer_address("172.30.0.5", routes=tmp_path / "missing" / "route") is None
    overlapping = _route_table(tmp_path, ("172.30.0.0", "255.255.0.0"), ("172.30.0.0", "255.255.255.0"))
    assert server.demo_peer_address("172.30.0.5", routes=overlapping) is None
    tiny = _route_table(tmp_path, ("172.30.0.4", "255.255.255.254"))
    assert server.demo_peer_address("172.30.0.5", routes=tiny) is None
    # named (PDA_PAGE_DEMO_PEER): that address alone, plain; never every address or a multicast group
    assert server.demo_peer_address("172.30.0.5", "192.168.65.1", routes=routes) == "192.168.65.1"
    assert server.demo_peer_address("0.0.0.0", "::ffff:172.30.0.1") == "172.30.0.1"
    for named in ("0.0.0.0", "::", "224.0.0.1", "any", ""):
        assert server.demo_peer_address("172.30.0.5", named, routes=routes) is None, named


def _from(source: str, listen: str, port: int, path: str = "/api/session") -> tuple[int, dict]:
    conn = http.client.HTTPConnection(listen, port, timeout=10, source_address=(source, 0))
    try:
        conn.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read())
    finally:
        conn.close()


def test_the_page_answers_its_networks_gateway_alone_worked_out_from_its_route_table(demo_page, tmp_path):
    """End to end on this machine's loopback, standing in for `page-demo`: the route table says 127.0.0.0/8, the
    page is bound on 127.0.0.2, so its peer is 127.0.0.1; a request from 127.0.0.1 is answered, one from 127.0.0.3
    is refused. Bound on the network's first address itself, or with no route table, it answers nobody."""
    loopback = _route_table(tmp_path, ("127.0.0.0", "255.0.0.0"))
    client, _ = demo_page(listen="127.0.0.2", demo_peer="gateway", routes=loopback)
    status, said = _from("127.0.0.1", "127.0.0.2", client.port)
    assert status == 200 and said["owner"] == server.DEMO_OWNER
    status, said = _from("127.0.0.3", "127.0.0.2", client.port)
    assert (status, said["error"]) == (403, "not-the-published-port")
    for changes in ({"routes": loopback}, {"routes": tmp_path / "missing" / "route"}):
        client, gateway = demo_page(demo_peer="gateway", **changes)            # bound on 127.0.0.1
        reply = client.get("/api/session", login=None)
        assert (reply.status, reply.json["error"]) == (403, "not-the-published-port"), changes
        assert gateway.seen == []
