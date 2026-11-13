"""The connector's side of the gateway (stage H): the kill switch, the spike close, the enrolment
window and the consent cards (DR-42, DR-44). They are held here, not in the connector, so they
close the door even if the connector itself were taken over (PDA-55).

- **The switch** (`gateway.connector.is_on`): off, every call through the connector is refused in
  fixed words (`connector-off`, PDA-46), and no sign-in is taken; on, served. Set on the page alone;
  each change is logged (PDA-55).
- **The spike close** (`closed_at`): the connector reports a burst of refused sign-ins or tokens
  and stays closed (as the switch off) until the user reopens it, from the card it raised or the
  Domains page (PDA-50). Logged both ways.
- **Signing every outside client out** (`signed_out_at`): the connector refuses every token
  issued before it, from the next request on; a client signs in again through the window and a card.
- **The enrolment window**: open for WINDOW_S seconds from the user's tap on the page, in this
  process's memory alone (a restart closes it). Outside it `/authorize` raises no card. Opening it
  makes a **pairing code** (PAIRING_DIGITS digits) that the user's page shows and the sign-in page
  asks for: only a sign-in carrying it raises a card, so an outside poller cannot take the window
  (a wrong or missing code raises nothing; the connector counts it toward the spike close). The
  window counts the wrong codes it is sent, from any address: the PAIRING_WRONG_MAXth closes it,
  and the page says it closed on wrong codes (the user opens it again, with a new code). So one
  opening of the window takes PAIRING_WRONG_MAX guesses at most, of 10**PAIRING_DIGITS codes. It
  holds one consent card: the first sign-in with the right code takes the window (closed to any
  other), and answering that card closes it too.
- **A consent card** (kind `consent`): raised for a sign-in inside the window, showing the client,
  its callback, the pairing code it carried and a short code the sign-in page shows too; the user
  allows it (Send once) or not. It lapses after CONSENT_S seconds. The connector issues a code only
  once it is allowed.

Nothing here reads the store's domain tables or answers a caller.
"""

from __future__ import annotations

import datetime as dt
import hmac
import json
import re
import secrets
import threading
import time

from gateway import cards

WINDOW_S = 300            # the enrolment window: five minutes from the user's tap
CONSENT_S = 600           # a consent card waits this long, then lapses
TOOL = "connector"        # the log's tool name for the connector's own events
PAIRING_DIGITS = 8        # the window's pairing code: the sign-in page asks for it before any card
PAIRING_WRONG_MAX = 5     # wrong codes (from anyone) that close the window: guesses per opening, at most
WRONG_CODES = "wrong-codes"   # why a window closed before its time: the page says so
_SPACING = re.compile(r"[\s\-.]")


def pairing_as_typed(text) -> str | None:
    """A pairing code as the user may type it ("1234 5678", "1234-5678"): its digits, else None."""
    if not isinstance(text, str) or len(text) > 32:
        return None
    found = _SPACING.sub("", text)
    return found if len(found) == PAIRING_DIGITS and found.isascii() and found.isdigit() else None


class Window:
    """The enrolment window and its pairing code, in memory: a restart of the gateway closes it."""

    def __init__(self, clock=time.monotonic):
        self.clock, self._until, self._pairing, self._lock = clock, 0.0, None, threading.Lock()
        self._wrong, self._ended = 0, None

    def left(self) -> int:
        with self._lock:
            return max(0, int(round(self._until - self.clock())))

    def pairing(self) -> str | None:
        """The pairing code while the window is open (the user's page shows it), else None."""
        with self._lock:
            return self._pairing if self._until - self.clock() >= 0.5 else None

    def ended(self) -> str | None:
        """Why the last window closed before its time, for the page: WRONG_CODES, else None."""
        with self._lock:
            return self._ended

    def open(self, seconds: int = WINDOW_S) -> str:
        """Opens the window with a fresh pairing code, which it returns (an earlier one no longer
        counts), and a fresh count of wrong codes."""
        with self._lock:
            self._until = self.clock() + seconds
            self._pairing = "".join(secrets.choice("0123456789") for _ in range(PAIRING_DIGITS))
            self._wrong, self._ended = 0, None
            return self._pairing

    def close(self) -> None:
        with self._lock:
            self._until, self._pairing, self._ended = 0.0, None, None

    def take(self, pairing) -> str:
        """The window's one consent card, for a sign-in carrying the pairing code: "taken" (and the
        window closed), "wrong" (a missing or wrong code: nothing raised; the window stays open for
        the user until PAIRING_WRONG_MAX of them), "closed" (this wrong code was the last one the
        window takes: it is closed now, and the page says why) or "shut" (not open)."""
        typed = pairing_as_typed(pairing)
        with self._lock:
            if self._until - self.clock() < 0.5 or self._pairing is None:
                return "shut"
            if typed is None or not hmac.compare_digest(typed.encode(), self._pairing.encode()):
                self._wrong += 1
                if self._wrong >= PAIRING_WRONG_MAX:
                    self._until, self._pairing, self._ended = 0.0, None, WRONG_CODES
                    return "closed"
                return "wrong"
            self._until, self._pairing = 0.0, None
            return "taken"


