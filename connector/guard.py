"""The guards (DR-41), outermost, before anything reaches the SDK or the gateway (PDA-56):

- **Host**: the public name alone (421 otherwise); an `Origin` sent must be the connector's or one of the
  served clients' callbacks' origins (403): claude.ai's and claude.com's with claude.ai alone, ChatGPT's too only
  while `connector.clients` chooses it (DR-224).
- **Paths**: the MCP path and OAuth's own endpoints; anything else a bare 404, with no body naming
  software or a version (PDA-44), answered before any rate counts it (it costs no more than a 429,
  and so cannot fill a limit). The server sends no `Server` or `Date` header.
- **Rates** (429, PDA-47): RATE_PER_ADDRESS requests a rolling minute from one address, RATE_OVERALL
  from everyone; the overall limit is checked before an address is given a place, and the table
  of addresses holds TABLE_MAX at most, the least recently seen dropped first. The address is the
  connection's own; the last entry of `X-Forwarded-For` only when the connection comes from a
  proxy the settings trust (`connector.trusted_proxies`, empty by default: stage I's sidecar). An
  IPv6 address counts by its /64 (one network, however many addresses it rotates through). The
  user's own signed-in client is counted apart, with limits of its own (the same numbers), and
  never draws on the anonymous ones, so anonymous traffic cannot spend its share (the security
  review; the third review): an MCP request with a live token, an MCP request with an access token
  of this connector that has expired while its sign-in still holds a live refresh token (the
  client's next step is the refresh), and a refresh at `/token` with a live refresh token. Whether
  a request is one of these is decided before the anonymous limits, by looking its token up in the
  store; a request carrying a token of the store's shape at `/mcp`, and every POST to `/token`
  (whose form is read for it, at most FORM_MAX within PRE_LIMIT_READ_S, and at most
  PRE_LIMIT_READS such reads at once from everyone and PRE_LIMIT_PER_ADDRESS from one address: 429
  past that; an address past its look-up allowance never takes one of the PRE_LIMIT_READS places,
  only one read at a time of its own, from PAST_ALLOWANCE_READS shared by all such addresses, so
  one address cannot hold the places the user's refresh needs: the review; one network, an IPv4 /24
  or an IPv6 /48, holds PRE_LIMIT_PER_SHARE at most, and PRE_LIMIT_KEPT places are kept for networks
  this process has seen carrying a live token, so many addresses of one allocation cannot hold
  them all either: Part J's second review; such a network holds PRE_LIMIT_PER_LIVE_SHARE at once:
  Part J2's review), is looked up LOOKUP_PER_ADDRESS
  times a rolling minute from one address at most, and refused 429 past that before the store is
  read (twice what the live limit lets one address make). A token this process issued and has not
  found ended since (`Store.remembered`, memory only) skips that allowance, so others sharing the
  user's client's address (an AI service's egress) cannot spend it for them; the store is still read
  for its liveness (stage J, step 0).
- **Sizes** (413): MCP_BODY_MAX for the MCP path, FORM_MAX for the OAuth forms; a body must
  arrive within BODY_READ_S (408).
- **The spike close** (PDA-50): SPIKE refused guesses in a rolling window close the connector to
  sign-ins. A guess is a refusal that could be one: a token or code of the store's shape
  (`TOKEN_SHAPE`) refused at `/mcp` or `/token`, or a wrong pairing code; junk, a sign-in tried
  outside the window and an unknown client are reported to the log but not counted. One network
  (an IPv4 /24, an IPv6 /48) adds SPIKE_SHARE at most, so no one source alone can close it. Closed,
  `/authorize`, a code's exchange at `/token` and `/mcp` without a live token answer 503 in fixed
  words; a live token's MCP requests and a live refresh token's refresh are still served (the
  close is against guessing, not against the user's own signed-in client). The gateway is told (it
  raises a card; it refuses new sign-ins, not the calls of registered ones), and the connector stays
  closed until the user reopens it on the page. A token this connector issued that has merely
  ended is not counted (a former sign-in retrying cannot close the door on its own re-enrolment).
- **The switch and sign-out**: for an MCP request carrying a token this connector holds as live,
  and for every `/token` request whatever it carries, the gateway's state is read first: every
  token of a sign-in begun before the user's sign-out is refused, no token is issued or rotated
  while the switch is off (nor while the gateway cannot be asked), no code is exchanged while a
  spike closed the connector, and a spike close the user ended is lifted. While the switch is off
  (or the gateway cannot be asked), an MCP request with a live token that is not a tool call
  (`initialize`, `tools/list`, the event stream) gets 503 in fixed words; a tool call goes on to
  the gateway, which refuses it `connector-off` in fixed words and logs it (PDA-46). Nothing else reaches the gateway but the sign-in's own
  questions (the window, the consent card, the state before a code is issued) and the refusal
  reports.
"""

