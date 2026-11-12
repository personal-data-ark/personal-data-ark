"""Web push on the page's side (DR-30): the browsers' subscriptions, which the page's server alone
writes, and the notifier, which hands the push sender a card's id and nothing else.

Subscriptions are kept in one JSON file on a volume the page's server writes and the push sender
reads (`push-subscriptions`): each is an endpoint on a push service (pda/push_services.py) and the
browser's two public values (`p256dh`, `auth`), nothing of the user. At most MOST are kept, the
newest; one endpoint is kept once.

The notifier asks the gateway every few seconds for waiting cards no notice was sent for (each is
taken once, gateway.cards.notified_at) and posts each card's id to the push sender; endpoints the
push service says are gone are dropped.
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit

from pda.push_services import TEST_SERVICE_VARIABLE, endpoint_allowed

MOST = 10
FILE = "subscriptions.json"
EVERY = 3  # seconds between the notifier's looks


class Invalid(ValueError):
    pass


def _key(value, size: int) -> bool:
    if not isinstance(value, str) or len(value) > 200:
        return False
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except ValueError:
        return False
    return len(raw) == size


class Subscriptions:
    def __init__(self, directory: Path, test_service: str | None = None):
        self.path = Path(directory) / FILE
        self.test_service = test_service if test_service is not None else os.environ.get(TEST_SERVICE_VARIABLE)
        self._lock = threading.Lock()

    def all(self) -> list[dict]:
        try:
            found = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [s for s in found if isinstance(s, dict)] if isinstance(found, list) else []

    def _write(self, subs: list[dict]) -> None:
        tmp = self.path.with_name(FILE + ".new")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(subs, f)
        os.replace(tmp, self.path)

    def add(self, body: dict) -> dict:
        """Keep a browser's subscription: {endpoint, keys: {p256dh, auth}} (anything else is dropped)."""
        keys = body.get("keys") if isinstance(body, dict) else None
        endpoint = body.get("endpoint") if isinstance(body, dict) else None
        if not endpoint_allowed(endpoint, self.test_service):
            raise Invalid("not a push service's address")
        if not isinstance(keys, dict) or not _key(keys.get("p256dh"), 65) or not _key(keys.get("auth"), 16):
            raise Invalid("not a subscription's keys")
        sub = {"endpoint": endpoint, "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]}}
        with self._lock:
            subs = [s for s in self.all() if s.get("endpoint") != endpoint] + [sub]
            self._write(subs[-MOST:])
        return sub

    def remove(self, endpoint) -> bool:
        with self._lock:
            subs = self.all()
            kept = [s for s in subs if s.get("endpoint") != endpoint]
            if len(kept) != len(subs):
                self._write(kept)
                return True
            return False


class Notifier:
    """Every EVERY seconds: take the cards waiting for a notice from the gateway, hand each id to
    the push sender, drop the endpoints it reports gone."""

    def __init__(self, gateway, push_url: str, subscriptions: Subscriptions, every: float = EVERY):
        url = urlsplit(push_url)
        self.host, self.port = url.hostname, url.port or 80
        self.gateway, self.subscriptions, self.every = gateway, subscriptions, every
        self.stop = threading.Event()

    def once(self) -> int:
        """One look; the number of cards handed on."""
        ids = self.gateway.request("POST", "/v1/page/cards/claim", {}).get("cards", [])
        for card in ids:
            answer = self._post({"card": card})
            for endpoint in answer.get("gone", []) if isinstance(answer, dict) else []:
                self.subscriptions.remove(endpoint)
        return len(ids)

    def _post(self, body: dict):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=30)
        try:
            conn.request("POST", "/notify", body=json.dumps(body), headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            data = resp.read(65_536)
            return json.loads(data) if resp.status == 200 else None
        finally:
            conn.close()

    def run(self) -> None:
        while not self.stop.wait(self.every):
            try:
                self.once()
            except Exception as exc:  # noqa: BLE001 - the kind alone; the next look tries again
                sys.stderr.write(f"page: the notifier could not hand a card on ({type(exc).__name__})\n")
