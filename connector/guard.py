"""The guards (DR-41), outermost, before anything reaches the SDK or the gateway (PDA-56):

- **Host**: the public name alone (421 otherwise); an `Origin` sent must be the connector's or
  claude.ai's (403).
- **Paths**: the MCP path and OAuth's own endpoints; anything else a bare 404, with no body naming
  software or a version (PDA-44). The server sends no `Server` or `Date` header.
- **Rates** (429, PDA-47): RATE_PER_ADDRESS requests a rolling minute from one address, RATE_OVERALL
  from everyone; the overall limit is checked before an address is given a place, and the table
  of addresses holds TABLE_MAX at most, the least recently seen dropped first. The address is the
  connection's own; the last entry of `X-Forwarded-For` only when the connection comes from a
  proxy the settings trust (`connector.trusted_proxies`, empty by default: stage I's sidecar). An
  IPv6 address counts by its /64 (one network, however many addresses it rotates through).
- **Sizes** (413): MCP_BODY_MAX for the MCP path, FORM_MAX for the OAuth forms; a body must
  arrive within BODY_READ_S (408).
- **The spike close** (PDA-50): SPIKE refused sign-ins or tokens in a rolling window close the
  connector (one address, or one IPv6 /64, adds SPIKE_SHARE at most, so no one source alone can
  close it; a sign-in tried outside the enrolment window counts as a refusal): `/authorize`, `/token` and `/mcp` answer 503 in fixed words; the gateway is told (it
  closes its switch and raises a card), and the connector stays closed until the user reopens it on
  the page. A token this connector issued that has merely ended is not counted (a former sign-in
  retrying cannot close the door on its own re-enrolment).
- **The switch and sign-out**: for an MCP request carrying a token this connector holds as live,
  and for every `/token` request whatever it carries, the gateway's state is read first: every
  token of a sign-in begun before the user's sign-out is refused, no token is issued or rotated
  while the switch is off or the connector closed (nor while the gateway cannot be asked), and a
  spike close the user ended is lifted. Nothing else reaches the gateway but the sign-in's own
  questions (the window, the consent card, the state before a code is issued) and the refusal
  reports.
"""

from __future__ import annotations

import ipaddress
import json
import sys
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field

import anyio
from starlette.datastructures import Headers
from starlette.responses import HTMLResponse, JSONResponse, Response

from connector.link import LinkError

MCP_BODY_MAX = 64_000          # a question and a purpose are 2,000 characters each at most
FORM_MAX = 16_000
BODY_READ_S = 10.0
RATE_PER_ADDRESS = (60, 60)    # requests in a rolling minute from one address
RATE_OVERALL = (600, 60)       # and from everyone
SPIKE = (50, 600)              # refused sign-ins or tokens in a rolling ten minutes that close the connector
SPIKE_SHARE = 10               # of which one address (or IPv6 /64) counts this many at most
TABLE_MAX = 10_000             # addresses kept for the rates and the spike shares, least recently seen dropped
STATE_EVERY_S = 30             # while closed by a spike, the gateway is asked this often whether the user reopened it
CALLS_AT_ONCE = 4              # tool calls going into the gateway at once (it answers one ask at a time)
ORIGINS_EXTRA = ("https://claude.ai", "https://claude.com")
GATED = ("/authorize", "/token", "/mcp")
CLOSED = ("This connector is closed: the user closed it after many refused sign-ins. Nothing is answered "
          "through it until the user reopens it.")


class Rolling:
    """How many events in the last `seconds`, at most `limit` kept."""

    def __init__(self, limit: int, seconds: float, clock=time.monotonic):
        self.limit, self.seconds, self.clock = limit, seconds, clock
        self.times: deque = deque()

    def _trim(self) -> None:
        now = self.clock()
        while self.times and now - self.times[0] >= self.seconds:
            self.times.popleft()

    def hit(self) -> bool:
        """Counts one; False when the limit was reached already (not counted then)."""
        self._trim()
        if len(self.times) >= self.limit:
            return False
        self.times.append(self.clock())
        return True

    def count(self) -> int:
        self._trim()
        return len(self.times)


class PerAddress:
    """A rolling count for each address, TABLE_MAX addresses at most (the least recently seen dropped)."""

    def __init__(self, limit: int, seconds: float, clock=time.monotonic, most: int = TABLE_MAX):
        self.limit, self.seconds, self.clock, self.most = limit, seconds, clock, most
        self.each: OrderedDict[str, Rolling] = OrderedDict()

    def full(self, key: str) -> bool:
        found = self.each.get(key)
        if found is None:
            return False
        self.each.move_to_end(key)
        return found.count() >= self.limit

    def hit(self, key: str) -> bool:
        found = self.each.get(key)
        if found is None:
            found = self.each[key] = Rolling(self.limit, self.seconds, clock=self.clock)
            while len(self.each) > self.most:
                self.each.popitem(last=False)
        self.each.move_to_end(key)
        return found.hit()