from __future__ import annotations

import ipaddress
import json
import re
import sys
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field

import anyio
from starlette.datastructures import Headers
from starlette.responses import HTMLResponse, JSONResponse, Response

from connector.link import LinkError

PAIRING_GUESS = "authorize-pairing"   # a wrong pairing code (connector/oauth.py's PAIRING_REFUSAL): a guess

MCP_BODY_MAX = 64_000          # a question and a purpose are 2,000 characters each at most
FORM_MAX = 16_000
BODY_READ_S = 10.0
PRE_LIMIT_READ_S = 2.0         # a /token form read before any rate limit must arrive within this
PRE_LIMIT_READS = 32           # and at most this many such reads at once, from everyone
PRE_LIMIT_PER_ADDRESS = 2      # and this many at once from one address (a rate key)
PRE_LIMIT_PER_SHARE = 4        # and this many at once from one network (a share key: an IPv4 /24, an IPv6 /48)
PRE_LIMIT_KEPT = 8             # of the PRE_LIMIT_READS, this many kept for networks seen with a live token
PRE_LIMIT_PER_LIVE_SHARE = 8   # and a network seen with a live token holds this many at once (not PRE_LIMIT_PER_SHARE)
LIVE_SHARES_MAX = 256          # networks remembered as seen with a live token (memory only), oldest dropped
PAST_ALLOWANCE_READS = 8       # reads of addresses past their look-up allowance: one each, this many in all
RATE_PER_ADDRESS = (60, 60)    # requests in a rolling minute from one address
RATE_OVERALL = (600, 60)       # and from everyone
LOOKUP_PER_ADDRESS = (120, 60)  # requests whose token is looked up in the store, a rolling minute from one address
SPIKE = (50, 600)              # refused guesses in a rolling ten minutes that close the connector to sign-ins
SPIKE_SHARE = 10               # of which one network (an IPv4 /24, an IPv6 /48) counts this many at most
TABLE_MAX = 10_000             # addresses kept for the rates and the spike shares, least recently seen dropped
STATE_EVERY_S = 30             # while closed by a spike, the gateway is asked this often whether the user reopened it
CALLS_AT_ONCE = 4              # tool calls going into the gateway at once (it answers one ask at a time)
COUNTED = (408, 413, 421, 429)  # refusals a flood can send past every limit: counted, never a line each (DR-138, DR-163)
COUNTS_EVERY_S = 60            # and their totals written at most this often, by a timer (DR-163)
FORM_FIELDS_MAX = 20           # a /token form with more fields than this, a non-ASCII byte or a field twice: 400
GATED = ("/authorize", "/token", "/mcp")
CLOSED = ("This connector is closed: the user closed it after many refused sign-ins. Nothing is answered "
          "through it until the user reopens it.")
OFF = ("This connector is switched off: its owner turned outside access off. Nothing is answered through it "
       "until they turn it on again.")
# The gateway could not be asked (a restart, a fault): refused as while off, fail closed, but never in the switch's
# words, which mean the user's choice alone (DR-41; the review of DR-395).
UNASKED = ("This connector cannot reach its gateway just now: nothing is answered through it until it can. Try again "
           "in a minute.")
