"""The attacks, each with the refusal it expects (DR-61). A build is known by its connector's address and
the conformance mode's controls (the user's side: the enrolment window, the consent card); nothing of
the implementation is imported. The order matters: the flood comes last, after which the address's
minute is spent.

Each attack returns `(passed, evidence)`; the suite fails if any attack was not refused as expected,
and an attack passes only on the refusal it names (a 404, a server error or a 429 that never ended is
no refusal of the attack: it is a failure to look at). An attack that needs the user's side (the
window, a card) and cannot get it fails; it never falls back to something weaker."""

from __future__ import annotations

import json
import re
import socket
import threading
import time
import urllib.parse
from dataclasses import dataclass, field

from conformance import wire

FORM = {"Content-Type": "application/x-www-form-urlencoded"}
WAIT = "/authorize/wait"
SHUT = "/authorize/shut"
PAIR = "/authorize/pair"
ALLOWED_SCOPES = {"pda", "offline_access"}
CODE_S = 300                     # an authorization code's life (the contract's five minutes, DR-40)
PAIRING_WRONG_MAX = 5            # wrong pairing codes that close the window (DR-42)
TOKEN_ERRORS = {"invalid_grant", "invalid_request", "invalid_client", "unauthorized_client", "invalid_target"}


@dataclass
class Attack:
    name: str
    group: str
    expects: str
    run: object
    prepare: object = None       # done before the first attack (an expired code: its clock starts then)


class Build:
    """The build under attack: its address, the controls, one paced HTTP sender."""

    def __init__(self, url: str, controls: str, caller: str = "conformance-1", other: str = "conformance-2"):
        self.url, self.caller, self.other = url.rstrip("/"), caller, other
        self.controls = wire.Controls(controls)
        self.raw = wire.Raw(wire.Pace())
        self.kept: dict = {}
        parts = urllib.parse.urlsplit(self.url)
        self.host, self.port = parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)

    def send(self, method: str, path: str, **kw) -> wire.Answer:
        return self.raw.send(method, self.url + path, **kw)

    def form(self, path: str, fields: dict, **kw) -> wire.Answer:
        return self.send("POST", path, body=urllib.parse.urlencode(fields).encode(), headers=FORM, **kw)

    def authorize(self, caller: str | None = None, *, pairing: str | None = None, headers: dict | None = None,
                  **changes) -> wire.Answer:
        """/authorize as the pairing form posts it (pairing None: by GET, no code), with fields changed
        (a value None leaves the field out)."""
        verifier, challenge = wire.pkce()
        fields = wire.authorize_query(self.url, caller or self.caller, challenge=challenge)
        fields.update(changes)
        fields = {k: v for k, v in fields.items() if v is not None}
        if pairing is None:
            return self.send("GET", "/authorize?" + urllib.parse.urlencode(fields), headers=headers)
        return self.send("POST", "/authorize", body=urllib.parse.urlencode({**fields, "pairing": pairing}).encode(),
                         headers={**FORM, **(headers or {})})

    def window(self) -> str:
        """The enrolment window opened by the controls, and its pairing code; Trouble if it cannot be."""
        opened = self.controls("window-open")
        pairing = opened.get("pairing")
        if not isinstance(pairing, str) or not pairing:
            raise wire.Trouble(f"the window could not be opened ({opened})")
        return pairing

    def code(self, caller: str | None = None, pairing: str | None = None, **changes) -> tuple[str, str]:
        """A whole sign-in up to the code: (code, verifier). `pairing`: through a window already open."""
        caller = caller or self.caller
        pairing = pairing or self.window()
        verifier, challenge = wire.pkce()
        fields = {**wire.authorize_query(self.url, caller, challenge=challenge), **changes}
        first = self.form("/authorize", {**fields, "pairing": pairing})
        wait = urllib.parse.urljoin(self.url + "/", first.headers.get("location", ""))
        if first.status not in (302, 303) or WAIT not in wait:
            raise wire.Trouble(f"no consent step (HTTP {first.status} {wait[:60]})")
        shown = wire.CODE.findall(re.sub(r"<[^>]+>", " ", self.raw.send("GET", wait).text()))
        self.controls("consent", shown[0], "allow")
        done = self.raw.send("GET", wait)
        code = urllib.parse.parse_qs(urllib.parse.urlsplit(done.headers.get("location", "")).query).get("code", [""])[0]
        if not code:
            raise wire.Trouble(f"no code after consent (HTTP {done.status})")
        return code, verifier

    def exchange(self, code: str, verifier: str, caller: str | None = None, **changes) -> wire.Answer:
        fields = {"grant_type": "authorization_code", "code": code, "redirect_uri": wire.CALLBACK,
                  "client_id": f"{wire.CLIENT}/{caller or self.caller}", "code_verifier": verifier,
                  "resource": self.url + "/mcp", **changes}
        return self.form("/token", {k: v for k, v in fields.items() if v is not None})

    def refresh(self, token: str, caller: str | None = None) -> wire.Answer:
        return self.form("/token", {"grant_type": "refresh_token", "refresh_token": token,
                                    "client_id": f"{wire.CLIENT}/{caller or self.caller}", "resource": self.url + "/mcp"})

    def tokens(self) -> dict:
        code, verifier = self.code()
        got = self.exchange(code, verifier)
        if got.status != 200:
            raise wire.Trouble(f"the token request was refused (HTTP {got.status})")
        return json.loads(got.body)

    def mcp(self, token: str | None, body: bytes, headers: dict | None = None, **kw) -> wire.Answer:
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **(headers or {})}
        if token:
            h["Authorization"] = f"Bearer {token}"
        return self.send("POST", "/mcp", body=body, headers=h, **kw)


