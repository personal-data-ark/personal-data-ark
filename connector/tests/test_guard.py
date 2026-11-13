"""The guards (DR-41) and the enrolment window (DR-42): bare 404s for anything but the MCP path and
OAuth's own endpoints, the Host and Origin checks, size and rate limits (X-Forwarded-For from a
trusted proxy alone, IPv6 by its /64, a capped table), the spike close (closed until the user
reopens it, and the gateway told; one address adds a share at most), and `/authorize` outside the
window: one fixed page, no card, reported and counted; one card per window. Made-up values only."""

from __future__ import annotations

import time

import pytest

from connector import guard
from connector.tests.conftest import CALLBACK, CLIENT, Running, authorize, pkce, sign_in, until


@pytest.mark.parametrize("path", ["/", "/health", "/admin", "/mcp/", "/register", "/.env", "/authorize/elsewhere",
                                  "/docs", "/favicon.ico"])
def test_anything_but_the_served_paths_is_a_bare_404(running, path):
    resp = running.http.get(path)
    assert resp.status_code == 404 and resp.content == b""
    assert "server" not in resp.headers and "date" not in resp.headers


def test_another_host_or_origin_is_refused(running):
    assert running.http.get("/.well-known/oauth-authorization-server", headers={"Host": "elsewhere.example"}
                            ).status_code == 421
    assert running.http.get("/.well-known/oauth-authorization-server",
                            headers={"Origin": "https://elsewhere.example"}).status_code == 403
    assert running.http.get("/.well-known/oauth-authorization-server",
                            headers={"Origin": "https://claude.ai"}).status_code == 200


def test_an_oversized_request_is_413_before_anything_reads_it(running):
    big = b"{" + b" " * (guard.MCP_BODY_MAX + 10) + b"}"
    assert running.http.post("/mcp", content=big, headers={"Content-Type": "application/json"}).status_code == 413
    form = "x=" + "a" * (guard.FORM_MAX + 10)
    assert running.http.post("/token", content=form, headers={
        "Content-Type": "application/x-www-form-urlencoded"}).status_code == 413
    assert running.link.refusals == [] and running.link.states == 0


def test_a_burst_past_the_rate_limit_is_429(tmp_path):
    limit = guard.RATE_PER_ADDRESS[0]
    with Running(tmp_path, trusted=("127.0.0.1",)) as r:     # the tests' loopback stands for the tunnel
        codes = [r.http.get("/nothing-here", headers={"X-Forwarded-For": "203.0.113.7"}).status_code
                 for _ in range(limit + 2)]
        assert codes[:limit] == [404] * limit and codes[limit:] == [429, 429]
        assert r.http.get("/nothing-here", headers={"X-Forwarded-For": "203.0.113.8"}).status_code == 404


def test_x_forwarded_for_counts_only_from_a_trusted_proxy(tmp_path):
    """Without a trusted proxy (the default) a request's own X-Forwarded-For is not believed: every
    request from one connection counts against that connection's address, whatever it claims."""
    limit = guard.RATE_PER_ADDRESS[0]
    with Running(tmp_path) as r:
        codes = [r.http.get("/nothing-here", headers={"X-Forwarded-For": f"203.0.113.{i}"}).status_code
                 for i in range(limit + 1)]
        assert codes[-1] == 429 and list(r.built.door.limits.each) == ["127.0.0.1"]


def test_a_forged_first_header_line_is_not_the_address():
    from starlette.datastructures import Headers

    headers = Headers(raw=[(b"x-forwarded-for", b"198.51.100.66"), (b"x-forwarded-for", b"203.0.113.7")])
    assert guard.client_address(headers, {"client": ("10.0.0.2", 1)}, guard.trusted_networks(("10.0.0.2",)))         == "203.0.113.7"


@pytest.mark.parametrize("peer, forwarded, trusted, expected", [
    ("10.0.0.2", "203.0.113.7, 198.51.100.9", (), "10.0.0.2"),             # not a trusted proxy: its own
    ("10.0.0.2", "203.0.113.7, 198.51.100.9", ("10.0.0.0/24",), "198.51.100.9"),   # the entry it added
    ("10.0.0.2", "not an address", ("10.0.0.2",), "10.0.0.2"),            # a bad entry: the proxy's own
    ("10.0.0.2", None, ("10.0.0.2",), "10.0.0.2"),
    ("not-an-address", None, (), "?"),
])
def test_the_callers_address(peer, forwarded, trusted, expected):
    from starlette.datastructures import Headers

    headers = Headers(raw=[(b"x-forwarded-for", forwarded.encode())] if forwarded else [])
    assert guard.client_address(headers, {"client": (peer, 1)}, guard.trusted_networks(trusted)) == expected


def test_an_ipv6_address_counts_by_its_64():
    assert guard.rate_key("2001:db8:1:2:aaaa::1") == guard.rate_key("2001:db8:1:2:ffff::9") == "2001:db8:1:2::/64"
    assert guard.rate_key("2001:db8:1:3::1") != guard.rate_key("2001:db8:1:2::1")
    assert guard.rate_key("::ffff:198.51.100.4") == "198.51.100.4" and guard.rate_key("x") == "?"


def test_the_overall_limit_is_checked_before_an_address_gets_a_place_and_the_table_is_capped():
    now = {"t": 0.0}
    limits = guard.Limits(clock=lambda: now["t"], most=500)
    allowed = sum(limits.allow(f"203.0.113.{i % 250}-{i}") for i in range(30_000))
    assert allowed == guard.RATE_OVERALL[0] and len(limits.each) == 500, "no place for a refused request"
    now["t"] += guard.RATE_OVERALL[1]
    for i in range(1000):
        limits.allow(f"later-{i}")
    # The overall limit lets 600 of them through; the table keeps the last 500 of those.
    assert len(limits.each) == 500 and "later-599" in limits.each and "later-99" not in limits.each
    started = time.perf_counter()
    for i in range(200):
        limits.allow(f"more-{i}")
    assert time.perf_counter() - started < 0.2, "no rebuilding of the table on each request"