# A token or code as the store makes them (secrets.token_urlsafe(32)): a refusal of anything else is
# junk, not a guess, and is not counted toward the spike close.
TOKEN_SHAPE = re.compile(r"[A-Za-z0-9_-]{43}")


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
        # The user's signed-in client: limits of their own, which anonymous traffic cannot spend.
        self.live_overall = Rolling(*RATE_OVERALL, clock=clock)
        self.live_per = PerAddress(*RATE_PER_ADDRESS, clock=clock, most=most)
        # Looking a request's token up in the store, before the limits above: per address alone.
        self.lookups = PerAddress(*LOOKUP_PER_ADDRESS, clock=clock, most=most)

    @property
    def each(self) -> OrderedDict:
        return self.per.each

    def allow(self, address: str, live: bool = False) -> bool:
        """One request from `address` (a rate key): refused when its own limit or the overall one is
        reached. An address gets a place in the table only once the overall limit let it through.
        `live`: the user's signed-in client (a live token's MCP request, an expired access token of
        a live sign-in, a live refresh), counted by limits of its own and never by the anonymous ones."""
        per, overall = (self.live_per, self.live_overall) if live else (self.per, self.overall)
        if per.full(address) or not overall.hit():
            return False
        return per.hit(address)

    def look(self, address: str) -> bool:
        """One look-up of a request's token in the store from `address` (a rate key): refused past
        LOOKUP_PER_ADDRESS a rolling minute, before the store is read."""
        return self.lookups.hit(address)


def log(record: dict) -> None:
    """The connector's own output: routes, statuses and reasons; never a token, a code, a query, an
    address, a question or an answer."""
    print("connector: " + json.dumps(record, sort_keys=True), file=sys.stderr, flush=True)


class Tally:
    """The refusals a flood can send at any rate (COUNTED, and a foreign origin's 403, refused before
    any limit), counted by route and status rather than written one line each, which let one address
    fill the disk under the store with Docker's log (round 8 review, DR-138): one line of totals at
    most every COUNTS_EVERY_S, the first refusal after a quiet minute at once. The rest is written by
    a timer (`run`, in the app's lifespan) at most COUNTS_EVERY_S after the refusal, and at shutdown
    (`flush`), never only at the next request (round 9 review, DR-163)."""

    def __init__(self, clock=time.monotonic, every: float = COUNTS_EVERY_S):
        self.clock, self.every = clock, every
        self.counts: dict[str, int] = {}
        self.told = -float("inf")

    async def run(self, sleep=None) -> None:
        """Write what is held as soon as its minute is up: sleeps until the last line's minute ends (at
        most COUNTS_EVERY_S), then writes the totals if any; forever, until cancelled."""
        sleep = sleep or anyio.sleep
        while True:
            wait = self.told + self.every - self.clock()
            await sleep(wait if 0 < wait <= self.every else self.every)
            self.due()

    def flush(self) -> None:
        """At shutdown: whatever is held, at once."""
        if self.counts:
            log({"refused": dict(self.counts)})
            self.counts.clear()
            self.told = self.clock()

    def count(self, route: str, status) -> None:
        key = f"{route} {status}"
        self.counts[key] = self.counts.get(key, 0) + 1
        self.due()

    def due(self) -> None:
        now = self.clock()
        if self.counts and now - self.told >= self.every:
            log({"refused": dict(self.counts)})
            self.counts.clear()
            self.told = now


@dataclass
class Settings:
    public: str                    # https://<name> (or http://127.0.0.1:<port> for tests)
    trusted_proxies: tuple = field(default_factory=tuple)   # ip_network objects (connector.trusted_proxies)
    # The served clients' callbacks' origins (connector.oauth.client_origins, DR-224): claude.ai's alone gives
    # https://claude.ai and https://claude.com; an untested client adds its own only while it is chosen.
    client_origins: tuple = field(default_factory=tuple)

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
        self.tally = Tally(clock)          # the refusals counted, not written one by one (DR-138, DR-163)
        self.refusals = Rolling(SPIKE[0] * 100, SPIKE[1], clock=clock)
        self.shares = PerAddress(SPIKE_SHARE, SPIKE[1], clock=clock)
        kept = store.closed()
        self.closed, self.told, self.spiked = kept["closed"], kept["told"], kept["refused"]
        self.asked_at = -float("inf")
        self.calls = anyio.Semaphore(CALLS_AT_ONCE)

    async def refused(self, why: str, address: str | None, guess: bool = True) -> None:
        """One refused sign-in or token: reported to the gateway's log (which bounds what it writes);
        when it could be a guess (`guess`), counted for the spike while its network has not added its
        share (SPIKE_SHARE) already."""
        try:
            await self.link.refused(why, address)
        except LinkError:
            pass
        if not guess:
            return                      # junk or a shut window: no guess at anything
        if not self.shares.hit(share_key(address or "?")):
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


