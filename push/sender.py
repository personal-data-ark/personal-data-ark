"""The push sender's one job: a card's id in, a notification of fixed words and that id out, to each
subscribed device's push service (DR-30, PDA-39).

The notification holds the app's title and the names file's fixed notification words, the card's
id and the page's address of the card (`/#/approvals/<card>`): never the request's text, the
caller, the purpose or the value. It is encrypted for each device (aes128gcm, RFC 8291) and
signed with this machine's VAPID key (RFC 8292), whose contact is the user's own (`push.contact`).
Endpoints are checked against the push services' list again before each send; redirects are not
followed; no proxy from the environment is used. Each connection is made to an address vetted at
that moment (`pda.addresses.public_address`, as the calendar fetcher does): a push service's name
that resolves to this machine, the host's gateway, the store or any other private, local or shared
address is refused before a byte is sent, whatever network the container is on. Only the tests'
fake service (`test_service`, plain http on their internal network) is reached unvetted.
"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.exceptions import NewConnectionError
from urllib3.util.connection import create_connection
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid02
from pywebpush import WebPushException, webpush

from pda import addresses
from pda.push_services import contact_problem, endpoint_allowed

CARD = re.compile(r"^c-[A-Za-z0-9_-]{16,40}$")
TTL = 3600            # a notice older than a card's hour is no use
TIMEOUT = 10


def notification(card: str, names) -> dict:
    """The payload: fixed words from the names file, the card's id, the page's address of it."""
    if not CARD.match(card):
        raise ValueError("push: not a card's id")
    return {"title": names["app.title"], "body": names.notification(), "card": card, "url": f"/#/approvals/{card}"}


def make_keys(folder: Path, force: bool = False) -> tuple[Path, Path]:
    """A new VAPID key pair: the private key (PEM) for the push sender, the public key (the browser's
    applicationServerKey, base64url) for the page. The private key is written locked, in a locked
    folder (pda/secret_files.py: on Windows an access list of this machine's user, SYSTEM and the
    Administrators alone, made so from the start; POSIX 0600 in 0700): a chmod alone does nothing on
    Windows, where a checkout at a drive's root hands every signed-in account the files made in it
    (round 1 review, crypto-auth M1). A folder there already and not locked is refused (Unsafe), naming
    `python -m action_agent secure-secrets`, which locks it."""
    from pda import secret_files

    folder = Path(folder)
    private, public = folder / "vapid_private.pem", folder / "vapid_public.txt"
    if not force and (private.exists() or public.exists()):
        raise FileExistsError("push: the VAPID keys exist already (--force makes new ones; every device then "
                              "subscribes again)")
    secret_files.locked_folder(folder)
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    secret_files.write(private, pem.decode("ascii"))
    public.write_text(public_key(key) + "\n", encoding="ascii")
    return private, public


def public_key(key) -> str:
    raw = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def vetted_adapter(test_service: str | None = None, resolver=addresses.resolve) -> HTTPAdapter:
    """A requests adapter whose every connection goes to a public address vetted at connect time
    (https), or to the tests' fake service by its exact host and port (http); anything else is
    refused as a failed connection, before a byte is sent."""
    allowed = (test_service or "").lower()

    def vetted(self) -> object:
        try:
            address = addresses.public_address(self._dns_host, self.port, resolver)
        except addresses.NotPublic as exc:
            raise NewConnectionError(self, f"push: refused: {exc}") from None
        return create_connection((address, self.port), self.timeout, source_address=self.source_address,
                                 socket_options=self.socket_options)

    def test_only(self) -> object:
        if not allowed or f"{self.host}:{self.port}".lower() != allowed:
            raise NewConnectionError(self, "push: refused: plain http reaches the tests' fake service alone")
        return HTTPConnection._new_conn(self)

    class _HTTPS(HTTPSConnection):
        _new_conn = vetted

    class _HTTP(HTTPConnection):
        _new_conn = test_only

    class _HTTPSPool(HTTPSConnectionPool):
        ConnectionCls = _HTTPS

    class _HTTPPool(HTTPConnectionPool):
        ConnectionCls = _HTTP

    class _Adapter(HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            super().init_poolmanager(*args, **kwargs)
            self.poolmanager.pool_classes_by_scheme = {"http": _HTTPPool, "https": _HTTPSPool}

    return _Adapter()


class Sender:
    def __init__(self, key_file: Path, contact: str, subscriptions: Path, names, test_service: str | None = None,
                 resolver=addresses.resolve, allow_reserved_for_tests: bool = False):
        problem = contact_problem(contact, allow_reserved_for_tests=allow_reserved_for_tests)
        if problem:
            raise ValueError(f"push: push.contact {problem}")
        self.vapid = Vapid02.from_file(str(key_file))
        self.contact, self.subscriptions, self.names, self.test_service = contact.strip(), subscriptions, names, test_service
        self.session = requests.Session()
        self.session.trust_env = False   # no proxy, no .netrc from the environment
        self.session.max_redirects = 0
        adapter = vetted_adapter(test_service, resolver)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def _subscriptions(self) -> list[dict]:
        try:
            found = json.loads(self.subscriptions.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [s for s in found if isinstance(s, dict)] if isinstance(found, list) else []

    def send(self, card: str) -> dict:
        """Send the card's notice to every subscription; which were sent, which are gone."""
        data = json.dumps(notification(card, self.names))
        sent, gone, failed = 0, [], 0
        for sub in self._subscriptions():
            endpoint = sub.get("endpoint")
            if not endpoint_allowed(endpoint, self.test_service):
                failed += 1
                continue
            try:
                webpush(sub, data=data, vapid_private_key=self.vapid, vapid_claims={"sub": self.contact}, ttl=TTL,
                        timeout=TIMEOUT, headers={"Urgency": "high"}, requests_session=self.session)
                sent += 1
            except WebPushException as exc:
                status = getattr(exc.response, "status_code", None)
                if status in (404, 410):
                    gone.append(endpoint)
                else:
                    failed += 1
            except (requests.RequestException, ValueError, KeyError):
                failed += 1
        return {"sent": sent, "gone": gone, "failed": failed}
