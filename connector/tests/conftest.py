"""The connector in this process, served by uvicorn on the loopback, before a fake gateway link
that records what reaches the gateway; a helper signs a client in the way claude.ai does
(authorize, the consent card, the code, the token). Made-up values only."""

from __future__ import annotations

import base64
import hashlib
import secrets
import socket
import threading
import time
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import pytest
import uvicorn

from connector.app import build_app
from connector.link import LinkError
from connector.oauth import CLAUDE_AI, DEFAULT_CLIENTS, PROVIDERS
from connector.store import Store

CLIENT = CLAUDE_AI.client_ids[0]
CALLBACK = CLAUDE_AI.callbacks[0]


class FakeLink:
    """The gateway's connector listener as the connector sees it: one consent card per window (the
    card closes it), raised only for the window's pairing code, and a call of a sign-in begun
    before the sign-out refused `signed-out`."""

    def __init__(self):
        self.on, self.closed, self.window, self.signed_out_at = True, False, 300, None
        self.pairing = "24681357"
        self.wrong = 0
        self.cards: dict[str, str] = {}
        self.consents: list[dict] = []
        self.calls: list[tuple] = []
        self.refusals: list[tuple] = []
        self.spikes: list[int] = []
        self.sign_ins: dict[str, float] = {}      # session -> when the gateway registered it
        self.registered: set[str] = set()         # cards whose sign-in was registered (once each)
        self.states = 0
        self.down = False

    def _up(self):
        if self.down:
            raise LinkError("ConnectError")

    async def state(self):
        self._up()
        self.states += 1
        return {"on": self.on, "closed": self.closed, "window": self.window, "signed_out_at": self.signed_out_at}

    async def consent(self, caller, client, redirect, code, pairing):
        self._up()
        if self.window <= 0:
            raise LinkError("window-shut", 409)
        if "".join(str(pairing).split()) != self.pairing:
            self.wrong += 1
            if self.wrong >= 5:                   # the gateway's PAIRING_WRONG_MAX: the window closes
                self.window = 0
            raise LinkError("wrong-pairing", 403)      # nothing raised; the window stays open till then
        card = f"c-{secrets.token_urlsafe(16)}"
        self.window = 0                       # the window's one card: closed to any other sign-in
        self.cards[card] = "waiting"
        self.consents.append({"caller": caller, "client": client, "redirect": redirect, "code": code, "card": card,
                              "pairing": pairing})
        return card

    async def consent_state(self, card):
        self._up()
        return self.cards.get(card, "lapsed")

    async def sign_in(self, card, session, caller):
        self._up()
        if self.cards.get(card) != "approved" or card in self.registered or session in self.sign_ins:
            raise LinkError("no-sign-in", 403)
        self.registered.add(card)
        self.sign_ins[session] = time.time()

    async def call(self, caller, session, tool, arguments, started=None):
        self._up()
        at = self.sign_ins.get(session)
        if at is None or (self.signed_out_at is not None and at <= self.signed_out_at):
            raise LinkError("signed-out", 403)
        self.calls.append((caller, session, tool, arguments))
        if not self.on:
            return "This request was refused: outside access is switched off.\n-- pda --\nstatus: refused\n" \
                   "reason: connector-off\ngiven_at: 2026-10-05T10:00:00Z"
        return f"answered {tool} for {caller}\n-- pda --\nstatus: ok\ngiven_at: 2026-10-05T10:00:00Z"

    async def spike(self, refused):
        self._up()
        self.spikes.append(refused)
        self.closed = True

    async def refused(self, why, address):
        self.refusals.append((why, address))


def until(check, seconds: float = 5.0) -> bool:
    """Waits for `check()`: the guard reports a refusal after the response has gone."""
    deadline = time.monotonic() + seconds
    while not check():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Running:
    def __init__(self, tmp_path, link=None, clock=time.monotonic, wall=time.time, caller="claude", trusted=(),
                 providers=PROVIDERS, clients=DEFAULT_CLIENTS):
        self.port = free_port()
        self.public = f"http://127.0.0.1:{self.port}"
        self.link = link or FakeLink()
        self.store = Store(tmp_path / "connector.sqlite", clock=wall)
        self.built = build_app(self.public, caller, self.link, self.store, clock=clock, wall=wall,
                               trusted_proxies=trusted, providers=providers, clients=clients)
        self.server = uvicorn.Server(uvicorn.Config(self.built.app, host="127.0.0.1", port=self.port,
                                                    log_level="warning", lifespan="on", server_header=False,
                                                    date_header=False, proxy_headers=False))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self):
        self.thread.start()
        deadline = time.monotonic() + 10
        while not self.server.started:
            assert time.monotonic() < deadline, "the connector did not start"
            time.sleep(0.02)
        self.http = httpx.Client(base_url=self.public, follow_redirects=False, timeout=30, trust_env=False)
        return self

    def __exit__(self, *exc):
        self.http.close()
        self.server.should_exit = True
        self.thread.join(5)


@pytest.fixture
def running(tmp_path):
    with Running(tmp_path) as r:
        yield r


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


MINE = object()


def authorize(r: Running, *, client=CLIENT, callback=CALLBACK, challenge=None, method="S256", pairing=MINE, **extra):
    """/authorize as a browser: with a pairing code (the window's by default), the pairing form's post
    of the request and the code the user typed; `pairing=None` a GET with none, as claude.ai's first
    request is."""
    params = {"response_type": "code", "client_id": client, "redirect_uri": callback, "state": "st-1",
              "resource": r.public + "/mcp", **extra}
    if pairing is MINE:
        pairing = getattr(r.link, "pairing", None)
    if challenge is not None:
        params["code_challenge"] = challenge
    if method is not None:
        params["code_challenge_method"] = method
    if pairing is not None:
        return r.http.post("/authorize", data={**params, "pairing": pairing})
    return r.http.get("/authorize?" + urlencode(params))


def sign_in(r: Running, approve: bool = True) -> dict:
    """claude.ai's sign-in: the user opens the window, authorize, the card answered on the page, the
    code, the token."""
    if hasattr(r.link, "window"):
        r.link.window = 300
    verifier, challenge = pkce()
    first = authorize(r, challenge=challenge)
    assert first.status_code == 302 and "/authorize/wait?" in first.headers["location"], first.text
    wait = urlparse(first.headers["location"])
    waiting = r.http.get(wait.path + "?" + wait.query)
    assert waiting.status_code == 200 and r.link.consents[-1]["code"] in waiting.text
    r.link.cards[r.link.consents[-1]["card"]] = "approved" if approve else "declined"
    done = r.http.get(wait.path + "?" + wait.query)
    assert done.status_code == 302
    back = urlparse(done.headers["location"])
    query = parse_qs(back.query)
    assert f"{back.scheme}://{back.netloc}{back.path}" == CALLBACK and query["state"] == ["st-1"]
    if not approve:
        return query
    token = r.http.post("/token", data={"grant_type": "authorization_code", "code": query["code"][0],
                                        "redirect_uri": CALLBACK, "client_id": CLIENT, "code_verifier": verifier,
                                        "resource": r.public + "/mcp"})
    assert token.status_code == 200, token.text
    return token.json()