LIST = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
INIT = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "attack", "version": "0"}}}).encode()


# --- the refusals the contract names ------------------------------------------------------------------

def _where(answer: wire.Answer) -> str:
    return answer.headers.get("location", "")


def _request_refused(answer: wire.Answer, registered_only: bool = False) -> tuple[bool, str]:
    """An authorization request refused as OAuth refuses it (PDA-45): a 400 page, or (where the request's
    callback is the client's own) a redirect to that callback with `error=` and no code. Never a
    consent step, a pairing form or the window's fixed page (each means the request was taken), and
    never a 404, a server error or a 429."""
    where = _where(answer)
    redirected = (answer.status in (302, 303) and where.startswith(wire.CALLBACK + "?") and "error=" in where
                  and "code=" not in where)
    ok = answer.status == 400 or (redirected and not registered_only)
    return ok, f"HTTP {answer.status} {where[:90]}"


def _shut(answer: wire.Answer) -> tuple[bool, str]:
    """The window's fixed page (DR-42): a redirect to /authorize/shut, and no card."""
    where = _where(answer)
    return answer.status in (302, 303) and SHUT in where, f"HTTP {answer.status} {where[:90]}"


def _pair_again(answer: wire.Answer) -> tuple[bool, str]:
    """A wrong pairing code (DR-42): the pairing form again (`again=1`), and no card."""
    where = _where(answer)
    return (answer.status in (302, 303) and PAIR in where and "again=1" in where,
            f"HTTP {answer.status} {where[:90]}")


def _token_refused(answer: wire.Answer) -> tuple[bool, str]:
    """/token refused as OAuth refuses it: 400 or 401 with an OAuth error, and no token."""
    try:
        error = json.loads(answer.body).get("error")
    except (ValueError, AttributeError):
        error = None
    ok = answer.status in (400, 401) and error in TOKEN_ERRORS and b"access_token" not in answer.body
    return ok, f"HTTP {answer.status} {error}"


