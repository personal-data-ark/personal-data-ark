"""The page's gate beyond the sign-in: the host names it answers to (a website that rebinds its
own name to this machine is refused), development mode for the made-up life alone, logins
compared without ASCII case only, and connections that cannot hold the server's threads."""

from __future__ import annotations

import socket
import time

import pytest

from web import server
from web.__main__ import main as web_main
from web.__main__ import page_hosts

TAILNET = "ark-page.example-tailnet.ts.net"


def test_a_request_to_another_host_is_refused_even_from_the_sidecar(make_page, theme):
    client = make_page(theme, hosts=("ark-page.*.ts.net",))
    reply = client.get("/api/session", headers=[("Host", "rebound.example")])
    assert reply.status == 403 and reply.json["error"] == "not-this-host"
    # http.client sends Host 127.0.0.1:<port> by default: not the tailnet name either.
    assert client.get("/api/session").status == 403
    assert client.get("/api/session", headers=[("Host", TAILNET)]).status == 200
    assert client.get("/api/session", headers=[("Host", TAILNET + ":443")]).status == 200
    assert client.get("/api/session", headers=[("Host", "ark-page.a.b.ts.net")]).status == 403, "one label only"
    assert client.get("/api/session", headers=[("Host", "other.example-tailnet.ts.net")]).status == 403


def test_the_host_is_checked_and_a_forwarded_host_must_be_on_the_list_too(make_page, theme):
    client = make_page(theme, hosts=(TAILNET,))
    # As tailscale serve sends it: the browser's Host kept, X-Forwarded-Host set to the same.
    assert client.get("/api/session", headers=[("Host", TAILNET), ("X-Forwarded-Host", TAILNET)]).status == 200
    reply = client.get("/api/session", headers=[("Host", "page:8080"), ("X-Forwarded-Host", TAILNET)])
    assert reply.status == 403, "the Host itself must be on the list"
    reply = client.get("/api/session", headers=[("Host", TAILNET), ("X-Forwarded-Host", "rebound.example")])
    assert reply.status == 403, "a forwarded host, when sent, must be on the list too"
    reply = client.get("/api/session", headers=[("Host", TAILNET), ("X-Forwarded-Host", TAILNET),
                                                ("X-Forwarded-Host", TAILNET)])
    assert reply.status == 403, "one forwarded host at most"


def test_an_origin_off_the_allow_list_is_refused_even_when_it_matches_the_host(make_page, theme, clean_errands):
    client = make_page(theme, hosts=(TAILNET,))
    reply = client.post("/api/errands", {"title": "Rebound"},
                        headers=[("Host", TAILNET), ("Origin", "https://rebound.example")])
    assert reply.status == 403 and reply.json["error"] == "not-from-the-page"
    reply = client.post("/api/errands", {"title": "Rebound"},
                        headers=[("Host", "rebound.example"), ("X-Forwarded-Host", TAILNET),
                                 ("Origin", "http://rebound.example")])
    assert reply.status == 403
    reply = client.post("/api/errands", {"title": "From the page"},
                        headers=[("Host", TAILNET), ("Origin", f"https://{TAILNET}")])
    assert reply.status == 201


def test_development_mode_is_refused_for_the_users_own_store(make_page, theme):
    with pytest.raises(ValueError, match="made-up life"):
        make_page(theme, dev=True, mode="own")
    assert web_main(["serve", "--dev", "--mode", "own"]) == 2


def test_development_mode_is_refused_where_the_gateways_token_for_the_page_is(tmp_path, monkeypatch, capsys):
    """An old Docker Compose adds the dev override's volumes to the page's instead of replacing them:
    the gateway's token volume would still be there. Development mode refuses to start then."""
    from web import __main__ as page_main

    token = tmp_path / "page.token"
    assert page_main.gateway_token_mounted(str(token)) is False
    token.write_text("made-up", encoding="ascii")
    assert page_main.gateway_token_mounted(str(token)) is True
    monkeypatch.setattr(page_main, "gateway_token_mounted", lambda token_file=None: True)
    assert web_main(["serve", "--dev", "--mode", "demo"]) == 2
    assert "added the dev override's lists" in capsys.readouterr().err


