"""Web push: which push services a notification may go to, and the VAPID contact (DR-30).

A browser's push subscription names an endpoint at its vendor's push service. The page's server
keeps a subscription only when its endpoint is on one of these services, over HTTPS; the push
sender sends only to them. That is its one way out (threat model, exception 3).

The VAPID `sub` claim names who runs the sender, so a push service can reach them. Apple's
service refuses a token whose contact is not a real-looking address, so there is no default: the
user puts their own `mailto:` address, or `https://` and a domain of theirs, in the settings
(`push.contact`).

Tests alone name a fake push service (`PDA_PUSH_TEST_SERVICE`, host:port) on their internal
network, reached over plain HTTP; nothing else sets it.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

SERVICES = (
    "fcm.googleapis.com",                   # Chrome and other Chromium browsers, Android
    "updates.push.services.mozilla.com",    # Firefox
    "web.push.apple.com",                   # Safari, and pages installed to an iPhone's home screen
    "*.push.apple.com",
    "*.notify.windows.com",                 # Edge on Windows
)
TEST_SERVICE_VARIABLE = "PDA_PUSH_TEST_SERVICE"
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_HOST = re.compile(rf"^(?:{_LABEL}\.)+[a-z]{{2,63}}$")
_LOCAL = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}$")
NOT_REAL = ("example.com", "example.org", "example.net", "localhost", "invalid", "test", "local", "example",
            "localdomain", "internal", "home.arpa")


def _on_list(host: str) -> bool:
    for entry in SERVICES:
        if entry.startswith("*."):
            if host.endswith(entry[1:]) and re.match(rf"^{_LABEL}$", host[: -len(entry) + 1]):
                return True
        elif host == entry:
            return True
    return False


def endpoint_allowed(endpoint, test_service: str | None = None) -> bool:
    """Whether a subscription's endpoint is a push service's, over HTTPS (or the tests' fake one)."""
    if not isinstance(endpoint, str) or len(endpoint) > 1024 or any(c.isspace() or ord(c) < 32 for c in endpoint):
        return False
    try:
        url = urlsplit(endpoint)
        port = url.port
    except ValueError:
        return False
    if url.username or url.password or url.fragment:
        return False
    host = (url.hostname or "").lower()
    if test_service and url.scheme == "http" and f"{host}:{port}" == test_service.lower():
        return True
    return url.scheme == "https" and port in (None, 443) and _on_list(host)


RESERVED_FOR_TESTS = ("example.org", "example.com", "example.net")   # RFC 2606: no one's


def contact_problem(value, *, allow_reserved_for_tests: bool = False) -> str | None:
    """Why a VAPID contact would be refused, or None: `mailto:` a real-looking address, or
    `https://` and a real-looking host alone. `allow_reserved_for_tests` (the tests alone: the
    push sender passes it only beside the tests' fake push service, never from the settings) also
    takes an address at the reserved example domains, so no test names a domain someone may own."""
    if not isinstance(value, str) or not value.strip():
        return "is required: your own mailto: address (or https:// and a domain of yours) for the push services"
    value = value.strip()
    if value.startswith("mailto:"):
        local, at, host = value[len("mailto:"):].rpartition("@")
        if not at or not _LOCAL.match(local):
            return "must be mailto:name@your-domain"
    elif value.startswith("https://"):
        try:
            url = urlsplit(value)
            port = url.port
        except ValueError:
            return "must be an https: address"
        if port is not None or url.path or url.query or url.fragment or url.username:
            return "must be https://your-domain alone (no port, path or query: the VAPID libraries refuse them)"
        host = url.hostname or ""
    else:
        return "must start with mailto: or https://"
    host = host.lower()
    if allow_reserved_for_tests and any(host == r or host.endswith("." + r) for r in RESERVED_FOR_TESTS):
        return None
    if not _HOST.match(host) or any(host == bad or host.endswith("." + bad) for bad in NOT_REAL):
        return "must name a real domain (the push services refuse localhost, example.com and the like)"
    return None
