"""The gateway's connector listener (stage H, DR-43): the one internal port the connector reaches.

Only the connector may use it, and two things say so, both required on every request:

1. **Where it listens and who may connect.** In compose the listener binds the gateway's address on
   the `connector` network (internal: no route out), which the gateway shares with the connector
   alone, under the alias `gateway-for-connector`, port 7414; it answers a peer only if that
   address is the connector's (`connector-for-gateway`, resolved again every 30 seconds).
2. **The shared secret** (`Authorization: Bearer`), made by the gateway once and kept in a volume
   the two alone mount (`connector-secret`: the gateway writes it, the connector reads it). A
   request without it is refused 401 `no-secret` and reaches nothing.

    GET   /v1/health                       {"ok": true}
    POST  /v1/connector/state              {"on", "closed", "window", "signed_out_at", "conformance"}:
                                           the switch, a spike close, the enrolment window's seconds
                                           left, whether the conformance mode is on (stage H2)
    POST  /v1/connector/consent            {"caller", "client", "redirect", "code", "pairing"} ->
                                           {"card"} inside the window, for the connector's caller,
                                           with the window's pairing code (the user's page shows it);
                                           the window's one card: raising it closes the window to any
                                           other sign-in; a missing or wrong pairing code raises
                                           nothing and leaves the window open: 403 `wrong-pairing`
                                           (the window's PAIRING_WRONG_MAXth wrong code, from anyone,
                                           closes it, logged, and the page says why); else 409
                                           `window-shut` or `closed`, 403 `not-outside` or
                                           `not-the-connectors-caller`
    POST  /v1/connector/consent-state      {"card"} -> {"state": waiting | approved | declined | lapsed}
    POST  /v1/connector/call               {"caller", "session", "tool", "arguments", "started"} ->
                                           {"text", "fields"}: core.call with door="connector", as
                                           that caller, under its contract, levels and budget; 403
                                           `not-the-connectors-caller` for any other caller, 403
                                           `signed-out` for a sign-in started before the user's
                                           "sign every outside client out" (logged)
    POST  /v1/connector/spike              {"refused"} -> {"card" | null}: closed until the user reopens
    POST  /v1/connector/refused            {"why", "address"} -> {}: a refused sign-in or token, logged:
                                           REFUSED_PER_MINUTE entries a minute at most, the rest
                                           counted into one entry for that minute (written once the
                                           minute is over: by the next report, the next state poll or
                                           a timer every FLUSH_S seconds); the address kept only when
                                           it is an IP address ("?" otherwise)

The connector names the caller a call is for, and the gateway serves only the caller(s) the
settings enrol for the connector (`connector.caller`): a connector taken over can act as that one
caller, within its contract, levels and budget, and as no other (docs/threat-model.md, T4). It
cannot raise a level, answer a card, open the window or turn the switch on: those are the page
listener's alone.
"""

from __future__ import annotations

import hmac
import ipaddress
import re
import sys
import threading
from urllib.parse import urlsplit

from gateway import api, outside, page_api
from gateway.core import Gateway

PORT = 7414
PEER = "connector-for-gateway"
SECRET_FILE = "/run/pda-connector/secret"
MAX_BODY = 65_536
_CARD = re.compile(r"^c-[A-Za-z0-9_-]{16,40}$")
_CODE = re.compile(r"^[A-Z0-9]{4,12}$")
_WHY = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
REFUSED_PER_MINUTE = 20     # refusal entries the log takes a minute; the rest are counted into one
FLUSH_S = 20                # a finished minute's count is written at the latest this long after it


def address_shown(address) -> str:
    """A reported address as the log keeps it: an IP address alone, else "?"."""
    if not isinstance(address, str) or len(address) > 64:
        return "?"
    try:
        return str(ipaddress.ip_address(address.strip()))
    except ValueError:
        return "?"


