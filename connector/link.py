"""The connector's one way out: the gateway's connector listener, with the shared secret (DR-43).

Every request carries `Authorization: Bearer <secret>`, read from the file the gateway made in the
volume the two alone share, and the connector's public address (`X-Ark-Connector-Public`), which a
gateway serving the user's own store checks against the settings (DR-43). The connector forwards and
does not interpret: levels, placeholders, tickets, cards, the switch and the log are the gateway's.
"""

from __future__ import annotations

from pathlib import Path

import httpx

from pda import deadlines

STATE_TIMEOUT = 10.0


class LinkError(Exception):
    """The gateway did not answer, or refused (its short code)."""

    def __init__(self, why: str, status: int | None = None):
        super().__init__(why)
        self.why, self.status = why, status


DEV_HEADER = "X-Ark-Connector-Dev"   # gateway/connector_api.py: a dev override's connector says so
PUBLIC_HEADER = "X-Ark-Connector-Public"   # gateway/connector_api.py: the connector's public address


class GatewayLink:
    def __init__(self, base: str, secret_file: Path, *, transport=None, dev: bool = False, public: str | None = None):
        self.base, self.secret_file = base.rstrip("/"), Path(secret_file)
        self._client = httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False)
        self.dev = dev                    # the dev override's connector: the gateway refuses it unless demo
        self.public = public              # the connector's public address, sent on every request

    def _secret(self) -> str:
        try:
            return self.secret_file.read_text(encoding="ascii").strip()
        except OSError:
            raise LinkError("no-secret") from None

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._secret()}", **({DEV_HEADER: "1"} if self.dev else {}),
                **({PUBLIC_HEADER: self.public} if self.public else {})}

    async def health(self) -> dict:
        """The gateway's health: {"ok", "mode"} (own or demo)."""
        try:
            resp = await self._client.get(self.base + "/v1/health", timeout=STATE_TIMEOUT, headers=self._headers())
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise LinkError(type(exc).__name__) from None
        if resp.status_code != 200 or not isinstance(data, dict):
            raise LinkError("refused", resp.status_code)
        return data

    async def _post(self, path: str, body: dict, timeout: float = STATE_TIMEOUT) -> dict:
        try:
            resp = await self._client.post(self.base + path, json=body, timeout=timeout, headers=self._headers())
        except httpx.HTTPError as exc:
            raise LinkError(type(exc).__name__) from None
        try:
            data = resp.json()
        except ValueError:
            raise LinkError("not-json", resp.status_code) from None
        if resp.status_code != 200:
            raise LinkError(str(data.get("error", "refused"))[:40] if isinstance(data, dict) else "refused",
                            resp.status_code)
        if not isinstance(data, dict):
            raise LinkError("not-json", resp.status_code)
        return data

    async def state(self) -> dict:
        return await self._post("/v1/connector/state", {})

    async def consent(self, caller: str, client: str, redirect: str, code: str, pairing: str) -> str:
        found = await self._post("/v1/connector/consent", {"caller": caller, "client": client, "redirect": redirect,
                                                           "code": code, "pairing": pairing})
        if not isinstance(found.get("card"), str):
            raise LinkError("no-card")
        return found["card"]

    async def consent_state(self, card: str) -> str:
        return str((await self._post("/v1/connector/consent-state", {"card": card})).get("state"))

    async def sign_in(self, card: str, session: str, caller: str) -> None:
        """The sign-in an allowed consent card started, registered with the gateway before its code
        is issued (DR-43): the gateway serves a call only in a session it registered this way, after
        the user's last sign-out, once per card; refused `no-sign-in`."""
        await self._post("/v1/connector/sign-in", {"card": card, "session": session, "caller": caller})

    async def call(self, caller: str, session: str, tool: str, arguments: dict, started: float | None = None) -> str:
        """One tool call as `caller`, in the session of its sign-in (the gateway refuses a session it
        did not register, or registered before the user's sign-out: `signed-out`); `started` is
        sent for an older gateway's sake."""
        found = await self._post("/v1/connector/call", {"caller": caller, "session": session, "tool": tool,
                                                        "arguments": arguments, "started": started},
                                 timeout=deadlines.CONNECTOR_WAIT)
        if not isinstance(found.get("text"), str):
            raise LinkError("no-text")
        return found["text"]

    async def spike(self, refused: int) -> None:
        await self._post("/v1/connector/spike", {"refused": refused})

    async def refused(self, why: str, address: str | None) -> None:
        await self._post("/v1/connector/refused", {"why": why, "address": address})
