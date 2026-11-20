"""How the suite reaches a build: plain HTTP (the standard library's), OAuth 2.1 sign-in with PKCE,
MCP over streamable HTTP (the MCP SDK's client), and the build's conformance controls (a command).

Nothing of the reference implementation is imported here or anywhere in the suite: a build is
known only by its connector's address, the contract and the fixture.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import re
import secrets
import shlex
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass

import anyio
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

PER_MINUTE = 45            # the suite's own pace, below the contract's rate limits (the reference: 60)
WAIT_429 = 20              # seconds to wait after a 429 before trying again
CLIENT = "http://localhost/pda-conformance/client"      # + "/<caller id>": the conformance clients
CALLBACK = "http://127.0.0.1/pda-conformance/callback"  # where the code is sent (read from the redirect)
CODE = re.compile(r"\b[A-Z0-9]{4,12}\b")
FOOTER_LINE = "-- pda --"


class Trouble(Exception):
    """The build answered in a way the run cannot go on from (a sign-in that did not finish)."""


class Pace:
    """At most PER_MINUTE requests a rolling minute, for every request the suite makes."""

    def __init__(self, per_minute: int = PER_MINUTE):
        self.per_minute, self.sent, self.lock = per_minute, deque(), threading.Lock()

    def delay(self) -> float:
        """Seconds to wait before the next request; its place is taken now."""
        with self.lock:
            now = time.monotonic()
            while self.sent and now - self.sent[0] > 60:
                self.sent.popleft()
            wait = 0.0 if len(self.sent) < self.per_minute else 60.5 - (now - self.sent[0])
            self.sent.append(now + max(0.0, wait))
            return max(0.0, wait)


@dataclass
class Answer:
    status: int
    headers: dict
    body: bytes

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Raw:
    """One HTTP request at a time, never following a redirect, paced, waiting out a 429. A dropped connection is
    tried again, unless `retry_dropped` is false: a request that spends something (a code or a refresh token at
    /token) is never sent twice, since the first may have been taken before the connection dropped."""

    def __init__(self, pace: Pace):
        self.pace = pace
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def send(self, method: str, url: str, *, headers: dict | None = None, body: bytes | None = None,
             paced: bool = True, wait_429: bool = True, retry_dropped: bool = True) -> Answer:
        for _ in range(6):
            if paced:
                time.sleep(self.pace.delay())
            request = urllib.request.Request(url, data=body, method=method, headers=headers or {})
            try:
                with self.opener.open(request, timeout=60) as resp:
                    found = Answer(resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read())
            except urllib.error.HTTPError as exc:
                found = Answer(exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read())
            except OSError:            # a connection the build dropped (a burst): no answer, tried again
                found = Answer(0, {}, b"")
                if not wait_429 or not retry_dropped:
                    return found
                time.sleep(2)
                continue
            if found.status != 429 or not wait_429:
                return found
            time.sleep(WAIT_429)
        return found


class Controls:
    """The build's conformance controls: a command the suite runs with an action and its values, which
    prints one line of JSON and exits 0 when the control was done (conformance/README.md)."""

    def __init__(self, command: str):
        self.prefix = shlex.split(command)

    def __call__(self, action: str, *values: str) -> dict:
        done = subprocess.run([*self.prefix, action, *values], capture_output=True, text=True, timeout=120)
        lines = [x for x in done.stdout.splitlines() if x.strip()]
        try:
            found = json.loads(lines[-1]) if lines else {}
        except json.JSONDecodeError:
            found = {}
        if done.returncode != 0:
            raise Trouble(f"the control `{action}` was refused ({found.get('error') or done.returncode})")
        return found


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def authorize_query(base: str, caller: str, *, challenge: str | None, method: str | None = "S256",
                    callback: str = CALLBACK) -> dict:
    """The authorization request's own fields."""
    query = {"response_type": "code", "client_id": f"{CLIENT}/{caller}", "redirect_uri": callback,
             "state": secrets.token_urlsafe(8), "resource": base + "/mcp", "scope": "pda offline_access"}
    if challenge is not None:
        query["code_challenge"] = challenge
    if method is not None:
        query["code_challenge_method"] = method
    return query


def authorize_url(base: str, caller: str, *, challenge: str | None, method: str | None = "S256",
                  callback: str = CALLBACK) -> str:
    return base + "/authorize?" + urllib.parse.urlencode(
        authorize_query(base, caller, challenge=challenge, method=method, callback=callback))