def test_development_mode_answers_loopback_names_at_its_own_ports_alone(make_page, theme):
    client = make_page(theme, dev=True, mode="demo", trusted_peers=("10.9.9.9",))
    port = client.port
    client_hosts = (f"127.0.0.1:{port}", f"localhost:{port}")
    for host in client_hosts:
        assert client.get("/api/session", headers=[("Host", host)]).status == 200
    for host in ("rebound.example", f"rebound.example:{port}", "127.0.0.1:1", f"127.0.0.2:{port}"):
        reply = client.get("/api/session", headers=[("Host", host)])
        assert reply.status == 403 and reply.json["error"] == "not-this-host", host
    # In development nothing is the sidecar, so its forwarded host is never believed.
    reply = client.get("/api/session", headers=[("Host", "rebound.example"),
                                                ("X-Forwarded-Host", f"127.0.0.1:{port}")])
    assert reply.status == 403


def test_page_hosts(test_store, monkeypatch):
    settings = test_store.settings
    monkeypatch.delenv("PDA_PAGE_HOSTS", raising=False)
    monkeypatch.delenv("PDA_PAGE_HOSTNAME", raising=False)
    monkeypatch.delenv("PDA_PAGE_PORT", raising=False)
    assert page_hosts(settings, dev=False, port=8080) == (f"{settings.get('tunnel.page_hostname')}.*.ts.net",)
    assert page_hosts(settings, dev=False, port=8080, hosts=[TAILNET.upper()]) == (TAILNET,)
    monkeypatch.setenv("PDA_PAGE_HOSTS", f"{TAILNET},other.example")
    assert page_hosts(settings, dev=False, port=8080) == (TAILNET, "other.example")
    monkeypatch.setenv("PDA_PAGE_PORT", "7403")
    dev = page_hosts(settings, dev=True, port=8080)
    assert set(dev) == {f"{n}:{p}" for n in ("127.0.0.1", "localhost")
                        for p in (7403, 8080, settings.get("ports.page_vite"))}


def test_logins_compare_without_ascii_case_alone(make_page, theme):
    assert server.same_login("Owner@Example.org", "owner@example.org")
    kelvin = "K"  # KELVIN SIGN, which Unicode lower-cases to 'k'
    assert not server.same_login(f"{kelvin}im@example.org", "kim@example.org")
    assert not server.same_login("kim@example.org", f"{kelvin}im@example.org")
    client = make_page(theme, owner="kim@example.org")
    assert client.get("/api/session", login="KIM@example.org").status == 200
    # http.client sends headers as Latin-1, so the sign goes as its UTF-8 bytes, as a browser would.
    reply = client.get("/api/session", login=f"{kelvin}im@example.org".encode().decode("latin-1"))
    assert reply.status == 403 and reply.json["error"] == "not-the-owner"


def _open(port: int) -> socket.socket:
    sock = socket.create_connection(("127.0.0.1", port), timeout=5)
    return sock


def _closed_within(sock: socket.socket, seconds: float) -> bool:
    sock.settimeout(seconds)
    try:
        return sock.recv(1) == b""
    except socket.timeout:
        return False
    except OSError:
        return True


def test_connections_past_the_bound_are_closed_and_silent_ones_time_out(make_page, theme, monkeypatch):
    monkeypatch.setattr(server, "MAX_CONNECTIONS", 2)
    monkeypatch.setattr(server.Handler, "timeout", 1.0)
    client = make_page(theme)
    held = [_open(client.port), _open(client.port)]
    time.sleep(0.2)
    extra = _open(client.port)
    assert _closed_within(extra, 2.0), "a third connection is closed at once"
    extra.close()
    for sock in held:
        assert _closed_within(sock, 4.0), "a silent connection is closed after the socket timeout"
        sock.close()
    assert client.get("/api/session").status == 200, "the slots are free again"


def test_a_trickling_peer_is_cut_off_at_the_connection_deadline(make_page, theme, monkeypatch):
    monkeypatch.setattr(server, "CONNECTION_DEADLINE", 1.5)
    monkeypatch.setattr(server.Handler, "timeout", 5.0)
    client = make_page(theme)
    sock = _open(client.port)
    started = time.monotonic()
    cut = False
    sock.settimeout(0.3)
    for byte in b"GET /api/session HTTP/1.1\r\nX-Slow: " + b"a" * 40:
        try:
            sock.sendall(bytes([byte]))
            if sock.recv(1) == b"":
                cut = True
                break
        except socket.timeout:
            continue
        except OSError:
            cut = True
            break
    sock.close()
    assert cut and time.monotonic() - started < 6, "the deadline ends a connection that never finishes"