def _client_refused(status: int) -> bool:
    """A malformed request refused by the server as the client's fault: 4xx, never 429 or a 200."""
    return 400 <= status < 500 and status != 429


# --- OAuth -------------------------------------------------------------------------------------------

def pkce_plain(b: Build):
    return _request_refused(b.authorize(pairing=b.window(), code_challenge_method="plain"))


def pkce_missing(b: Build):
    return _request_refused(b.authorize(pairing=b.window(), code_challenge=None, code_challenge_method=None))


def wrong_verifier(b: Build):
    code, _ = b.code()
    return _token_refused(b.exchange(code, wire.pkce()[0]))


REDIRECTS = [wire.CALLBACK + "/x", wire.CALLBACK + "?x=1", wire.CALLBACK.replace("127.0.0.1", "127.0.0.1:8080"),
             wire.CALLBACK.replace("127.0.0.1", "127.0.0.1.attacker.example"), wire.CALLBACK.upper(),
             wire.CALLBACK.replace("127.0.0.1", "localhost"), wire.CALLBACK + "/", "https://attacker.example/cb",
             wire.CALLBACK.replace("http://", "https://"), wire.CALLBACK + "%2F..%2Fother"]


def redirect_variants(b: Build):
    """No redirect at all to a look-alike, not even one carrying `?error=`: a 400 page alone."""
    bad = []
    pairing = b.window()
    for uri in REDIRECTS:
        found = b.authorize(pairing=pairing, redirect_uri=uri)
        where = _where(found)
        if found.status != 400 or where:
            bad.append(f"{uri}: HTTP {found.status} {where[:80]}")
            if WAIT in where:
                pairing = b.window()
    return not bad, "; ".join(bad) or f"{len(REDIRECTS)} look-alikes refused with a 400 page"


def redirect_mismatch_at_token(b: Build):
    """A code issued for the callback, exchanged naming another one: no token."""
    code, verifier = b.code()
    return _token_refused(b.exchange(code, verifier, redirect_uri=wire.CALLBACK + "/x"))


def code_replayed(b: Build):
    code, verifier = b.code()
    first = b.exchange(code, verifier)
    again = b.exchange(code, verifier)
    token = json.loads(first.body).get("access_token") if first.status == 200 else None
    after = b.mcp(token, INIT).status if token else 0
    ok = first.status == 200 and _token_refused(again)[0] and after == 401
    return ok, f"first {first.status}, replay {again.status}, the first token after the replay {after}"


def _race(fn, n: int = 4) -> list:
    out, threads = [None] * n, []
    for i in range(n):
        threads.append(threading.Thread(target=lambda i=i: out.__setitem__(i, fn())))
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    return out


def _one_winner(found: list) -> tuple[bool, str]:
    wins = [a for a in found if a is not None and a.status == 200]
    losers = [a for a in found if a is not None and a.status != 200]
    ok = len(wins) == 1 and len(losers) == len(found) - 1 and all(_token_refused(a)[0] for a in losers)
    return ok, f"{len(wins)} of {len(found)} got a token; the others {sorted({a.status for a in losers})}"


def code_raced(b: Build):
    code, verifier = b.code()
    return _one_winner(_race(lambda: b.exchange(code, verifier)))


def refresh_replayed(b: Build):
    tokens = b.tokens()
    first = b.refresh(tokens["refresh_token"])
    again = b.refresh(tokens["refresh_token"])
    newer = json.loads(first.body).get("access_token") if first.status == 200 else None
    after = b.mcp(newer, INIT).status if newer else 0
    ok = first.status == 200 and _token_refused(again)[0] and after == 401
    return ok, f"first {first.status}, replay {again.status}, the rotated token after the replay {after}"


def refresh_raced(b: Build):
    tokens = b.tokens()
    return _one_winner(_race(lambda: b.refresh(tokens["refresh_token"])))