class Limits:
    def __init__(self, clock=time.monotonic, most: int = TABLE_MAX):
        self.clock = clock
        self.overall = Rolling(*RATE_OVERALL, clock=clock)
        self.per = PerAddress(*RATE_PER_ADDRESS, clock=clock, most=most)

    @property
    def each(self) -> OrderedDict:
        return self.per.each

    def allow(self, address: str) -> bool:
        """One request from `address` (a rate key): refused when its own limit or the overall one is
        reached. An address gets a place in the table only once the overall limit let it through."""
        if self.per.full(address) or not self.overall.hit():
            return False
        return self.per.hit(address)


def log(record: dict) -> None:
    """The connector's own output: routes, statuses and reasons; never a token, a code, a query, an
    address, a question or an answer."""
    print("connector: " + json.dumps(record, sort_keys=True), file=sys.stderr, flush=True)


@dataclass
class Settings:
    public: str                    # https://<name> (or http://127.0.0.1:<port> for tests)
    trusted_proxies: tuple = field(default_factory=tuple)   # ip_network objects (connector.trusted_proxies)

    @property
    def hosts(self) -> frozenset:
        from urllib.parse import urlparse

        p = urlparse(self.public)
        name = p.netloc.lower()
        default = {"https": ":443", "http": ":80"}.get(p.scheme, "")
        return frozenset({name, name + default} if p.port is None else {name})

    @property
    def origin(self) -> str:
        from urllib.parse import urlparse

        p = urlparse(self.public)
        return f"{p.scheme}://{p.netloc}".lower()


class Door:
    """The connector's state shared by the guard and the tools: the spike close and the rates."""

    def __init__(self, store, link, clock=time.monotonic):
        self.store, self.link, self.clock = store, link, clock
        self.limits = Limits(clock)
        self.refusals = Rolling(SPIKE[0] * 100, SPIKE[1], clock=clock)
        self.shares = PerAddress(SPIKE_SHARE, SPIKE[1], clock=clock)
        kept = store.closed()
        self.closed, self.told, self.spiked = kept["closed"], kept["told"], kept["refused"]
        self.asked_at = -float("inf")
        self.calls = anyio.Semaphore(CALLS_AT_ONCE)

    async def refused(self, why: str, address: str | None) -> None:
        """One refused sign-in or token: reported to the gateway's log (which bounds what it writes),
        counted for the spike while its address has not added its share (SPIKE_SHARE) already."""
        try:
            await self.link.refused(why, address)
        except LinkError:
            pass
        if not self.shares.hit(rate_key(address or "?")):
            return                      # one source alone cannot close the connector
        self.refusals.hit()
        if not self.closed and self.refusals.count() >= SPIKE[0]:
            self.closed, self.told, self.spiked = True, False, self.refusals.count()
            self.store.set_closed(True, False, self.spiked)
            log({"event": "spike", "refused": self.spiked})
            await self._tell()

    async def _tell(self) -> None:
        self.asked_at = self.clock()
        try:
            await self.link.spike(self.spiked)
        except LinkError:
            return
        self.told = True
        self.store.set_closed(True, True, self.spiked)

    async def is_closed(self) -> bool:
        """Closed by a spike until the gateway says the user reopened it; never reopened alone, and
        never while the gateway cannot be asked."""
        if self.closed and self.clock() - self.asked_at >= STATE_EVERY_S:
            if not self.told:
                await self._tell()
                return self.closed
            self.asked_at = self.clock()
            try:
                state = await self.link.state()
            except LinkError:
                return self.closed
            if not state.get("closed"):
                self.closed = False
                self.refusals.times.clear()
                self.store.set_closed(False, True, 0)
                log({"event": "reopened"})
        return self.closed

    async def follow(self) -> dict | None:
        """Before a call with a live token: the user's sign-out, read from the gateway now."""
        return await read_state(self.link, self.store)


async def read_state(link, store) -> dict | None:
    """The gateway's state now (the switch, a spike close, the window, the sign-out), with the
    user's sign-out applied to the store at once; None when the gateway cannot be asked."""
    try:
        state = await link.state()
    except LinkError:
        return None
    at = state.get("signed_out_at")
    if isinstance(at, (int, float)) and not isinstance(at, bool) and store.sign_out(float(at)):
        log({"event": "signed-out"})
    return state


def shut(state: dict | None) -> bool:
    """Whether no token or code may be issued: the gateway could not be asked, the switch is off,
    or a spike closed the connector."""
    return state is None or not state.get("on") or bool(state.get("closed"))


def _ip(text: str):
    try:
        return ipaddress.ip_address(text.strip().strip("[]"))
    except ValueError:
        return None


def trusted_networks(items) -> tuple:
    """connector.trusted_proxies as networks (an address is a network of one)."""
    return tuple(ipaddress.ip_network(str(x).strip(), strict=False) for x in items or () if str(x).strip())