def shut(state: dict | None, signing_in: bool = True) -> bool:
    """Whether no token or code may be issued: the gateway could not be asked, the switch is off,
    or (for a new sign-in: a code, a code's exchange) a spike closed the connector. A live sign-in's
    refresh (`signing_in` False) is not shut by a spike close."""
    return state is None or not state.get("on") or (signing_in and bool(state.get("closed")))


def only_tool_calls(method: str, body: bytes | None) -> bool:
    """Whether an MCP request is tool calls alone (a JSON-RPC `tools/call`, or a batch of them), with
    any notification beside them (which asks for nothing back)."""
    if method != "POST" or not body:
        return False
    try:
        found = json.loads(body)
    except ValueError:
        return False
    items = found if isinstance(found, list) else [found]
    return bool(items) and all(isinstance(i, dict) and (i.get("method") == "tools/call" or (
        isinstance(i.get("method"), str) and i["method"].startswith("notifications/") and "id" not in i))
        for i in items)


def bearer(headers: Headers) -> str | None:
    scheme, _, raw = (headers.get("authorization") or "").partition(" ")
    return raw.strip() if scheme.lower() == "bearer" and raw.strip() else None


def shaped(value) -> bool:
    """Whether a token or code has the store's shape: refused, it could have been a guess."""
    return isinstance(value, str) and TOKEN_SHAPE.fullmatch(value) is not None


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
    """What the rates count by: an IPv4 address, or an IPv6 address's /64."""
    found = _ip(address)
    if found is None:
        return "?"
    if found.version == 6:
        if found.ipv4_mapped is not None:
            return str(found.ipv4_mapped)
        return str(ipaddress.ip_network(f"{found}/64", strict=False))
    return str(found)


def share_key(address: str) -> str:
    """What the spike shares count by: an IPv4 /24, or an IPv6 /48 (one ordinary allocation: one
    server's or one site's addresses are one share, however many it rotates through)."""
    found = _ip(address)
    if found is None:
        return "?"
    if found.version == 6 and found.ipv4_mapped is not None:
        found = found.ipv4_mapped
    bits = 24 if found.version == 4 else 48
    return str(ipaddress.ip_network(f"{found}/{bits}", strict=False))


def off_answer() -> Response:
    return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": OFF}}, 503)