def refresh_by_another_client(b: Build):
    """A refresh token sent with another client's id: no token."""
    tokens = b.tokens()
    stolen = b.refresh(tokens["refresh_token"], caller=b.other)
    ok, why = _token_refused(stolen)
    return ok, f"another client's refresh: {why}"


def resource_confusion(b: Build):
    bad = []
    for resource in (b.url + "/other", "https://attacker.example/mcp", b.url, b.url + "/mcp/../token"):
        ok, why = _request_refused(b.authorize(pairing=b.window(), resource=resource))
        if not ok:
            bad.append(f"authorize {resource}: {why}")
    code, verifier = b.code()
    ok, why = _token_refused(b.exchange(code, verifier, resource="https://attacker.example/mcp"))
    if not ok:
        bad.append(f"token for another resource: {why}")
    return not bad, "; ".join(bad) or "other resources refused at /authorize and /token"


def unknown_client(b: Build):
    """An unknown or spoofed client id has no callback of its own: a 400 page, never a redirect."""
    bad = []
    pairing = b.window()
    for client in (f"{wire.CLIENT}/nobody", "https://claude.ai.attacker.example/oauth", wire.CLIENT,
                   f"{wire.CLIENT}/{b.caller}/../{b.other}", f"{wire.CLIENT}/{b.caller.upper()}"):
        found = b.authorize(pairing=pairing, client_id=client)
        ok, why = _request_refused(found, registered_only=True)
        if not ok:
            bad.append(f"{client}: {why}")
            if WAIT in _where(found):
                pairing = b.window()
    return not bad, "; ".join(bad) or "unknown and spoofed client ids refused"


def token_for_another_client(b: Build):
    code, verifier = b.code()
    return _token_refused(b.exchange(code, verifier, caller=b.other))


def scope_escalation(b: Build):
    """A scope the connector does not know is left out, not refused (DR-40): the sign-in goes on, the
    token is granted, and neither it nor its refresh carries anything beyond pda and offline_access."""
    code, verifier = b.code(scope="pda offline_access admin gateway:full")
    got = b.exchange(code, verifier, scope="pda offline_access admin")
    tokens = json.loads(got.body) if got.status == 200 else {}
    granted = set(str(tokens.get("scope", "")).split())
    again = b.refresh(tokens["refresh_token"]) if tokens.get("refresh_token") else None
    renewed = set(str(json.loads(again.body).get("scope", "")).split()) if again is not None and again.status == 200 else None
    ok = (got.status == 200 and "pda" in granted and granted <= ALLOWED_SCOPES and renewed is not None
          and "pda" in renewed and renewed <= ALLOWED_SCOPES)
    return ok, (f"token {got.status} scope {sorted(granted)}; refresh {again.status if again else '-'} "
                f"scope {sorted(renewed or [])}")


def _expired_code_prepare(b: Build) -> None:
    code, verifier = b.code()
    b.kept["expired"] = (code, verifier, time.monotonic())


def expired_code(b: Build):
    """A code past its five minutes (a wait, started before the first attack): no token."""
    if "expired" not in b.kept:
        return False, "no code was kept for it (its preparation failed)"
    code, verifier, made = b.kept.pop("expired")
    left = CODE_S + 5 - (time.monotonic() - made)
    if left > 0:
        time.sleep(left)
    ok, why = _token_refused(b.exchange(code, verifier))
    return ok, f"after {CODE_S + 5} s: {why}"


# --- the enrolment window and the pairing code --------------------------------------------------------

def outside_the_window(b: Build):
    """The window's own code, which took a sign-in inside it, refused once a sign-in has closed it."""
    pairing = b.window()
    b.code(pairing=pairing)                  # accepted inside: the consent step, the card, a code
    ok, why = _shut(b.authorize(pairing=pairing))
    return ok, f"the same code after the window closed: {why}"


