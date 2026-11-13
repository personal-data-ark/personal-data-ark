"""The connector's one way out: the gateway's connector listener, with the shared secret (DR-43).

Every request carries `Authorization: Bearer <secret>`, read from the file the gateway made in the
volume the two alone share. The connector forwards and does not interpret: levels, placeholders,
tickets, cards, the switch and the log are the gateway's.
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


class GatewayLink:
    def __init__(self, base: str, secret_file: Path, *, transport=None):
        self.base, self.secret_file = base.rstrip("/"), Path(secret_file)
        self._client = httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False)

    def _secret(self) -> str:
        try:
            return self.secret_file.read_text(encoding="ascii").strip()
        except OSError:
            raise LinkError("no-secret") from None

    async def _post(self, path: str, body: dict, timeout: float = STATE_TIMEOUT) -> dict:
        try:
            resp = await self._client.post(self.base + path, json=body, timeout=timeout,
                                           headers={"Authorization": f"Bearer {self._secret()}"})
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

    async def call(self, caller: str, session: str, tool: str, arguments: dict, started: float | None = None) -> str:
        """One tool call as `caller`, in the session of its sign-in, which started at `started` (the
        gateway refuses a sign-in begun before the user's sign-out: `signed-out`)."""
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