class ConnectorListener(page_api.PageListener):
    """The page listener's shape (a trusted peer and a token on every request), with its own routes.
    `callers`: the caller(s) the settings enrol for the connector (`connector.caller`); none, and
    every call and consent is refused."""

    def __init__(self, address, gateway: Gateway, secret: str, *, trusted_peers=(PEER,), callers=(), **kwargs):
        self.callers = set(callers)
        self._refused_lock = threading.Lock()
        self._refused_minute: tuple = (None, 0, 0)    # (the minute, entries written, more counted)
        super().__init__(address, gateway, secret, trusted_peers=trusted_peers, **kwargs)
        self._stop = threading.Event()
        threading.Thread(target=self._flusher, name="refused-flush", daemon=True).start()

    def _flusher(self) -> None:
        while not self._stop.wait(FLUSH_S):
            try:
                self.flush_refused(self.gateway.config.clock())
            except Exception as exc:  # noqa: BLE001 - the kind alone; tried again at the next tick
                sys.stderr.write(f"gateway: connector refusal count not written ({type(exc).__name__})\n")

    def server_close(self) -> None:
        self._stop.set()
        super().server_close()

    def finished_minute(self, now) -> tuple | None:
        """A finished minute's count of refusals that got no entry of their own (its minute and how
        many), taken (so it is written once), or None."""
        minute = now.replace(second=0, microsecond=0)
        with self._refused_lock:
            at, written, more = self._refused_minute
            if at is None or at == minute or not more:
                return None
            self._refused_minute = (at, written, 0)
            return at, more

    def flush_refused(self, now) -> None:
        """Writes a finished minute's count, if any: from the state poll and the timer, so it does not
        wait for the next refusal report."""
        done = self.finished_minute(now)
        if done:
            with self.gateway.config.connect() as conn:
                outside.refused_more(conn, minute=done[0], count=done[1], now=now, log=self.gateway.config.log)
                conn.commit()

    def refused_slot(self, now) -> tuple[bool, tuple | None]:
        """Whether this refusal gets its own entry, and a finished minute's count of the ones that
        did not (its minute and how many), to be written as one entry."""
        minute = now.replace(second=0, microsecond=0)
        with self._refused_lock:
            at, written, more = self._refused_minute
            done = (at, more) if at is not None and at != minute and more else None
            if at != minute:
                written, more = 0, 0
            if written < REFUSED_PER_MINUTE:
                self._refused_minute = (minute, written + 1, more)
                return True, done
            self._refused_minute = (minute, written, more + 1)
            return False, done