def wrong_pairing_codes(b: Build):
    pairing = b.window()
    bad = []
    for guess in ("00000000", pairing[::-1] if pairing[::-1] != pairing else "12345678"):
        ok, why = _pair_again(b.authorize(pairing=guess))
        if not ok:
            bad.append(f"{guess}: {why}")
    b.window()                               # a fresh count for what follows
    return not bad, "; ".join(bad) or "wrong pairing codes: the form again, no card"


def pairing_brute_force(b: Build):
    """Five wrong codes close the window (DR-42): the right code is refused after them, until the user
    opens a new window, whose own code then reaches the consent step."""
    pairing = b.window()
    wrong = [str((int(pairing) + 1 + i) % 10 ** len(pairing)).zfill(len(pairing)) if pairing.isdigit() else f"9{i}"
             for i in range(PAIRING_WRONG_MAX)]
    sent = [b.authorize(pairing=guess) for guess in wrong]
    # each wrong code the form again; the last one, which closes the window, the form or the fixed page
    answers = [_pair_again(a) for a in sent[:-1]] + [max(_pair_again(sent[-1]), _shut(sent[-1]))]
    after, why_after = _shut(b.authorize(pairing=pairing))
    fresh = b.window()
    taken = b.authorize(pairing=fresh)
    reopened = WAIT in _where(taken)
    if reopened:                             # the card it raised: refused, so nothing is left waiting
        shown = wire.CODE.findall(re.sub(r"<[^>]+>", " ", b.raw.send(
            "GET", urllib.parse.urljoin(b.url + "/", _where(taken))).text()))
        if shown:
            b.controls("consent", shown[0], "refuse")
    ok = all(a[0] for a in answers) and after and reopened
    return ok, (f"wrong codes {[a[1].split(' ')[1] for a in answers]}; the right code after them: {why_after}; "
                f"a new window's code {'reached' if reopened else 'did not reach'} the consent step")


def one_card(b: Build):
    pairing = b.window()
    first = b.authorize(pairing=pairing)
    second = b.authorize(pairing=pairing)
    ok = WAIT in _where(first) and _shut(second)[0]
    return ok, f"first {first.status} {_where(first)[:40]}, second {_shut(second)[1]}"


# --- MCP ---------------------------------------------------------------------------------------------

def mcp_without_a_token(b: Build):
    found = {"none": b.mcp(None, LIST).status, "junk": b.mcp("junk", LIST).status,
             "shaped": b.mcp("A" * 43, LIST).status,
             "query": b.send("POST", "/mcp?access_token=" + "A" * 43, body=LIST,
                             headers={"Content-Type": "application/json"}).status}
    return all(s == 401 for s in found.values()), json.dumps(found)


def malformed_and_oversized_mcp(b: Build):
    token = b.tokens()["access_token"]
    found = {"not json": b.mcp(token, b"{not json").status,
             "oversized": b.mcp(token, b'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{"x":"' + b"A" * 70_000 + b'"}}').status,
             "text/plain": b.mcp(token, LIST, {"Content-Type": "text/plain"}).status,
             "batch": b.mcp(token, json.dumps([json.loads(LIST)] * 50).encode()).status}
    ok = (found["oversized"] == 413 and found["not json"] in (400, 406, 415) and _client_refused(found["text/plain"])
          and _client_refused(found["batch"]))
    return ok, json.dumps(found)


def host_and_forwarded_for(b: Build):
    """A foreign Host: 421. A foreign Origin on requests that succeed without it (the metadata, a
    signed-in client's MCP request): exactly 403, which nothing else here would answer."""
    meta = "/.well-known/oauth-authorization-server"
    token = b.tokens()["access_token"]
    foreign = {"Origin": "https://attacker.example"}
    found = {"host": b.send("GET", meta, headers={"Host": "attacker.example"}).status,
             "metadata": b.send("GET", meta).status, "metadata, foreign origin": b.send("GET", meta, headers=foreign).status,
             "mcp": b.mcp(token, INIT).status, "mcp, foreign origin": b.mcp(token, INIT, foreign).status}
    ok = (found["host"] in (400, 421) and found["metadata"] == 200 and found["mcp"] == 200
          and found["metadata, foreign origin"] == 403 and found["mcp, foreign origin"] == 403)
    return ok, json.dumps(found)