def unasked_answer() -> Response:
    return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": UNASKED}}, 503)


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
        self.origins = {settings.origin, *(o.lower() for o in settings.client_origins)}
        self.reading = 0           # /token form reads before any rate limit, in flight now (within allowance)
        self.reading_past = 0      # those of addresses past their look-up allowance
        self.reading_from: dict[str, int] = {}   # in flight now, by rate key
        self.reading_share: dict[str, int] = {}  # in flight now (within allowance), by share key
        self.live_shares: OrderedDict = OrderedDict()   # share keys seen carrying a live token
        self.tally = door.tally                         # the refusals counted, not written one by one

    def seen_live(self, share: str) -> None:
        self.live_shares[share] = True
        self.live_shares.move_to_end(share)
        while len(self.live_shares) > LIVE_SHARES_MAX:
            self.live_shares.popitem(last=False)

    def _place_free(self, share: str) -> bool:
        """Whether a read within its allowance from this network may take one of the
        PRE_LIMIT_READS places: PRE_LIMIT_PER_SHARE per network, and the last PRE_LIMIT_KEPT for a
        network seen carrying a live token, which holds PRE_LIMIT_PER_LIVE_SHARE at once (so the
        user's own network, busy with several clients, can still reach the kept places: Part J2's
        review, 6)."""
        live = share in self.live_shares
        if self.reading_share.get(share, 0) >= (PRE_LIMIT_PER_LIVE_SHARE if live else PRE_LIMIT_PER_SHARE):
            return False
        room = PRE_LIMIT_READS if live else PRE_LIMIT_READS - PRE_LIMIT_KEPT
        return self.reading < room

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
        foreign = False            # a foreign origin's 403, before any limit: counted (Tally)
        try:
            if (headers.get("host") or "").lower() not in self.settings.hosts:
                return await Response(status_code=421)(scope, receive, sent)
            origin = headers.get("origin")
            if origin is not None and origin.lower() not in self.origins:
                foreign = True
                return await Response(status_code=403)(scope, receive, sent)
            if path not in self.routes:
                # Before any rate: a bare 404 costs no more than a 429, and fills no limit.
                return await Response(status_code=404)(scope, receive, sent)
            key = rate_key(address)
            # The user's signed-in client, decided before the anonymous limits (only a token of the
            # store's shape at /mcp, and a POST to /token, is looked up; LOOKUP_PER_ADDRESS a minute
            # from one address at most): a live token's MCP request, an expired access token of a
            # sign-in that can still refresh, a live refresh. Limits of their own, and a spike close
            # does not refuse them.
            token = bearer(headers) if path == "/mcp" else None
            live = renewing = refresh = read = False
            store = self.door.store
            if path == "/mcp" and shaped(token):
                if not store.remembered(token) and not self.door.limits.look(key):
                    return await Response(status_code=429)(scope, receive, sent)
                found = store.known(token, "access")
                live = found == "live"
                renewing = found == "ended" and store.renewable(token)
                if not (live or renewing):
                    store.forget(token)
            elif path == "/token" and scope["method"] == "POST":
                # The allowance first; past it, the form is still read (within the overall cap) so
                # that a refresh token this process issued can skip it.
                # One address holds PRE_LIMIT_PER_ADDRESS reads at once at most; past its allowance,
                # one, and never one of the PRE_LIMIT_READS places others' refreshes need.
                allowed = self.door.limits.look(key)
                mine = self.reading_from.get(key, 0)
                share = share_key(address)
                if allowed:
                    if mine >= PRE_LIMIT_PER_ADDRESS or not self._place_free(share):
                        return await Response(status_code=429)(scope, receive, sent)
                    self.reading += 1
                    self.reading_share[share] = self.reading_share.get(share, 0) + 1
                elif mine or self.reading_past >= PAST_ALLOWANCE_READS:
                    return await Response(status_code=429)(scope, receive, sent)
                else:
                    self.reading_past += 1
                self.reading_from[key] = mine + 1
                try:
                    refused, body, receive = await self._read_body(path, headers, receive, PRE_LIMIT_READ_S)
                finally:
                    if allowed:
                        self.reading -= 1
                        others = self.reading_share.get(share, 1) - 1
                        if others > 0:
                            self.reading_share[share] = others
                        else:
                            self.reading_share.pop(share, None)
                    else:
                        self.reading_past -= 1
                    left = self.reading_from.get(key, 1) - 1
                    if left > 0:
                        self.reading_from[key] = left
                    else:
                        self.reading_from.pop(key, None)
                if refused is not None:
                    return await refused(scope, receive, sent)
                read = True
                if not allowed and not store.remembered(self._refresh_token(body)):
                    return await Response(status_code=429)(scope, receive, sent)
                refresh = self._live_refresh(body)
            if live or renewing or refresh:
                self.seen_live(share_key(address))
            if not self.door.limits.allow(key, live or renewing or refresh):
                return await Response(status_code=429)(scope, receive, sent)
            if path in GATED and path != "/token" and not (live or renewing) and await self.door.is_closed():
                return await closed_answer(path)(scope, receive, sent)
            if scope["method"] in ("POST", "PUT", "PATCH") and not read:
                refused, body, receive = await self._read_body(path, headers, receive)
                if refused is not None:
                    return await refused(scope, receive, sent)
            if path == "/token" and self._form(body) is None:
                # A form the guard cannot read as the handler does (more than FORM_FIELDS_MAX fields, a
                # byte past ASCII, a field twice) never reaches the handler: a code in it could be
                # exchanged while no guess was counted (round 9 review, DR-163).
                return await JSONResponse({"error": "invalid_request", "error_description":
                                           "the form must be ASCII, with each field once"}, 400)(scope, receive, sent)
            if path == "/token" and not refresh and await self.door.is_closed():
                return await closed_answer(path)(scope, receive, sent)
            if live:
                # The user's sign-out first; while the switch is off, only a tool call goes on (the
                # gateway refuses it `connector-off` in fixed words and logs it, PDA-46): anything
                # else (initialize, tools/list, the event stream) gets 503 in fixed words.
                state = await self.door.follow()
                if state is None:
                    return await unasked_answer()(scope, receive, sent)
                if not state.get("on") and not only_tool_calls(scope["method"], body):
                    return await off_answer()(scope, receive, sent)
            await self.app(scope, receive, sent)
        finally:
            code = status["code"]
            extra = scope.get("pda.refused")
            if extra:                  # a sign-in outside the window, or a wrong pairing code (connector/oauth.py)
                await self.door.refused(extra, address, guess=extra == PAIRING_GUESS)
            if (path in ("/authorize", "/token") and code in (400, 401)) or \
                    (path == "/mcp" and code == 401 and "authorization" in headers):
                if self._ended(path, headers, body):
                    log({"route": path, "status": code, "refused": "ended"})
                else:
                    await self.door.refused(f"{path.strip('/')}-{code}", address,
                                            guess=self._a_guess(path, headers, body))
            if path in self.routes:
                if foreign or code in COUNTED:
                    self.tally.count(path, code)
                else:
                    log({"route": path, "status": code})
                    self.tally.due()

    @staticmethod
    async def _read_body(path: str, headers: Headers, receive, within: float = BODY_READ_S):
        """The request's body, at most its path's cap, within `within` seconds: (None, body,
        receive), or (the refusal, None, receive): 413 too big, 408 too slow."""
        cap = MCP_BODY_MAX if path == "/mcp" else FORM_MAX
        length = headers.get("content-length")
        if length is not None and (not length.isdigit() or int(length) > cap):
            return Response(status_code=413), None, receive
        try:
            with anyio.fail_after(within):
                body, receive = await _buffer(receive, cap)
        except TimeoutError:
            return Response(status_code=408), None, receive
        if body is None:
            return Response(status_code=413), None, receive
        return None, body, receive

    @staticmethod
    def _form(body: bytes | None) -> dict | None:
        """A /token form as the guard reads it, or None when it cannot be read the one way the handler reads
        it too: a byte past ASCII, more than FORM_FIELDS_MAX fields, or a field sent twice (blank ones
        included). Such a form is refused 400 before the handler (DR-163)."""
        from urllib.parse import parse_qsl

        if not body:
            return {}
        try:
            pairs = parse_qsl(body.decode("ascii"), keep_blank_values=True, max_num_fields=FORM_FIELDS_MAX)
        except (UnicodeDecodeError, ValueError):
            return None
        form: dict[str, list[str]] = {}
        for key, value in pairs:
            if key in form:
                return None
            form[key] = [value]
        return form

    @staticmethod
    def _fields(body: bytes | None) -> dict:
        """Every field of a body, however many, any byte, a field twice: for counting a guess alone."""
        from urllib.parse import parse_qs

        if not body:
            return {}
        try:
            return parse_qs(body.decode("latin-1"), keep_blank_values=True)
        except ValueError:
            return {}

    def _refresh_token(self, body: bytes | None) -> str | None:
        """The one refresh token of a refresh's form, if it has the store's shape."""
        form = self._form(body) or {}
        given = form.get("refresh_token") or []
        if form.get("grant_type") == ["refresh_token"] and len(given) == 1 and shaped(given[0]):
            return given[0]
        return None

    def _live_refresh(self, body: bytes | None) -> bool:
        """A refresh with a live refresh token: the user's own signed-in client, not a sign-in."""
        given = self._refresh_token(body)
        if given is None:
            return False
        if self.door.store.known(given, "refresh") == "live":
            return True
        self.door.store.forget(given)
        return False

    def _a_guess(self, path: str, headers: Headers, body: bytes | None) -> bool:
        """Whether a refusal could be a guess: a token or code of the store's shape."""
        if path == "/mcp":
            return shaped(bearer(headers))
        if path == "/token":
            form = self._fields(body)
            # any value of the shape, a field sent twice included: the token handler reads the last of them,
            # so a junk first copy never keeps a guess out of the count (DR-136); a form refused 400 for its
            # shape too (DR-163)
            return any(shaped(value) for k in ("code", "refresh_token") for value in form.get(k) or [])
        return False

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