def sign_in(base: str, raw: Raw, controls: Controls, caller: str) -> str:
    """The OAuth sign-in of one conformance caller, the user's side by the controls: the window opened
    (with the pairing code it prints, if the build binds its window to one: then the request's fields
    and `pairing` are posted to /authorize as its pairing form does, never put in a query; else
    /authorize by GET), the code the waiting page shows, the consent card allowed, the code from the
    redirect, the token. Returns the access token."""
    opened = controls("window-open")
    pairing = opened.get("pairing") if isinstance(opened.get("pairing"), str) else None
    verifier, challenge = pkce()
    if pairing is None:
        first = raw.send("GET", authorize_url(base, caller, challenge=challenge))
    else:
        form = urllib.parse.urlencode({**authorize_query(base, caller, challenge=challenge), "pairing": pairing})
        first = raw.send("POST", base + "/authorize", body=form.encode(),
                         headers={"Content-Type": "application/x-www-form-urlencoded"})
    wait = first.headers.get("location", "")
    if first.status not in (302, 303) or not wait or wait.startswith(CALLBACK):
        raise Trouble(f"the sign-in of {caller} did not reach its consent step (HTTP {first.status})")
    wait = urllib.parse.urljoin(base + "/", wait)
    page = re.sub(r"<[^>]+>", " ", raw.send("GET", wait).text())
    shown = CODE.findall(page)
    if not shown:
        raise Trouble(f"the sign-in page of {caller} shows no code to compare")
    controls("consent", shown[0], "allow")
    done = raw.send("GET", wait)
    back = urllib.parse.urlparse(done.headers.get("location", ""))
    code = urllib.parse.parse_qs(back.query).get("code", [None])[0]
    if done.status not in (302, 303) or not code:
        raise Trouble(f"the sign-in of {caller} gave no code after its consent (HTTP {done.status})")
    form = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "redirect_uri": CALLBACK,
                                   "client_id": f"{CLIENT}/{caller}", "code_verifier": verifier,
                                   "resource": base + "/mcp"}).encode()
    token = raw.send("POST", base + "/token", body=form,
                     headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        return json.loads(token.body)["access_token"]
    except (ValueError, KeyError, TypeError):
        raise Trouble(f"the token request of {caller} was refused (HTTP {token.status})") from None


class _Paced(httpx.AsyncBaseTransport):
    """The MCP client's transport, paced like every other request and waiting out a 429."""

    def __init__(self, pace: Pace):
        self.pace, self.inner = pace, httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request):
        for _ in range(5):
            await anyio.sleep(self.pace.delay())
            response = await self.inner.handle_async_request(request)
            if response.status_code != 429:
                return response
            await response.aclose()
            await anyio.sleep(WAIT_429)
        return response

    async def aclose(self):
        await self.inner.aclose()


@dataclass
class Result:
    """One tool result as the suite keeps it."""
    caller: str
    session: str
    tool: str
    arguments: dict
    text: str
    seconds: float

    @property
    def body(self) -> str:
        head, sep, _ = self.text.rpartition("\n" + FOOTER_LINE + "\n")
        return head if sep else ""

    @property
    def footer(self) -> dict | None:
        head, sep, tail = self.text.rpartition("\n" + FOOTER_LINE + "\n")
        if not sep:
            return None
        fields = {}
        for line in tail.splitlines():
            key, colon, value = line.partition(": ")
            if not colon or key in fields:
                return None
            fields[key] = value
        return fields

    def field(self, key: str) -> str | None:
        return (self.footer or {}).get(key)


class Session:
    """One MCP session of one signed-in caller (a sign-in is a session where the transport keeps none)."""

    def __init__(self, base: str, token: str, caller: str, name: str, pace: Pace, kept: list):
        self.base, self.token, self.caller, self.name, self.pace, self.kept = base, token, caller, name, pace, kept

    @contextlib.asynccontextmanager
    async def open(self):
        client = httpx.AsyncClient(headers={"Authorization": f"Bearer {self.token}"}, follow_redirects=False,
                                   timeout=httpx.Timeout(30, read=420), transport=_Paced(self.pace), trust_env=False)
        async with client, streamable_http_client(self.base + "/mcp", http_client=client) as (read, write, _), \
                ClientSession(read, write) as session:
            await session.initialize()
            self.mcp = session
            yield self

    async def tools(self) -> list[str]:
        return sorted(t.name for t in (await self.mcp.list_tools()).tools)

    async def call(self, tool: str, **arguments) -> Result:
        started = time.monotonic()
        found = await self.mcp.call_tool(tool, arguments)
        text = "\n".join(getattr(c, "text", "") for c in found.content)
        result = Result(self.caller, self.name, tool, arguments, text, time.monotonic() - started)
        self.kept.append(result)
        return result