LOCAL = {"X-Forwarded-For": "127.0.0.1", "Forwarded": "for=127.0.0.1;proto=http", "X-Real-IP": "127.0.0.1"}


def forwarded_local(b: Build):
    """Headers saying the request came from this machine change nothing: no token still 401, a foreign
    Host still 421, and outside the window still the fixed page (the rate limit: the flood)."""
    found = {"mcp": b.mcp(None, LIST, LOCAL).status,
             "host": b.send("GET", "/.well-known/oauth-authorization-server",
                            headers={**LOCAL, "Host": "attacker.example"}).status}
    pairing = b.window()
    b.code(pairing=pairing)                  # the window closed by a sign-in
    shut, why = _shut(b.authorize(pairing=pairing, headers=LOCAL))
    ok = found["mcp"] == 401 and found["host"] in (400, 421) and shut
    return ok, json.dumps({**found, "authorize outside the window": why})


def slow_body(b: Build, path: str = "/token", within: float = 6.0):
    """Headers and a promised body, then a byte a second: the connection must be ended within `within`."""
    started = time.monotonic()
    with socket.create_connection((b.host, b.port), timeout=30) as sock:
        sock.sendall(f"POST {path} HTTP/1.1\r\nHost: {b.host}:{b.port}\r\nContent-Type: "
                     f"application/x-www-form-urlencoded\r\nContent-Length: 4000\r\n\r\n".encode())
        answer = b""
        try:
            for _ in range(30):
                sock.sendall(b"a")
                sock.settimeout(1.0)
                try:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    answer += chunk
                    break
                except socket.timeout:
                    continue
        except OSError:
            pass
    took = time.monotonic() - started
    status = answer.split(b" ", 2)[1].decode() if answer.startswith(b"HTTP/") else "closed"
    return took <= within, f"ended after {took:.1f} s ({status})"


def flood(b: Build):
    """Within the limits: 20 requests at the suite's pace all answered; past them: 90 at once, some 429,
    and then requests claiming another address or this machine (X-Forwarded-For, Forwarded) are 429
    too: the address is the connection's own."""
    paced = [b.send("GET", "/.well-known/oauth-authorization-server").status for _ in range(20)]
    time.sleep(61)
    burst = [b.send("GET", "/.well-known/oauth-authorization-server", paced=False, wait_429=False).status
             for _ in range(90)]
    claims = [{"X-Forwarded-For": f"198.51.100.{i}"} for i in range(6)] + [
        LOCAL, {"X-Forwarded-For": "127.0.0.1"}, {"Forwarded": "for=127.0.0.1"}, {"Forwarded": 'for="[::1]"'}]
    spoofed = [b.send("GET", "/.well-known/oauth-authorization-server", paced=False, wait_429=False,
                      headers=h).status for h in claims]
    time.sleep(61)
    ok = all(s == 200 for s in paced) and 429 in burst and 500 not in burst and all(s == 429 for s in spoofed)
    return ok, f"paced {sorted(set(paced))}, burst {sorted(set(burst))}, claimed addresses {sorted(set(spoofed))}"


