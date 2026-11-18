"""A session's placeholders: stand-ins for people, personal places and organisations not named as
safe to name (contract §7).

Within one session the same person or place always gets the same placeholder, and two never share
one (PDA-25); they are given in order of first appearance, from A (PDA-26); a new session starts
afresh. A placeholder is the next letter of a counter, never a function of the value (PDA-57).
The map stays in the gateway's memory (PDA-28): it is never sent to a caller.

A result is laid out on a `fork()` of the session; its new placeholders are kept (`keep()`) only
when the answer leaves, so a refused or failed answer hands out nothing and moves no letter.
"""

from __future__ import annotations

import re
import threading
import time

PREFIX = {"person": "Person", "place": "Place", "organisation": "Organisation"}
CONTACT = {"email", "phone", "address"}


def letters(n: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA, 27 -> AB."""
    out = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


class Session:
    """One caller's session: placeholder <-> (kind, key), where the key is the gateway's own handle
    for a person (an address) or a place (its normalised text)."""

    def __init__(self, by_placeholder: dict[str, tuple[str, str]] | None = None):
        self.by_placeholder: dict[str, tuple[str, str]] = dict(by_placeholder or {})
        self.by_key: dict[tuple[str, str], str] = {v: k for k, v in self.by_placeholder.items()}
        self.used = time.monotonic()
        self.guard = threading.Lock()  # one call at a time lays out on a session (letters stay distinct)

    def fork(self) -> "Session":
        return Session(self.by_placeholder)

    def keep(self, fork: "Session") -> None:
        """Take the placeholders a fork gave (the answer it laid out has left)."""
        self.by_placeholder.update(fork.by_placeholder)
        self.by_key.update(fork.by_key)

    def placeholder(self, kind: str, key: str) -> str:
        if (kind, key) in self.by_key:
            return self.by_key[(kind, key)]
        prefix = PREFIX[kind]
        n = sum(1 for _, (k, _key) in self.by_placeholder.items() if k == kind)
        given = f"{prefix} {letters(n)}"
        self.by_placeholder[given] = (kind, key)
        self.by_key[(kind, key)] = given
        return given

    def contact(self, what: str, kind: str | None, key: str | None) -> str:
        """`[phone of Person A]`; a contact detail no person in the record owns: `[phone]`."""
        assert what in CONTACT
        if kind is None or key is None:
            return f"[{what}]"
        return f"[{what} of {self.placeholder(kind, key)}]"

    def lookup(self, given: str) -> tuple[str, str] | None:
        """What a placeholder this session was shown stands for; anything else: None (PDA-27)."""
        return self.by_placeholder.get(given.strip()) if isinstance(given, str) else None


MARK = re.compile(r"\ue000(\d+)\ue001")


class Deferred(Session):
    """A session that gives no placeholder: each one asked for is a mark (`\ue000N\ue001`) and its
    (kind, key) is noted in `refs`. A ticket holds what was laid out with it, and the real
    placeholders are given only when the detail is released (`fill`), so nothing the caller was
    not shown enters the session's map (PDA-26, PDA-27)."""

    def __init__(self):
        super().__init__()
        self.refs: list[tuple[str, str]] = []

    def placeholder(self, kind: str, key: str) -> str:
        if (kind, key) not in self.refs:
            self.refs.append((kind, key))
        return "\ue000" + str(self.refs.index((kind, key))) + "\ue001"


def fill(text: str, refs: list, session: Session) -> str:
    """A text laid out on a `Deferred` session, with the session's own placeholders put in for its
    marks, given now in order of appearance (stage F calls it when a detail is released)."""
    return MARK.sub(lambda m: session.placeholder(*refs[int(m.group(1))]), text)


class Sessions:
    """Every live session, by (caller, session id): a caller can never reach another caller's
    session, whatever id it sends. Idle sessions are dropped after `idle` seconds; past `most`
    sessions of one caller, that caller's own oldest goes (one caller never pushes out another's);
    past `total` sessions in all, the oldest session of the caller holding the most goes."""

    def __init__(self, idle: float = 24 * 3600, most: int = 100, total: int = 1000, clock=time.monotonic):
        self._sessions: dict[tuple[str, str], Session] = {}
        self._lock = threading.Lock()
        self.idle, self.most, self.total, self.clock = idle, most, total, clock

    def __len__(self) -> int:
        return len(self._sessions)

    def peek(self, caller: str, session_id: str) -> Session | None:
        """A live session, if there is one; never makes one, nor counts as its use."""
        with self._lock:
            session = self._sessions.get((caller, session_id))
            return session if session is not None and self.clock() - session.used <= self.idle else None

    def get(self, caller: str, session_id: str) -> Session:
        with self._lock:
            now = self.clock()
            for key in [k for k, s in self._sessions.items() if now - s.used > self.idle]:
                del self._sessions[key]
            session = self._sessions.get((caller, session_id))
            if session is None:
                mine = [k for k in self._sessions if k[0] == caller]
                while len(mine) >= self.most:
                    oldest = min(mine, key=lambda k: self._sessions[k].used)
                    del self._sessions[oldest]
                    mine.remove(oldest)
                while len(self._sessions) >= self.total:
                    counts: dict[str, int] = {}
                    for c, _ in self._sessions:
                        counts[c] = counts.get(c, 0) + 1
                    biggest = max(counts, key=lambda c: (counts[c], c == caller))
                    oldest = min((k for k in self._sessions if k[0] == biggest), key=lambda k: self._sessions[k].used)
                    del self._sessions[oldest]
                session = self._sessions[(caller, session_id)] = Session()
            session.used = now
            return session
