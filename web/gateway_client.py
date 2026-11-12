"""The page's server's way to the gateway: its page listener (gateway/page_api.py), JSON over HTTP on
the internal network the two share alone, with the token the gateway made at its start (read from
the volume they alone mount, again at each request, so a restarted gateway's new token is used).

A page's server in development mode (dev=True) says so on every request (`X-Ark-Page-Dev: 1`), and a
gateway serving the user's own store refuses it (DR-33); `mode()` asks the gateway which store it
serves, so the page's server can refuse to start beside one serving the user's own.
"""

from __future__ import annotations

import http.client
import json
from pathlib import Path
from urllib.parse import urlsplit

TIMEOUT = 10


class GatewayError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


class GatewayClient:
    def __init__(self, base_url: str, token_file: Path, timeout: float = TIMEOUT, *, dev: bool = False):
        url = urlsplit(base_url)
        if url.scheme != "http" or not url.hostname:
            raise ValueError("page: the gateway's address must be http://name:port on the internal network")
        self.host, self.port, self.token_file, self.timeout = url.hostname, url.port or 80, Path(token_file), timeout
        self.dev = dev

    def mode(self) -> str | None:
        """The store the gateway serves ("own" or "demo"), or None when it cannot be told."""
        try:
            found = self.request("GET", "/v1/health")
        except GatewayError:
            return None
        mode = found.get("mode") if isinstance(found, dict) else None
        return mode if mode in ("own", "demo") else None

    def request(self, method: str, path: str, body: dict | None = None, *, timeout: float | None = None):
        """The gateway's JSON answer; GatewayError with its status and code otherwise (503
        `no-gateway` when it cannot be reached or its token cannot be read)."""
        try:
            token = self.token_file.read_text(encoding="ascii").strip()
        except OSError:
            raise GatewayError(503, "no-gateway") from None
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        if self.dev:
            headers["X-Ark-Page-Dev"] = "1"
        if data is not None:
            headers["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection(self.host, self.port, timeout=timeout or self.timeout)
        try:
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
            raw = resp.read(4_000_000)
            status = resp.status
        except OSError:
            raise GatewayError(503, "no-gateway") from None
        finally:
            conn.close()
        try:
            found = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise GatewayError(502, "bad-gateway") from None
        if status != 200:
            code = found.get("error") if isinstance(found, dict) and isinstance(found.get("error"), str) else "failed"
            raise GatewayError(status, code)
        return found