def test_authorize_outside_the_window_shows_a_fixed_page_raises_no_card_and_is_reported(running):
    running.link.window = 0
    verifier, challenge = pkce()
    first = authorize(running, challenge=challenge)
    assert first.status_code == 302 and first.headers["location"].endswith("/authorize/shut")
    page = running.http.get("/authorize/shut")
    assert page.status_code == 403 and "window" in page.text
    assert running.link.consents == [], "no card outside the window"
    assert until(lambda: running.link.refusals == [("authorize-window", "127.0.0.1")]), "reported to the log"
    assert running.built.door.refusals.count() == 1, "counted toward the spike close"
    sign_in(running)
    assert len(running.link.consents) == 1


@pytest.mark.parametrize("door", ["window", "switch", "unavailable"])
def test_a_shut_door_looks_the_same_from_outside_whatever_shut_it(running, door):
    running.link.window = 0 if door == "window" else 300
    running.link.on = door != "switch"
    running.link.down = door == "unavailable"
    verifier, challenge = pkce()
    first = authorize(running, challenge=challenge)
    assert first.status_code == 302 and first.headers["location"] == running.public + "/authorize/shut"
    for query in ("", "?why=window", "?why=closed", "?why=unavailable"):
        page = running.http.get("/authorize/shut" + query)
        assert page.status_code == 403 and page.text == running.http.get("/authorize/shut").text
    assert running.link.consents == []


def test_one_consent_card_per_window(running):
    """The first sign-in in the window raises the window's one card and closes it: a second
    /authorize in it gets the fixed page and raises nothing (the user's own sign-in cannot be buried
    under cards an attacker raised)."""
    verifier, challenge = pkce()
    first = authorize(running, challenge=challenge)
    assert "/authorize/wait?" in first.headers["location"] and len(running.link.consents) == 1
    second = authorize(running, challenge=challenge)
    assert second.headers["location"].endswith("/authorize/shut") and len(running.link.consents) == 1
    assert until(lambda: running.link.refusals == [("authorize-window", "127.0.0.1")])


def test_authorize_while_switched_off_raises_no_card(running):
    running.link.on = False
    verifier, challenge = pkce()
    assert authorize(running, challenge=challenge).headers["location"].endswith("/authorize/shut")
    assert running.link.consents == []


def test_refusals_are_reported_with_the_address_and_a_spike_closes_until_the_user_reopens(tmp_path):
    now = {"t": 1000.0}
    with Running(tmp_path, clock=lambda: now["t"], trusted=("127.0.0.1",)) as r:
        for i in range(guard.SPIKE[0]):
            resp = r.http.post("/mcp", json={}, headers={"Authorization": "Bearer made-up-token-number-%d" % i,
                                                         "X-Forwarded-For": f"198.51.100.{i % 250}"})
            assert resp.status_code == 401
        assert until(lambda: r.link.spikes == [guard.SPIKE[0]]), "the gateway is told (its card)"
        assert r.link.refusals[0] == ("mcp-401", "198.51.100.0") and len(r.link.refusals) == guard.SPIKE[0]
        for path, method in (("/mcp", "post"), ("/token", "post"), ("/authorize", "get")):
            assert getattr(r.http, method)(path).status_code == 503
        assert r.store.closed()["closed"], "kept across a restart"
        now["t"] += guard.STATE_EVERY_S + 1
        assert r.http.post("/mcp", json={}).status_code == 503, "the user has not reopened it"
        r.link.closed = False                     # the user's tap on the page
        now["t"] += guard.STATE_EVERY_S + 1
        assert r.http.post("/mcp", json={}).status_code == 401
        assert not r.store.closed()["closed"]


def test_one_address_alone_cannot_close_the_connector(tmp_path):
    with Running(tmp_path) as r:
        for i in range(guard.SPIKE[0] + 5):
            assert r.http.post("/token", data={"grant_type": "refresh_token", "client_id": "x",
                                               "refresh_token": f"made-up-{i}"}).status_code in (400, 401)
        assert until(lambda: len(r.link.refusals) == guard.SPIKE[0] + 5), "every refusal is reported"
        assert r.built.door.refusals.count() == guard.SPIKE_SHARE and r.link.spikes == []
        assert not r.store.closed()["closed"]
        assert r.http.post("/mcp", json={}).status_code == 401, "still open"


def test_tries_outside_the_window_from_many_addresses_close_it(tmp_path):
    with Running(tmp_path, trusted=("127.0.0.1",)) as r:
        r.link.window = 0
        verifier, challenge = pkce()
        for i in range(guard.SPIKE[0]):
            r.http.get("/authorize", params={"response_type": "code", "client_id": CLIENT, "redirect_uri": CALLBACK,
                                             "state": "s", "code_challenge": challenge,
                                             "code_challenge_method": "S256"},
                       headers={"X-Forwarded-For": f"2001:db8:{i}::1"})
        assert until(lambda: r.link.spikes == [guard.SPIKE[0]]) and r.link.consents == []


def test_a_token_this_connector_issued_that_ended_is_not_counted(tmp_path):
    wall = {"t": time.time()}
    with Running(tmp_path, wall=lambda: wall["t"]) as r:
        tokens = sign_in(r)
        wall["t"] += 7200
        resp = r.http.post("/mcp", json={}, headers={"Authorization": f"Bearer {tokens['access_token']}"})
        assert resp.status_code == 401 and r.link.refusals == []