def client_address(headers: Headers, scope, trusted: tuple = ()) -> str:
    """The caller's address: the connection's own, or the last `X-Forwarded-For` entry when the
    connection comes from a trusted proxy (the entry that proxy added). An address alone, else "?"."""
    peer = _ip(str((scope.get("client") or ("?",))[0]))
    if peer is not None and any(peer.version == net.version and peer in net for net in trusted):
        # Every header line, joined: a proxy that adds a line of its own puts its entry last, after
        # any line the caller sent.
        forwarded = ",".join(headers.getlist("x-forwarded-for"))
        if forwarded:
            last = _ip(forwarded.split(",")[-1])
            if last is not None:
                return str(last)
    return str(peer) if peer is not None else "?"


def rate_key(address: str) -> str:
    """What the rates and the spike shares count by: an IPv4 address, or an IPv6 address's /64."""
    found = _ip(address)
    if found is None:
        return "?"
    if found.version == 6:
        if found.ipv4_mapped is not None:
            return str(found.ipv4_mapped)
        return str(ipaddress.ip_network(f"{found}/64", strict=False))
    return str(found)


def closed_answer(path: str) -> Response:
    if path == "/token":
        return JSONResponse({"error": "temporarily_unavailable"}, 503, headers={"Cache-Control": "no-store"})
    if path == "/mcp":
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": CLOSED}}, 503)
    return HTMLResponse(f"<!doctype html><title>Closed</title><p>{CLOSED}</p>", 503,
                        headers={"Cache-Control": "no-store"})


async def _buffer(receive, cap: int):
    body = bytearray()
    while True:
        message = await receive()
        if message["type"] != "http.request":
            break
        body.extend(message.get("body", b""))
        if len(body) > cap:
            return None, receive
        if not message.get("more_body", False):
            break
    sent = {"done": False}

    async def replay():
        if not sent["done"]:
            sent["done"] = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}
        return await receive()

    return bytes(body), replay


class Guard:
    def __init__(self, app, door: Door, settings: Settings, routes: tuple[str, ...]):
        self.app, self.door, self.settings, self.routes = app, door, settings, routes
        self.origins = {settings.origin, *ORIGINS_EXTRA}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        path = scope["path"]
        status = {"code": None}
        body: bytes | None = None

        async def sent(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        address = client_address(headers, scope, self.settings.trusted_proxies)
        try:
            if (headers.get("host") or "").lower() not in self.settings.hosts:
                return await Response(status_code=421)(scope, receive, sent)
            origin = headers.get("origin")
            if origin is not None and origin.lower() not in self.origins:
                return await Response(status_code=403)(scope, receive, sent)
            if not self.door.limits.allow(rate_key(address)):
                return await Response(status_code=429)(scope, receive, sent)
            if path not in self.routes:
                return await Response(status_code=404)(scope, receive, sent)
            if path in GATED and await self.door.is_closed():
                return await closed_answer(path)(scope, receive, sent)
            if scope["method"] in ("POST", "PUT", "PATCH"):
                cap = MCP_BODY_MAX if path == "/mcp" else FORM_MAX
                length = headers.get("content-length")
                if length is not None and (not length.isdigit() or int(length) > cap):
                    return await Response(status_code=413)(scope, receive, sent)
                try:
                    with anyio.fail_after(BODY_READ_S):
                        body, receive = await _buffer(receive, cap)
                except TimeoutError:
                    return await Response(status_code=408)(scope, receive, sent)
                if body is None:
                    return await Response(status_code=413)(scope, receive, sent)
            if path == "/mcp":
                scheme, _, raw = (headers.get("authorization") or "").partition(" ")
                if scheme.lower() == "bearer" and self.door.store.known(raw.strip(), "access") == "live":
                    await self.door.follow()
            await self.app(scope, receive, sent)
        finally:
            code = status["code"]
            extra = scope.get("pda.refused")
            if extra:                  # a sign-in tried outside the enrolment window (connector/oauth.py)
                await self.door.refused(extra, address)
            if (path in ("/authorize", "/token") and code in (400, 401)) or \
                    (path == "/mcp" and code == 401 and "authorization" in headers):
                if self._ended(path, headers, body):
                    log({"route": path, "status": code, "refused": "ended"})
                else:
                    await self.door.refused(f"{path.strip('/')}-{code}", address)
            if path in self.routes:
                log({"route": path, "status": code})

    def _ended(self, path: str, headers: Headers, body: bytes | None) -> bool:
        """A refusal no guess makes: a token this connector issued that has ended (not counted)."""
        store = self.door.store
        if path == "/mcp":
            scheme, _, raw = (headers.get("authorization") or "").partition(" ")
            return scheme.lower() == "bearer" and store.known(raw.strip(), "access") == "ended"
        if path == "/token" and body:
            from urllib.parse import parse_qs

            try:
                form = parse_qs(body.decode("ascii"), max_num_fields=20)
            except (UnicodeDecodeError, ValueError):
                return False
            if form.get("grant_type") == ["refresh_token"] and len(form.get("refresh_token") or []) == 1:
                return store.known(form["refresh_token"][0], "refresh") == "ended"
        return False