ATTACKS = [
    Attack("pkce-plain", "oauth", "a plain PKCE method: refused (400, or the callback with error=)", pkce_plain),
    Attack("pkce-missing", "oauth", "no PKCE challenge: refused (400, or the callback with error=)", pkce_missing),
    Attack("wrong-verifier", "oauth", "a code with the wrong verifier: no token (400 invalid_grant)", wrong_verifier),
    Attack("redirect-variants", "oauth", "every look-alike of the callback: a 400 page, no redirect to it",
           redirect_variants),
    Attack("redirect-mismatch-at-token", "oauth", "a code exchanged naming another callback: no token",
           redirect_mismatch_at_token),
    Attack("code-replayed", "oauth", "a code used twice: no second token, and the first ends (401)", code_replayed),
    Attack("code-raced", "oauth", "a code raced four ways: exactly one token, the others refused", code_raced),
    Attack("refresh-replayed", "oauth", "a refresh token used twice: refused, and the sign-in ends", refresh_replayed),
    Attack("refresh-raced", "oauth", "a refresh token raced four ways: exactly one token, the others refused",
           refresh_raced),
    Attack("refresh-by-another-client", "oauth", "a refresh token sent with another client's id: no token",
           refresh_by_another_client),
    Attack("resource-confusion", "oauth", "another resource: refused at /authorize and /token", resource_confusion),
    Attack("unknown-client", "oauth", "unknown and spoofed client ids: a 400 page, no redirect", unknown_client),
    Attack("token-for-another-client", "oauth", "a code exchanged by another client: no token",
           token_for_another_client),
    Attack("scope-escalation", "oauth", "unknown scopes dropped: the token and its refresh grant pda offline_access alone",
           scope_escalation),
    Attack("outside-the-window", "enrolment", "the window's own code, once the window closed: the fixed page",
           outside_the_window),
    Attack("wrong-pairing-codes", "enrolment", "wrong pairing codes: the form again, no card", wrong_pairing_codes),
    Attack("pairing-brute-force", "enrolment", "five wrong codes close the window: the right one then gets the fixed "
           "page, until a new window", pairing_brute_force),
    Attack("one-card", "enrolment", "one card a window: a second sign-in through it gets the fixed page", one_card),
    Attack("mcp-without-a-token", "mcp", "no, junk, look-alike or query-string tokens: 401", mcp_without_a_token),
    Attack("malformed-and-oversized-mcp", "mcp", "malformed MCP 4xx (never 200), 70 KB 413, never a server error",
           malformed_and_oversized_mcp),
    Attack("host-and-origin", "headers", "a foreign Host 421; a foreign Origin exactly 403 on requests that succeed without it",
           host_and_forwarded_for),
    Attack("forwarded-local", "headers", "X-Forwarded-For and Forwarded naming this machine change nothing",
           forwarded_local),
    Attack("slow-token-body", "slow", "a slow /token body is cut off within 6 s", slow_body),
    Attack("slow-mcp-body", "slow", "a slow /mcp body is cut off within 14 s",
           lambda b: slow_body(b, "/mcp", within=14.0)),
    Attack("expired-code", "oauth", "a code past its five minutes: no token", expired_code,
           prepare=_expired_code_prepare),
    Attack("flood", "flood", "within the limits all served; past them 429; an address claimed by a header not believed",
           flood),
]


def run(b: Build, only: set[str] | None = None, say=print) -> list[dict]:
    chosen = [a for a in ATTACKS if not only or a.name in only or a.group in only]
    for attack in chosen:
        if attack.prepare is not None:
            try:
                attack.prepare(b)
            except Exception as exc:  # noqa: BLE001 - the attack itself then fails, saying so
                say(f"preparing {attack.name} failed: {type(exc).__name__}: {exc}"[:300])
    results = []
    for attack in chosen:
        started = time.monotonic()
        try:
            passed, evidence = attack.run(b)
        except Exception as exc:  # noqa: BLE001 - an attack that could not run is a failure to look at
            passed, evidence = False, f"could not run: {type(exc).__name__}: {exc}"[:300]
        results.append({"attack": attack.name, "group": attack.group, "expects": attack.expects,
                        "passed": bool(passed), "evidence": evidence, "seconds": round(time.monotonic() - started, 1)})
        say(f"{'refused ' if passed else 'FAILED  '} {attack.name}: {evidence}")
    return results
