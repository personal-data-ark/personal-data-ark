"""The guards (DR-41) and the enrolment window (DR-42): bare 404s for anything but the MCP path and
OAuth's own endpoints, the Host and Origin checks, size and rate limits (X-Forwarded-For from a
trusted proxy alone, IPv6 by its /64, a capped table; a live token's requests counted apart), the
spike close (closed to sign-ins until the user reopens it, and the gateway told; only a refusal that
could be a guess counts, one network adds a share at most; a live sign-in is still served), the
switch off (no `initialize` nor `tools/list` for a live token, a tool call goes on to the gateway),
and `/authorize` outside the window: one fixed page, no card, reported, not counted; one card per
window. Made-up values only."""

from __future__ import annotations

import secrets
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


SERVED = "/.well-known/oauth-authorization-server"


def test_a_burst_past_the_rate_limit_is_429(tmp_path):
    limit = guard.RATE_PER_ADDRESS[0]
    with Running(tmp_path, trusted=("127.0.0.1",)) as r:     # the tests' loopback stands for the tunnel
        codes = [r.http.get(SERVED, headers={"X-Forwarded-For": "203.0.113.7"}).status_code
                 for _ in range(limit + 2)]
        assert codes[:limit] == [200] * limit and codes[limit:] == [429, 429]
        assert r.http.get(SERVED, headers={"X-Forwarded-For": "203.0.113.8"}).status_code == 200