class _Handler(page_api._Handler):
    server: ConnectorListener

    def log_message(self, fmt, *args):  # the method and path alone
        sys.stderr.write(f"gateway: connector {self.command} {urlsplit(self.path).path[:40]} "
                         f"{args[1] if len(args) > 1 else ''}\n")

    def _handle(self, method: str) -> None:
        try:
            if not self.server.trusted(self.client_address[0]):
                raise page_api._Refused(403, "not-the-connector")
            given = self.headers.get("Authorization") or ""
            if not (given.startswith("Bearer ") and
                    hmac.compare_digest(given[7:].encode(), self.server.token.encode())):
                raise page_api._Refused(401, "no-secret")
            self._route(method, urlsplit(self.path))
        except page_api._Refused as exc:
            self._reply(exc.status, {"error": exc.code})
        except Exception as exc:  # noqa: BLE001 - the kind alone
            sys.stderr.write(f"gateway: connector request failed ({type(exc).__name__})\n")
            self._reply(503, {"error": "unavailable"})

    def _route(self, method: str, url) -> None:
        gateway = self.server.gateway
        path = url.path
        now = gateway.config.clock()
        log = gateway.config.log
        if path == "/v1/health" and method == "GET":
            return self._reply(200, {"ok": True})
        if method != "POST":
            raise page_api._Refused(404, "not-found")
        body = self._body(MAX_BODY)
        if path == "/v1/connector/state":
            self.server.flush_refused(now)
            with gateway.config.connect() as conn:
                found = outside.state(conn)
            return self._reply(200, {"on": found["on"], "closed": found["closed"], "window": gateway.window.left(),
                                     "signed_out_at": found["signed_out_at"],
                                     "conformance": bool(getattr(gateway, "conformance", False))})
        if path == "/v1/connector/call":
            started = body.get("started")
            if (not isinstance(body.get("caller"), str) or not api.CALLER.match(body["caller"])
                    or not isinstance(body.get("session"), str) or not api.SESSION.match(body["session"])
                    or not isinstance(body.get("tool"), str) or not isinstance(body.get("arguments", {}), dict)
                    or (started is not None and (isinstance(started, bool) or not isinstance(started, (int, float))))):
                raise page_api._Refused(400, "bad-request")
            if body["caller"] not in self.server.callers:
                raise page_api._Refused(403, "not-the-connectors-caller")
            with gateway.config.connect() as conn:
                signed_out = outside.state(conn)["signed_out_at"]
                if signed_out is not None and (started is None or float(started) <= signed_out):
                    # The connector's own check missed the user's sign-out: refused here too.
                    log(conn, outside.entry(now, "refused", {"sign_in": "signed-out"}, caller=body["caller"]))
                    conn.commit()
                    raise page_api._Refused(403, "signed-out")
            result = gateway.call(body["caller"], body["session"], body["tool"], body.get("arguments") or {},
                                  door="connector")
            return self._reply(200, {"text": result.text, "fields": result.fields})
        if path == "/v1/connector/consent":
            caller, client, redirect, code = (body.get(k) for k in ("caller", "client", "redirect", "code"))
            pairing = body.get("pairing")
            if not (isinstance(caller, str) and api.CALLER.match(caller) and isinstance(client, str)
                    and 0 < len(client) <= 200 and isinstance(redirect, str) and 0 < len(redirect) <= 300
                    and isinstance(code, str) and _CODE.match(code)
                    and (pairing is None or (isinstance(pairing, str) and len(pairing) <= 32))):
                raise page_api._Refused(400, "bad-request")
            if caller not in self.server.callers:
                raise page_api._Refused(403, "not-the-connectors-caller")
            with gateway.config.connect() as conn:
                if not outside.is_open(conn):
                    raise page_api._Refused(409, "closed")
                kind = conn.execute("select kind from gateway.callers where caller_id = %s", (caller,)).fetchone()
                if kind is None or kind[0] != "outside":
                    raise page_api._Refused(403, "not-outside")
                # The window's one card (DR-42), for a sign-in carrying the pairing code the user's
                # page shows: taking it closes the window, so a second sign-in in it raises nothing;
                # without the code (an outside poller's), nothing is raised and the window stays open,
                # until its PAIRING_WRONG_MAXth wrong code (from any address) closes it.
                taken = gateway.window.take(pairing)
                if taken == "shut":
                    raise page_api._Refused(409, "window-shut")       # no card outside the window
                if taken == "closed":
                    log(conn, outside.entry(now, "window-closed", {"wrong_codes": outside.PAIRING_WRONG_MAX}))
                    conn.commit()
                if taken in ("wrong", "closed"):
                    raise page_api._Refused(403, "wrong-pairing")
                card = outside.raise_consent(conn, caller=caller, client=client, redirect=redirect, code=code,
                                             now=now, log=log, pairing=outside.pairing_as_typed(pairing))
                conn.commit()
            return self._reply(200, {"card": card})
        if path == "/v1/connector/consent-state":
            card = body.get("card")
            if not isinstance(card, str) or not _CARD.match(card):
                raise page_api._Refused(400, "bad-request")
            with gateway.config.connect() as conn:
                return self._reply(200, {"state": outside.consent_state(conn, card, now)})
        if path == "/v1/connector/spike":
            refused = body.get("refused")
            if isinstance(refused, bool) or not isinstance(refused, int) or not 0 <= refused <= 1_000_000:
                raise page_api._Refused(400, "bad-request")
            with gateway.config.connect() as conn:
                card = outside.spike(conn, refused, now, log)
                conn.commit()
            return self._reply(200, {"card": card})
        if path == "/v1/connector/refused":
            why, address = body.get("why"), body.get("address")
            if not isinstance(why, str) or not _WHY.match(why) or (address is not None and not isinstance(address, str)):
                raise page_api._Refused(400, "bad-request")
            own, done = self.server.refused_slot(now)
            if own or done:
                with gateway.config.connect() as conn:
                    if done:
                        outside.refused_more(conn, minute=done[0], count=done[1], now=now, log=log)
                    if own:
                        outside.refused(conn, why=why, address=address_shown(address), now=now, log=log)
                    conn.commit()
            return self._reply(200, {})
        raise page_api._Refused(404, "not-found")


ConnectorListener.handler = _Handler