def entry(now, status: str, crossed: dict, caller: str | None = None, reason: str | None = None) -> dict:
    return {"at": now, "caller_id": caller, "contract": None, "session_id": None, "tool": TOOL, "domain": None,
            "purpose": None, "question": None, "status": status, "reason": reason, "rule": None, "level": None,
            "ticket_id": None, "crossed": crossed}


def state(conn) -> dict:
    """The switch as it stands: on, closed by a spike (and how many refusals), signed out when."""
    row = conn.execute("select is_on, closed_at, refused, signed_out_at from gateway.connector where one").fetchone()
    if row is None:      # a store from before stage H that was not migrated: on, as the schema's default
        return {"on": True, "closed": False, "refused": 0, "signed_out_at": None}
    on, closed_at, refused, signed_out = row
    stamp = signed_out.astimezone(dt.timezone.utc).timestamp() if signed_out else None
    return {"on": bool(on), "closed": closed_at is not None, "refused": refused, "signed_out_at": stamp}


def is_open(conn) -> bool:
    found = state(conn)
    return found["on"] and not found["closed"]


def _ensure(conn) -> None:
    conn.execute("insert into gateway.connector (one) values (true) on conflict do nothing")


def switch(conn, on: bool, now, log) -> None:
    """The user's kill switch (PDA-46, PDA-55): logged both ways."""
    _ensure(conn)
    conn.execute("update gateway.connector set is_on = %s, changed_at = %s where one", (on, now))
    log(conn, entry(now, "on" if on else "off", {"switch": "on" if on else "off"}))


def spike(conn, refused: int, now, log) -> str | None:
    """The connector closed itself on a burst of refusals: closed here too, a card tells the user
    (one at a time), logged. Returns the card's id, or None when it was closed already."""
    _ensure(conn)
    changed = conn.execute("update gateway.connector set closed_at = %s, refused = %s, changed_at = %s "
                           "where one and closed_at is null", (now, max(int(refused), 0), now)).rowcount
    if not changed:
        return None
    card = cards.new_id()
    conn.execute("insert into gateway.cards (card_id, kind, shown, created_at) values (%s, 'spike', %s, %s)",
                 (card, json.dumps({"refused": max(int(refused), 0)}), now))
    log(conn, entry(now, "closed", {"spike": max(int(refused), 0), "card": card}))
    return card


def reopen(conn, now, log) -> bool:
    """The user reopens a connector a spike closed: a waiting spike card is answered with it."""
    _ensure(conn)
    changed = conn.execute("update gateway.connector set closed_at = null, refused = 0, changed_at = %s "
                           "where one and closed_at is not null", (now,)).rowcount
    if changed:
        conn.execute("update gateway.cards set state = 'approved', answered_at = %s "
                     "where kind = 'spike' and state = 'waiting'", (now,))
        log(conn, entry(now, "reopened", {}))
    return bool(changed)


def sign_out(conn, now, log) -> None:
    """Every token issued so far is refused from the connector's next request on."""
    _ensure(conn)
    conn.execute("update gateway.connector set signed_out_at = %s, changed_at = %s where one", (now, now))
    log(conn, entry(now, "signed-out", {}))


def raise_consent(conn, *, caller: str, client: str, redirect: str, code: str, now, log,
                  pairing: str | None = None) -> str:
    """A consent card for a sign-in inside the window (DR-42): the client, its callback, the pairing
    code it carried and the short code its sign-in page shows. Logged."""
    card = cards.new_id()
    shown = {"client": client[:200], "redirect": redirect[:300], "code": code[:12]}
    if pairing:
        shown["pairing"] = pairing[:PAIRING_DIGITS]
    conn.execute("insert into gateway.cards (card_id, kind, caller_id, shown, created_at, lapses_at) "
                 "values (%s, 'consent', %s, %s, %s, %s)",
                 (card, caller, json.dumps(shown), now, now + dt.timedelta(seconds=CONSENT_S)))
    log(conn, entry(now, "consent-card", {"card": card, "client": shown["client"]}, caller=caller))
    return card


def consent_state(conn, card: str, now) -> str:
    """waiting, approved, declined or lapsed (a card unanswered past its time, or not a consent card)."""
    row = conn.execute("select state, lapses_at from gateway.cards where card_id = %s and kind = 'consent'",
                       (card,)).fetchone()
    if row is None:
        return "lapsed"
    found, lapses_at = row
    if found == "waiting" and lapses_at is not None and lapses_at <= now:
        return "lapsed"
    return found


def refused(conn, *, why: str, address: str | None, now, log) -> None:
    """A sign-in or token the connector refused: the reason and the caller's address (PDA-50's count
    is the connector's; this is the user's record of it)."""
    log(conn, entry(now, "refused", {"sign_in": why[:40], "address": (address or "")[:64]}))


def refused_more(conn, *, minute, count: int, now, log) -> None:
    """The refusals of one minute past the log's share for it, as one entry: how many, and when."""
    log(conn, entry(now, "refused", {"sign_in": "more", "count": int(count),
                                     "minute": minute.isoformat() if hasattr(minute, "isoformat") else str(minute)}))