def test_x_forwarded_for_counts_only_from_a_trusted_proxy(tmp_path):
    """Without a trusted proxy (the default) a request's own X-Forwarded-For is not believed: every
    request from one connection counts against that connection's address, whatever it claims."""
    limit = guard.RATE_PER_ADDRESS[0]
    with Running(tmp_path) as r:
        codes = [r.http.get(SERVED, headers={"X-Forwarded-For": f"203.0.113.{i}"}).status_code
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
    assert running.built.door.refusals.count() == 0, "a shut window is no guess: not counted (security review)"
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


def guesses(n):
    """Tokens of the store's shape that it never issued: refused, each could be a guess."""
    return [secrets.token_urlsafe(32) for _ in range(n)]


def test_refusals_are_reported_with_the_address_and_a_spike_closes_until_the_user_reopens(tmp_path):
    now = {"t": 1000.0}
    with Running(tmp_path, clock=lambda: now["t"], trusted=("127.0.0.1",)) as r:
        for i, token in enumerate(guesses(guard.SPIKE[0])):
            resp = r.http.post("/mcp", json={}, headers={"Authorization": f"Bearer {token}",
                                                         "X-Forwarded-For": f"2001:db8:{i % 5}::{i + 1}"})
            assert resp.status_code == 401
        assert until(lambda: r.link.spikes == [guard.SPIKE[0]]), "the gateway is told (its card)"
        assert r.link.refusals[0] == ("mcp-401", "2001:db8::1") and len(r.link.refusals) == guard.SPIKE[0]
        for path, method in (("/mcp", "post"), ("/token", "post"), ("/authorize", "get")):
            assert getattr(r.http, method)(path).status_code == 503
        assert r.store.closed()["closed"], "kept across a restart"
        now["t"] += guard.STATE_EVERY_S + 1
        assert r.http.post("/mcp", json={}).status_code == 503, "the user has not reopened it"
        r.link.closed = False                     # the user's tap on the page
        now["t"] += guard.STATE_EVERY_S + 1
        assert r.http.post("/mcp", json={}).status_code == 401
        assert not r.store.closed()["closed"]


def test_one_network_alone_cannot_close_the_connector(tmp_path):
    with Running(tmp_path, trusted=("127.0.0.1",)) as r:
        for i, token in enumerate(guesses(guard.SPIKE[0] + 5)):
            # one /48: five /64s of it, as one ordinary server's allocation
            assert r.http.post("/token", data={"grant_type": "refresh_token", "client_id": "x", "refresh_token": token},
                               headers={"X-Forwarded-For": f"2001:db8:77:{i % 5}::{i + 1}"}).status_code in (400, 401)
        assert until(lambda: len(r.link.refusals) == guard.SPIKE[0] + 5), "every refusal is reported"
        assert r.built.door.refusals.count() == guard.SPIKE_SHARE and r.link.spikes == []
        assert not r.store.closed()["closed"]
        assert r.http.post("/mcp", json={}).status_code == 401, "still open"
    assert guard.share_key("203.0.113.7") == guard.share_key("203.0.113.250") == "203.0.113.0/24"
    assert guard.share_key("2001:db8:77:4::1") == guard.share_key("2001:db8:77:ffff::9") == "2001:db8:77::/48"
    assert guard.share_key("::ffff:198.51.100.4") == "198.51.100.0/24" and guard.share_key("x") == "?"


def test_junk_and_shut_windows_from_many_networks_do_not_close_it(tmp_path):
    """The security review: 50 made-up bearer tokens from five networks closed the connector until
    the user reopened it, refusing signed-in callers too. Only a refusal that could be a guess (a
    token or code of the store's shape, a wrong pairing code) counts now; junk and tries outside
    the window are reported alone."""
    with Running(tmp_path, trusted=("127.0.0.1",)) as r:
        for net in range(5):
            for i in range(10):
                assert r.http.post("/mcp", json={}, headers={"Authorization": f"Bearer junk-{net}-{i}",
                                                             "X-Forwarded-For": f"2001:db8:{net}::{i + 1}"}).status_code == 401
        r.link.window = 0
        verifier, challenge = pkce()
        for i in range(guard.SPIKE[0]):
            r.http.get("/authorize", params={"response_type": "code", "client_id": CLIENT, "redirect_uri": CALLBACK,
                                             "state": "s", "code_challenge": challenge,
                                             "code_challenge_method": "S256"},
                       headers={"X-Forwarded-For": f"2001:db8:{i}::1"})
        assert until(lambda: len(r.link.refusals) == 2 * guard.SPIKE[0]), "every one reported"
        assert r.built.door.refusals.count() == 0 and r.link.spikes == [] and not r.built.door.closed


def test_a_guessed_code_after_a_junk_copy_of_the_field_still_counts(tmp_path):
    """Round 8, crypto-auth L1 (DR-136): the token handler reads the last of a field sent twice, so
    `code=x&code=<guess>` was a guess the guard never counted, and a spike of them never closed the
    connector. Any value of the token's shape counts now."""
    with Running(tmp_path, trusted=("127.0.0.1",)) as r:
        for i, guess in enumerate(guesses(guard.SPIKE[0])):
            body = (f"grant_type=authorization_code&client_id={CLIENT}&redirect_uri={CALLBACK}"
                    f"&code_verifier={'v' * 48}&code=x&code={guess}")
            assert r.http.post("/token", content=body, headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Forwarded-For": f"203.0.{i % 5 + 1}.{i + 1}"}).status_code in (400, 401)
        assert until(lambda: r.link.spikes == [guard.SPIKE[0]]), "the spike closes it, as with single fields"
        assert r.store.closed()["closed"]


def test_a_spike_close_shuts_sign_in_not_a_live_sign_in(tmp_path):
    """The security review: a spike close refused the user's own signed-in client too. Now it closes
    sign-in (/authorize, a code's exchange, an unknown token); a live token's MCP requests and a live
    refresh token's refresh are served."""
    from connector.tests.test_oauth import call

    with Running(tmp_path) as r:
        tokens = sign_in(r)
        verifier, challenge = pkce()
        r.built.door.closed = True                 # a spike closed it; the gateway knows
        r.link.closed = True
        assert r.http.post("/mcp", json={}, headers={"Authorization": f"Bearer {guesses(1)[0]}"}).status_code == 503
        assert r.http.get("/authorize").status_code == 503
        assert r.http.post("/token", data={"grant_type": "authorization_code", "code": guesses(1)[0],
                                           "redirect_uri": CALLBACK, "client_id": CLIENT,
                                           "code_verifier": verifier}).status_code == 503
        answer = call(r, tokens["access_token"], "get_details", {"domain": "errands", "purpose": "planning"})
        assert "status: ok" in answer and len(r.link.calls) == 1, "the signed-in caller is served"
        refreshed = r.http.post("/token", data={"grant_type": "refresh_token", "client_id": CLIENT,
                                                "refresh_token": tokens["refresh_token"]})
        assert refreshed.status_code == 200 and "access_token" in refreshed.json()


def test_anonymous_traffic_cannot_spend_a_live_callers_rate():
    now = {"t": 0.0}
    limits = guard.Limits(clock=lambda: now["t"])
    for i in range(guard.RATE_OVERALL[0]):
        assert limits.allow(f"203.0.113.{i % 10}-{i // 60}")
    assert not limits.allow("198.51.100.9"), "anonymous traffic used the overall share up"
    assert limits.allow("192.0.2.5", live=True), "a live token's request has limits of its own"


def test_while_switched_off_a_live_token_gets_no_initialize_nor_tools_list(running):
    """The security review: MCP `initialize` and `tools/list` were answered while the kill switch was
    off. Now anything but a tool call gets 503 in fixed words; a tool call goes on to the gateway,
    which refuses it `connector-off` in fixed words and logs it (PDA-46)."""
    from connector.tests.test_oauth import ACCEPT, INIT

    tokens = sign_in(running)
    headers = dict(ACCEPT, Authorization=f"Bearer {tokens['access_token']}")
    running.link.on = False
    for body in (INIT, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, [INIT]):
        off = running.http.post("/mcp", json=body, headers=headers)
        assert off.status_code == 503 and off.json()["error"]["message"] == guard.OFF
    assert running.http.get("/mcp", headers=headers).status_code == 503
    call = {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "get_details", "arguments": {"domain": "errands", "purpose": "planning"}}}
    assert running.http.post("/mcp", json=call, headers=headers).status_code != 503, "a tool call reaches the gateway"
    running.link.on = True
    assert running.http.post("/mcp", json=INIT, headers=headers).status_code == 200


def test_a_token_this_connector_issued_that_ended_is_not_counted(tmp_path):
    wall = {"t": time.time()}
    with Running(tmp_path, wall=lambda: wall["t"]) as r:
        tokens = sign_in(r)
        wall["t"] += 7200
        resp = r.http.post("/mcp", json={}, headers={"Authorization": f"Bearer {tokens['access_token']}"})
        assert resp.status_code == 401 and r.link.refusals == []


# --- the third review: anonymous traffic cannot starve the signed-in client's refresh ---------------

def _flood(r, path=SERVED, networks=10):
    """Anonymous traffic from `networks` addresses, each to its own limit: the overall share spent."""
    for n in range(networks):
        for _ in range(guard.RATE_PER_ADDRESS[0]):
            r.http.get(path, headers={"X-Forwarded-For": f"198.51.{n}.7"})


def test_a_live_refresh_and_an_expired_access_token_of_a_live_sign_in_are_counted_apart(tmp_path):
    """A live refresh at /token, and /mcp with an access token that has expired while its sign-in can
    still refresh, shared the anonymous overall limit: junk from ten addresses locked the user's
    client out. They are now counted by the live limits, decided before the anonymous ones."""
    wall = {"t": time.time()}
    with Running(tmp_path, trusted=("127.0.0.1",), wall=lambda: wall["t"]) as r:
        tokens = sign_in(r)
        _flood(r)
        user = {"X-Forwarded-For": "203.0.113.5"}
        assert r.http.get(SERVED, headers=user).status_code == 429, "the anonymous share is spent"
        wall["t"] += 7200                                  # the access token has expired
        expired = r.http.post("/mcp", json={}, headers={**user, "Authorization": f"Bearer {tokens['access_token']}"})
        assert expired.status_code == 401, "told to refresh, not 429"
        refreshed = r.http.post("/token", headers=user, data={
            "grant_type": "refresh_token", "client_id": CLIENT, "refresh_token": tokens["refresh_token"]})
        assert refreshed.status_code == 200 and "access_token" in refreshed.json()
        from connector.tests.test_oauth import ACCEPT, INIT

        fresh = r.http.post("/mcp", json=INIT, headers={**user, **ACCEPT,
                                                        "Authorization": f"Bearer {refreshed.json()['access_token']}"})
        assert fresh.status_code == 200
        # a refresh token that is not live is anonymous: refused by the spent share
        spent = r.http.post("/token", headers=user, data={
            "grant_type": "refresh_token", "client_id": CLIENT, "refresh_token": guesses(1)[0]})
        assert spent.status_code == 429


def test_an_expired_access_token_of_a_sign_in_that_cannot_refresh_is_anonymous(tmp_path):
    wall = {"t": time.time()}
    with Running(tmp_path, wall=lambda: wall["t"]) as r:
        tokens = sign_in(r)
        assert not r.store.renewable(tokens["access_token"]), "live, not ended"
        wall["t"] += 7200
        assert r.store.renewable(tokens["access_token"])
        r.store.sign_out(wall["t"])
        assert not r.store.renewable(tokens["access_token"]), "signed out: nothing to refresh"
        assert not r.store.renewable(guesses(1)[0])


def test_requests_to_paths_not_served_fill_no_limit(tmp_path):
    with Running(tmp_path, trusted=("127.0.0.1",)) as r:
        for n in range(12):
            for _ in range(guard.RATE_PER_ADDRESS[0] + 5):
                assert r.http.get("/nothing-here", headers={"X-Forwarded-For": f"198.51.{n}.7"}).status_code == 404
        assert r.http.get(SERVED, headers={"X-Forwarded-For": "203.0.113.5"}).status_code == 200
        assert r.built.door.limits.overall.count() == 1


def test_a_token_is_looked_up_only_within_its_addresss_allowance(tmp_path):
    """The store was read for every well-formed bearer before any limit. Now a request carrying a
    token of the store's shape (or a POST to /token) is looked up LOOKUP_PER_ADDRESS times a minute
    from one address at most, and refused 429 past that before the store is read."""
    with Running(tmp_path, trusted=("127.0.0.1",)) as r:
        looked = []
        known, renewable = r.store.known, r.store.renewable
        r.store.known = lambda raw, kind: looked.append(kind) or known(raw, kind)
        r.store.renewable = lambda raw: renewable(raw)
        allowance = guard.LOOKUP_PER_ADDRESS[0]
        codes = [r.http.post("/mcp", json={}, headers={"Authorization": f"Bearer {token}",
                                                       "X-Forwarded-For": "198.51.100.7"}).status_code
                 for token in guesses(allowance + 5)]
        assert codes[allowance:] == [429] * 5
        before = len(looked)
        r.http.post("/mcp", json={}, headers={"Authorization": f"Bearer {guesses(1)[0]}",
                                              "X-Forwarded-For": "198.51.100.7"})
        assert len(looked) == before, "past the allowance the store is not read"
        # another address has its own allowance
        assert r.http.post("/mcp", json={}, headers={"Authorization": f"Bearer {guesses(1)[0]}",
                                                     "X-Forwarded-For": "198.51.100.8"}).status_code != 429


def test_the_lookup_allowance_is_more_than_the_live_limit():
    assert guard.LOOKUP_PER_ADDRESS[0] >= 2 * guard.RATE_PER_ADDRESS[0]
    assert guard.LOOKUP_PER_ADDRESS[1] == guard.RATE_PER_ADDRESS[1]


# -- stage J, step 0: the security review's fourth reader -------------------------------------------


def test_only_the_newest_access_token_of_a_sign_in_is_renewing(tmp_path):
    """(a) An old access token of a live sign-in, two rotations back, no longer counts as the user's
    client: sent from many addresses it cannot fill the live limits and starve the user's refresh."""
    wall = {"t": time.time()}
    with Running(tmp_path, trusted=("127.0.0.1",), wall=lambda: wall["t"]) as r:
        first = sign_in(r)
        old, refresh = first["access_token"], first["refresh_token"]
        newest = old
        for _ in range(2):
            wall["t"] += 7200
            answer = r.http.post("/token", data={"grant_type": "refresh_token", "client_id": CLIENT,
                                                 "refresh_token": refresh},
                                 headers={"X-Forwarded-For": "203.0.113.5"})
            assert answer.status_code == 200, answer.text
            refresh, newest = answer.json()["refresh_token"], answer.json()["access_token"]
        wall["t"] += 7200
        assert not r.store.renewable(old), "two rotations old: not the client's"
        assert r.store.renewable(newest), "the newest, ended: the client's next step is the refresh"
        before = r.built.door.limits.live_overall.count()
        for n in range(10):
            for _ in range(guard.RATE_PER_ADDRESS[0]):
                r.http.post("/mcp", json={}, headers={"Authorization": f"Bearer {old}",
                                                      "X-Forwarded-For": f"198.51.{n}.9"})
        assert r.built.door.limits.live_overall.count() == before, "the old token drew on no live limit"
        user = r.http.post("/token", data={"grant_type": "refresh_token", "client_id": CLIENT,
                                           "refresh_token": refresh}, headers={"X-Forwarded-For": "203.0.113.5"})
        assert user.status_code == 200, user.text


def test_an_access_token_ended_within_one_lifetime_still_counts(tmp_path):
    """The client's previous access token, ended a moment before it refreshed, is still its own."""
    wall = {"t": time.time()}
    with Running(tmp_path, wall=lambda: wall["t"]) as r:
        first = sign_in(r)
        wall["t"] += 3700
        answer = r.http.post("/token", data={"grant_type": "refresh_token", "client_id": CLIENT,
                                             "refresh_token": first["refresh_token"]})
        assert answer.status_code == 200
        assert r.store.renewable(first["access_token"]), "ended 100 s ago, a newer one exists"
        wall["t"] += 3600
        assert not r.store.renewable(first["access_token"]), "ended more than a lifetime ago"


def test_a_slow_token_form_is_cut_off_at_the_pre_limit_deadline(tmp_path):
    """(b) A /token form read before any rate limit must arrive within PRE_LIMIT_READ_S, not the
    general BODY_READ_S, so slow bodies cannot hold the connection slots."""
    import socket

    assert guard.PRE_LIMIT_READ_S <= 2.0 < guard.BODY_READ_S
    with Running(tmp_path) as r:
        with socket.create_connection(("127.0.0.1", r.port), timeout=15) as conn:
            conn.sendall(f"POST /token HTTP/1.1\r\nHost: 127.0.0.1:{r.port}\r\n"
                         "Content-Type: application/x-www-form-urlencoded\r\nContent-Length: 100\r\n\r\n"
                         "grant_type=".encode())
            began = time.monotonic()
            answer = conn.recv(200)
            took = time.monotonic() - began
        assert answer.startswith(b"HTTP/1.1 408"), answer
        assert took < guard.PRE_LIMIT_READ_S + 2


def test_pre_limit_form_reads_are_capped_overall(tmp_path, monkeypatch):
    """(b) Past PRE_LIMIT_READS reads in flight at once, a /token POST is refused before its form is read."""
    monkeypatch.setattr(guard, "PRE_LIMIT_READS", 0)
    with Running(tmp_path) as r:
        answer = r.http.post("/token", data={"grant_type": "refresh_token", "client_id": CLIENT,
                                             "refresh_token": guesses(1)[0]})
        assert answer.status_code == 429


def _held_token_reads(port: int, address: str, count: int) -> list:
    """`count` /token POSTs from `address` whose forms never arrive (each holds a read until cut off)."""
    import socket

    held = []
    for _ in range(count):
        conn = socket.create_connection(("127.0.0.1", port), timeout=10)
        conn.sendall(f"POST /token HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Forwarded-For: {address}\r\n"
                     "Content-Type: application/x-www-form-urlencoded\r\nContent-Length: 100\r\n\r\n".encode())
        held.append(conn)
    time.sleep(0.3)
    return held


def test_one_address_holds_a_few_pre_limit_reads_at_most_and_the_users_refresh_goes_through(tmp_path):
    """(the review, M2) One address past its look-up allowance opens many slow /token posts: it
    holds one read at most and none of the PRE_LIMIT_READS places, so the user's refresh from another
    address is served; within its allowance it holds PRE_LIMIT_PER_ADDRESS at most."""
    assert guard.PRE_LIMIT_PER_ADDRESS <= 2 < guard.PRE_LIMIT_READS
    with Running(tmp_path, trusted=("127.0.0.1",)) as r:
        tokens = sign_in(r)
        busy = "203.0.113.66"
        held = _held_token_reads(r.port, busy, guard.PRE_LIMIT_PER_ADDRESS)
        try:
            assert r.http.post("/token", headers={"X-Forwarded-For": busy},
                               data={"grant_type": "x"}).status_code == 429, "past its own few reads"
        finally:
            for conn in held:
                conn.close()
        time.sleep(0.3)
        for _ in range(guard.LOOKUP_PER_ADDRESS[0] + 2):
            r.http.post("/token", headers={"X-Forwarded-For": busy}, data={"grant_type": "x"})
        held = _held_token_reads(r.port, busy, guard.PRE_LIMIT_READS + 2)
        try:
            user = r.http.post("/token", headers={"X-Forwarded-For": "198.51.100.9"}, data={
                "grant_type": "refresh_token", "client_id": CLIENT, "refresh_token": tokens["refresh_token"]})
            assert user.status_code == 200, user.text
        finally:
            for conn in held:
                conn.close()


def test_many_addresses_of_one_network_hold_a_few_pre_limit_places_at_most(tmp_path):
    """(Part J's second review, a) Sixteen IPv6 /64s of one /48, each within its own look-up
    allowance, open slow /token posts: the network holds PRE_LIMIT_PER_SHARE places at most, so the
    user's refresh from elsewhere is served."""
    assert guard.PRE_LIMIT_PER_SHARE * 4 <= guard.PRE_LIMIT_READS
    with Running(tmp_path, trusted=("127.0.0.1",)) as r:
        tokens = sign_in(r)
        held = []
        try:
            for n in range(guard.PRE_LIMIT_READS // guard.PRE_LIMIT_PER_ADDRESS):
                held += _held_token_reads(r.port, f"2001:db8:77:{n:x}::1", guard.PRE_LIMIT_PER_ADDRESS)
            user = r.http.post("/token", headers={"X-Forwarded-For": "198.51.100.9"}, data={
                "grant_type": "refresh_token", "client_id": CLIENT, "refresh_token": tokens["refresh_token"]})
            assert user.status_code == 200, user.text
        finally:
            for conn in held:
                conn.close()


def test_the_last_pre_limit_places_are_kept_for_networks_seen_with_a_live_token(monkeypatch):
    """Networks never seen with a live token stop PRE_LIMIT_KEPT short of PRE_LIMIT_READS; one
    network holds PRE_LIMIT_PER_SHARE at most; the remembered networks are capped."""
    g = guard.Guard.__new__(guard.Guard)
    g.reading, g.reading_share, g.live_shares = 0, {}, guard.OrderedDict()
    g.reading = guard.PRE_LIMIT_READS - guard.PRE_LIMIT_KEPT
    assert not g._place_free("203.0.113.0/24")
    g.seen_live("198.51.100.0/24")
    assert g._place_free("198.51.100.0/24")
    g.reading = guard.PRE_LIMIT_READS
    assert not g._place_free("198.51.100.0/24")
    g.reading = 0
    g.reading_share["203.0.113.0/24"] = guard.PRE_LIMIT_PER_SHARE
    assert not g._place_free("203.0.113.0/24") and g._place_free("192.0.2.0/24")
    # (Part J2's review, 6) A network seen with a live token holds more at once than one never seen.
    assert guard.PRE_LIMIT_PER_SHARE < guard.PRE_LIMIT_PER_LIVE_SHARE <= guard.PRE_LIMIT_KEPT
    g.reading_share["198.51.100.0/24"] = guard.PRE_LIMIT_PER_SHARE
    g.reading = guard.PRE_LIMIT_READS - 1
    assert g._place_free("198.51.100.0/24")                     # past the plain cap, within the kept places
    g.reading_share["198.51.100.0/24"] = guard.PRE_LIMIT_PER_LIVE_SHARE
    assert not g._place_free("198.51.100.0/24")
    g.reading = 0
    monkeypatch.setattr(guard, "LIVE_SHARES_MAX", 2)
    for n in range(3):
        g.seen_live(f"192.0.{n}.0/24")
    assert "198.51.100.0/24" not in g.live_shares and len(g.live_shares) == 2


def test_the_users_own_tokens_skip_a_spent_lookup_allowance(tmp_path):
    """(c) Others sharing the user's client's address (an AI service's egress) spend its look-up
    allowance with guesses; the tokens this process issued are recognised in memory first, so the
    user's MCP calls and refresh still go through, while a guess is still refused."""
    wall = {"t": time.time()}
    with Running(tmp_path, trusted=("127.0.0.1",), wall=lambda: wall["t"]) as r:
        tokens = sign_in(r)
        shared = {"X-Forwarded-For": "198.51.100.40"}
        for token in guesses(guard.LOOKUP_PER_ADDRESS[0]):
            r.http.post("/mcp", json={}, headers={**shared, "Authorization": f"Bearer {token}"})
        assert r.http.post("/mcp", json={}, headers={**shared, "Authorization": f"Bearer {guesses(1)[0]}"}
                           ).status_code == 429
        from connector.tests.test_oauth import ACCEPT, INIT

        mine = r.http.post("/mcp", json=INIT, headers={**shared, **ACCEPT,
                                                       "Authorization": f"Bearer {tokens['access_token']}"})
        assert mine.status_code == 200, mine.text
        assert r.http.post("/token", headers=shared, data={
            "grant_type": "refresh_token", "client_id": CLIENT, "refresh_token": guesses(1)[0]}).status_code == 429
        wall["t"] += 7200
        refreshed = r.http.post("/token", headers=shared, data={
            "grant_type": "refresh_token", "client_id": CLIENT, "refresh_token": tokens["refresh_token"]})
        assert refreshed.status_code == 200, refreshed.text
        # spent, the old refresh token is forgotten: coming back, it meets the allowance like a guess
        assert not r.store.remembered(tokens["refresh_token"]) or r.http.post("/token", headers=shared, data={
            "grant_type": "refresh_token", "client_id": CLIENT, "refresh_token": tokens["refresh_token"]}
        ).status_code in (400, 429)
        assert not r.store.remembered(tokens["refresh_token"])


def test_remembered_hashes_are_bounded_and_prove_nothing(tmp_path):
    from connector import store as store_module

    s = store_module.Store(tmp_path / "s.sqlite")
    access, refresh, _ = s.issue(CLIENT, "claude", ["read"])
    assert s.remembered(access) and s.remembered(refresh)
    assert not s.remembered(guesses(1)[0]) and not s.remembered(None)
    s.forget(access)
    assert not s.remembered(access)
    for _ in range(store_module.REMEMBERED_MAX):
        s.issue(CLIENT, "claude", ["read"])
    assert len(s._remembered) == store_module.REMEMBERED_MAX and not s.remembered(refresh)


def _lines(err: str) -> list[str]:
    return [line for line in err.splitlines() if line.startswith("connector: ")]


def test_a_flood_of_refusals_writes_a_line_of_totals_a_minute_not_a_line_each(tmp_path, capsys):
    """Round 8 review, infrastructure LOW 1 (DR-138): every request to a route wrote a line, 429s and
    421s included, so one address past every limit filled Docker's log at its own rate. The refusals a
    flood can send past the limits (429, 421, a foreign origin's 403) are now counted and written as one
    line of totals at most once a minute; a request that passes still writes its own line."""
    import json

    now = [1000.0]
    with Running(tmp_path, clock=lambda: now[0], trusted=("127.0.0.1",)) as r:
        flood = {"X-Forwarded-For": "203.0.113.7"}
        codes = [r.http.get(SERVED, headers=flood).status_code for _ in range(300)]
        hosts = [r.http.get(SERVED, headers={**flood, "Host": "elsewhere.example"}).status_code for _ in range(40)]
        origins = [r.http.get(SERVED, headers={"X-Forwarded-For": "203.0.113.9", "Origin": "https://elsewhere.example"}
                              ).status_code for _ in range(30)]
        limit = guard.RATE_PER_ADDRESS[0]
        assert codes.count(200) == limit and codes.count(429) == 300 - limit
        assert set(hosts) == {421} and set(origins) == {403}
        time.sleep(0.3)                     # the guard writes after the answer is sent
        during = _lines(capsys.readouterr().err)
        # A line for each request that passed, and one for the first refusal: none for the 309 after it.
        assert len(during) == limit + 1
        assert json.loads(during[-1].removeprefix("connector: ")) == {"refused": {f"{SERVED} 429": 1}}
        now[0] += guard.COUNTS_EVERY_S
        assert r.http.get(SERVED, headers={"X-Forwarded-For": "203.0.113.8"}).status_code == 200
        time.sleep(0.3)
        after = _lines(capsys.readouterr().err)
    told = [json.loads(line.removeprefix("connector: ")) for line in after]
    assert told == [{"route": SERVED, "status": 200},
                    {"refused": {f"{SERVED} 429": 300 - limit - 1, f"{SERVED} 421": 40, f"{SERVED} 403": 30}}]


def test_the_tally_writes_its_totals_at_most_once_a_minute(capsys):
    import json

    now = [0.0]
    tally = guard.Tally(clock=lambda: now[0])
    for i in range(10_000):
        now[0] = i * 0.01                       # 100 refusals a second for 100 seconds
        tally.count("/mcp", 429)
    lines = _lines(capsys.readouterr().err)
    assert len(lines) == 2                      # the first at once, the next a minute later
    tally.due()
    assert _lines(capsys.readouterr().err) == []   # the rest waits for its minute
    now[0] = 200.0
    tally.due()
    totals = [json.loads(line.removeprefix("connector: "))["refused"]["/mcp 429"]
              for line in lines + _lines(capsys.readouterr().err)]
    assert sum(totals) == 10_000 and len(totals) == 3


# --- round 9 (DR-163) --------------------------------------------------------------------------------------------

def _token_body(junk: bytes, code: str, verifier: str = "v" * 48) -> bytes:
    return (f"grant_type=authorization_code&client_id={CLIENT}&redirect_uri={CALLBACK}&code_verifier={verifier}"
            ).encode() + junk + f"&code={code}".encode()


FORMS = {"plain": b"", "fields21": b"".join(b"&j%d=1" % i for i in range(21)), "nonascii": b"&j=\xe9"}


@pytest.mark.parametrize("form", list(FORMS))
def test_a_token_form_the_guard_cannot_read_is_refused_before_the_handler_and_counted(tmp_path, form):
    """Round 9, crypto-auth LOW 1: the guard read /token's form with parse_qs (ASCII, 20 fields) and gave {}
    on any error, so a guessed code in a form with 21 fields or a non-ASCII byte counted as no guess, while
    the handler (Starlette: latin-1, 1,000 fields) still exchanged a real code in it. Such a form is now
    refused 400 at the guard, never reaching the handler, and a value of the token's shape in it counts."""
    with Running(tmp_path, trusted=("127.0.0.1",)) as r:
        for i, guess in enumerate(guesses(guard.SPIKE[0])):
            resp = r.http.post("/token", content=_token_body(FORMS[form], guess), headers={
                "Content-Type": "application/x-www-form-urlencoded", "X-Forwarded-For": f"203.0.{i % 5 + 1}.{i + 1}"})
            assert resp.status_code in (400, 401)
            if form != "plain":
                assert resp.json()["error_description"] == "the form must be ASCII, with each field once"
        assert until(lambda: r.link.spikes == [guard.SPIKE[0]]), "the spike closes it, whatever the form's shape"
        assert r.store.closed()["closed"]


@pytest.mark.parametrize("form", ["fields21", "nonascii"])
def test_a_real_code_in_a_form_the_guard_cannot_read_is_never_exchanged(tmp_path, form):
    from urllib.parse import parse_qs, urlparse

    with Running(tmp_path) as r:
        r.link.window = 300
        verifier, challenge = pkce()
        first = authorize(r, challenge=challenge)
        wait = urlparse(first.headers["location"])
        r.http.get(wait.path + "?" + wait.query)
        r.link.cards[r.link.consents[-1]["card"]] = "approved"
        done = r.http.get(wait.path + "?" + wait.query)
        code = parse_qs(urlparse(done.headers["location"]).query)["code"][0]
        refused = r.http.post("/token", content=_token_body(FORMS[form], code, verifier),
                              headers={"Content-Type": "application/x-www-form-urlencoded"})
        assert refused.status_code == 400 and "access_token" not in refused.text
        plain = r.http.post("/token", content=_token_body(b"", code, verifier),
                            headers={"Content-Type": "application/x-www-form-urlencoded"})
        assert plain.status_code == 200 and "access_token" in plain.text, "the guard never spent the code"


def test_a_form_with_a_field_twice_or_too_many_fields_is_unreadable_to_the_guard():
    form = guard.Guard._form
    assert form(b"a=1&b=2") == {"a": ["1"], "b": ["2"]} and form(b"") == {} and form(None) == {}
    assert form(b"code=x&code=y") is None and form(b"code=x&code") is None and form(b"code=x&code=") is None
    assert form(b"&".join(b"j%d=1" % i for i in range(21))) is None and form(b"a=\xe9") is None
    assert form(b"&".join(b"j%d=1" % i for i in range(20))) is not None


def test_a_flood_of_oversized_or_slow_bodies_writes_a_bounded_number_of_lines(tmp_path, capsys):
    """Round 9, attacker LOW 3: a 413 (and a 408) is answered before any limit and wrote a line each: 600
    oversized POSTs to /token gave 600 lines. They are counted with the 421s and 429s now."""
    with Running(tmp_path, trusted=("127.0.0.1",)) as r:
        hdr = {"X-Forwarded-For": "203.0.113.7", "Content-Type": "application/x-www-form-urlencoded"}
        codes = [r.http.post("/token", content=b"x" * (guard.FORM_MAX + 1), headers=hdr).status_code
                 for _ in range(600)]
        time.sleep(0.3)
        during = _lines(capsys.readouterr().err)
    lines = during + _lines(capsys.readouterr().err)       # and what shutdown wrote
    assert len(during) == 1, during
    assert set(codes) == {413}
    assert len(lines) <= 3, lines        # the first refusal's line at once, the rest at the timer or shutdown
    import json

    told = [json.loads(line.removeprefix("connector: ")) for line in lines]
    assert sum(t["refused"].get("/token 413", 0) for t in told) == 600, told


def test_the_tally_is_written_by_its_timer_with_no_further_request(capsys):
    """Round 9, infrastructure LOW 1: the totals were written only inside the next request to a route, so a
    short flood's last totals sat in memory (and were lost at a restart). The timer writes them at most
    COUNTS_EVERY_S after the refusal, with a fake clock and no further request; shutdown writes the rest."""
    import json

    import anyio

    now = [0.0]
    tally = guard.Tally(clock=lambda: now[0])
    slept = []

    class Stop(Exception):
        pass

    async def sleep(seconds):
        if slept:
            raise Stop                          # the first wake is enough
        slept.append(seconds)
        now[0] += seconds

    tally.count("/token", 429)                  # the first at once
    now[0] = 10.0
    for _ in range(4_999):
        tally.count("/token", 429)              # held: within the minute of the first line
    assert len(_lines(capsys.readouterr().err)) == 1

    with pytest.raises(Stop):
        anyio.run(tally.run, sleep)
    assert slept[0] == pytest.approx(50.0), "it sleeps until the first line's minute is up"
    told = [json.loads(line.removeprefix("connector: ")) for line in _lines(capsys.readouterr().err)]
    assert told == [{"refused": {"/token 429": 4_999}}] and now[0] <= 10.0 + guard.COUNTS_EVERY_S
    tally.count("/token", 429)
    tally.flush()                               # at shutdown: at once
    assert [json.loads(line.removeprefix("connector: ")) for line in _lines(capsys.readouterr().err)] == \
        [{"refused": {"/token 429": 1}}]


def test_the_connector_writes_what_it_holds_at_shutdown(tmp_path, capsys):
    import json

    now = [1000.0]
    with Running(tmp_path, clock=lambda: now[0], trusted=("127.0.0.1",)) as r:
        for _ in range(5):
            r.http.get(SERVED, headers={"Host": "elsewhere.example"})
        time.sleep(0.3)
        assert len(_lines(capsys.readouterr().err)) == 1      # the first at once, four held
    told = [json.loads(line.removeprefix("connector: ")) for line in _lines(capsys.readouterr().err)]
    assert {"refused": {f"{SERVED} 421": 4}} in told, told
