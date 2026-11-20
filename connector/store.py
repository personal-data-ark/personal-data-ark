"""The connector's own small store (DR-40): enrolled clients, authorization codes and tokens, in a
SQLite file on the connector's own volume. Codes and tokens are kept by their SHA-256 alone, never
in clear (PDA-49). Nothing of the user's data and no database credential is here (PDA-48).

- A **code** is good for CODE_S seconds and once; a used code coming back ends the sign-in it was
  exchanged for (RFC 6749 section 4.1.2), but only when it comes with that sign-in's own client and
  PKCE verifier: a leaked used code alone (browser history, a referrer) ends nothing.
- An **access token** lives ACCESS_S seconds; a **refresh token** REFRESH_S, and is good once: using
  it issues a new pair in the same family (rotation), and a used one coming back ends the whole
  family (a stolen refresh token used twice ends the sign-in for both), whoever sends it and however
  soon: there is no grace for a duplicate. claude.ai is a public client whose client id is public,
  so "the same client, seconds later" cannot tell a client's own retry from a thief's race, and a
  grace would keep alive the pair a thief who refreshed first was given (DR-40).
- A family (one sign-in) keeps the time it **started** (its code's issue) through every rotation.
  Every token of a sign-in started before the user's "sign every outside client out" is refused
  (`signed_out`), and so is a code issued before it and every token of a family that was revoked.
- The spike close is kept here too, so a restart keeps the connector closed (PDA-50).
- The hashes of the tokens issued since this process started are also **remembered** in memory (at
  most REMEMBERED_MAX, oldest dropped; a hash found no longer live is forgotten), so the guard can
  tell the user's own client before spending a look-up of the address's allowance on it (stage J,
  step 0): remembering proves nothing, the store is still read for liveness.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import sqlite3
import threading
import time
from collections import OrderedDict
from pathlib import Path

ACCESS_S = 3600              # an hour
REFRESH_S = 30 * 86400       # thirty days, rotated at each use
CODE_S = 300                 # five minutes, once
REMEMBERED_MAX = 1000        # token hashes issued since start, kept in memory for the guard

SCHEMA = """
create table if not exists clients (
    client_id  text primary key,
    caller     text not null,
    enrolled   real not null
);
create table if not exists codes (
    hash          text primary key,
    client_id     text not null,
    caller        text not null,
    scopes        text not null,
    challenge     text not null,
    redirect_uri  text not null,
    explicit      integer not null,
    expires       real not null,
    used          integer not null default 0,
    family        text
);
create table if not exists tokens (
    hash       text primary key,
    kind       text not null check (kind in ('access', 'refresh')),
    client_id  text not null,
    caller     text not null,
    family     text not null,
    scopes     text not null,
    made       real not null,
    expires    real not null,
    used       integer not null default 0,
    revoked    integer not null default 0,
    started    real
);
create index if not exists tokens_family on tokens (family);
create table if not exists state (
    key    text primary key,
    value  text not null
);
"""


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def pkce_challenge(verifier: str) -> str:
    """S256: the challenge a verifier answers (RFC 7636)."""
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii", "replace")).digest()).decode().rstrip("=")


class Store:
    def __init__(self, path: Path, clock=time.time):
        self.path, self.clock = Path(path), clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._remembered: OrderedDict[str, None] = OrderedDict()
        with self._lock, self._con() as con:
            con.executescript(SCHEMA)
            # A store from before the review of stage H: the columns added since.
            for table, column in (("codes", "family text"), ("tokens", "started real"), ("tokens", "used_at real")):
                have = {row[1] for row in con.execute(f"pragma table_info({table})")}
                if column.split()[0] not in have:
                    con.execute(f"alter table {table} add column {column}")

    def _con(self):
        con = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        con.execute("pragma journal_mode=wal")
        return con

    def _run(self, sql: str, args=()) -> list:
        with self._lock:
            con = self._con()
            try:
                return con.execute(sql, args).fetchall()
            finally:
                con.close()

    # -- clients and codes -----------------------------------------------------------------------

    def enrol(self, client_id: str, caller: str) -> None:
        self._run("insert into clients (client_id, caller, enrolled) values (?, ?, ?) on conflict (client_id) "
                  "do update set caller = excluded.caller, enrolled = excluded.enrolled",
                  (client_id, caller, self.clock()))

    def put_code(self, code: str, *, client_id: str, caller: str, scopes: list[str], challenge: str,
                 redirect_uri: str, explicit: bool, family: str | None = None) -> None:
        """A code, with the sign-in (family) the gateway registered for it, when one was."""
        self._run("insert into codes (hash, client_id, caller, scopes, challenge, redirect_uri, explicit, expires, "
                  "family) values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (digest(code), client_id, caller, json.dumps(scopes), challenge, redirect_uri, int(explicit),
                   self.clock() + CODE_S, family))

    def code(self, code: str) -> dict | None:
        """A live code: unused, unexpired, issued after the last sign-out."""
        rows = self._run("select client_id, caller, scopes, challenge, redirect_uri, explicit, expires, family "
                         "from codes where hash = ? and used = 0 and expires > ?", (digest(code), self.clock()))
        if not rows:
            return None
        client_id, caller, scopes, challenge, redirect_uri, explicit, expires, family = rows[0]
        made = expires - CODE_S
        if made <= self.signed_out():
            return None
        return {"client_id": client_id, "caller": caller, "scopes": json.loads(scopes), "challenge": challenge,
                "redirect_uri": redirect_uri, "explicit": bool(explicit), "expires": expires, "made": made,
                "family": family}

    def take_code(self, code: str, family: str | None = None) -> bool:
        """Marks a live code used, noting the family it is exchanged for; False when it was not live
        (used, lapsed, unknown)."""
        with self._lock:
            con = self._con()
            try:
                cur = con.execute("update codes set used = 1, family = coalesce(family, ?) where hash = ? and used = 0 "
                                  "and expires > ?", (family, digest(code), self.clock()))
                return cur.rowcount == 1
            finally:
                con.close()

    def code_reused(self, code: str, client_id: str | None = None, verifier: str | None = None) -> bool:
        """A used code came back. With the client it was issued to and the PKCE verifier of its
        challenge, the sign-in it was exchanged for ends (RFC 6749 section 4.1.2): it is that sign-in's
        own client replaying it, or someone holding all three. Without them (a leaked code alone),
        nothing ends. True when it was one this store had issued and used."""
        rows = self._run("select family, client_id, challenge from codes where hash = ? and used = 1", (digest(code),))
        if not rows:
            return False
        family, issued_to, challenge = rows[0]
        if family and client_id == issued_to and verifier and secrets.compare_digest(pkce_challenge(verifier),
                                                                                       challenge):
            self.revoke(family=family)
        return True

    # -- tokens ------------------------------------------------------------------------------------

    def issue(self, client_id: str, caller: str, scopes: list[str], family: str | None = None,
              started: float | None = None) -> tuple[str, str, str]:
        """A new access token and refresh token (a new family unless one is given), of a sign-in
        that started at `started` (now unless given; a rotation passes its family's)."""
        family = family or secrets.token_urlsafe(18)
        access, refresh, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), self.clock()
        started = now if started is None else min(float(started), now)
        with self._lock:
            con = self._con()
            try:
                for raw, kind, life in ((access, "access", ACCESS_S), (refresh, "refresh", REFRESH_S)):
                    con.execute("insert into tokens (hash, kind, client_id, caller, family, scopes, made, expires, "
                                "started) values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                (digest(raw), kind, client_id, caller, family, json.dumps(scopes), now, now + life,
                                 started))
                    self._remembered[digest(raw)] = None
                while len(self._remembered) > REMEMBERED_MAX:
                    self._remembered.popitem(last=False)
            finally:
                con.close()
        return access, refresh, family

    def remembered(self, raw: str) -> bool:
        """Whether `raw` is a token this process issued and has not found ended since (memory only,
        no store read): the guard checks it before the look-up allowance."""
        return bool(raw) and digest(raw) in self._remembered

    def forget(self, raw: str) -> None:
        with self._lock:
            self._remembered.pop(digest(raw), None)

    def _row(self, raw: str, kind: str):
        rows = self._run("select client_id, caller, family, scopes, made, expires, used, revoked, started, used_at "
                         "from tokens where hash = ? and kind = ?", (digest(raw), kind))
        return rows[0] if rows else None

    def signed_out(self) -> float:
        rows = self._run("select value from state where key = 'signed_out_at'")
        return float(rows[0][0]) if rows else 0.0

    def token(self, raw: str, kind: str) -> dict | None:
        """A live token: unexpired, not revoked, of a sign-in started after the last sign-out (a
        refresh token: unused)."""
        if not raw:
            return None
        row = self._row(raw, kind)
        if row is None:
            return None
        client_id, caller, family, scopes, made, expires, used, revoked, started, _ = row
        started = made if started is None else min(started, made)
        if revoked or expires <= self.clock() or started <= self.signed_out() or (kind == "refresh" and used):
            return None
        return {"client_id": client_id, "caller": caller, "family": family, "scopes": json.loads(scopes),
                "made": made, "expires": expires, "started": started}

    def known(self, raw: str, kind: str) -> str | None:
        """"live", "ended" (one this connector issued that has ended), or None (never issued here)."""
        if not raw or self._row(raw, kind) is None:
            return None
        return "live" if self.token(raw, kind) else "ended"

    def renewable(self, raw: str) -> bool:
        """An access token this connector issued that has ended while its sign-in still holds a live
        refresh token (unused, unexpired, not revoked, begun after the last sign-out): the user's own
        client, whose next step is the refresh (connector/guard.py counts it apart). Only the family's
        newest access token counts, or one that ended within one access lifetime (stage J, step 0):
        an older one of a live sign-in is no longer the client's, whoever holds it."""
        row = self._row(raw, "access") if raw else None
        if row is None or self.token(raw, "access"):
            return False
        family, made, expires = row[2], row[4], row[5]
        if expires <= self.clock() - ACCESS_S:
            newer = self._run("select 1 from tokens where family = ? and kind = 'access' and made > ? limit 1",
                              (family, made))
            if newer:
                return False
        rows = self._run("select 1 from tokens where family = ? and kind = 'refresh' and used = 0 and revoked = 0 "
                         "and expires > ? and min(coalesce(started, made), made) > ? limit 1",
                         (family, self.clock(), self.signed_out()))
        return bool(rows)

    def use_refresh(self, raw: str, client_id: str | None = None) -> bool:
        """Spends a live refresh token; a used one coming back revokes its whole family (the pair its
        first use issued with it), and so does the loser of two uses at once (it is a reuse too),
        whatever client id it comes with. `client_id` is kept for the callers' sake: it proves
        nothing, a public client's id being public."""
        row = self._row(raw, "refresh")
        if row is None:
            return False
        if row[6]:
            self._reused(raw)
            return False
        with self._lock:
            con = self._con()
            try:
                won = con.execute("update tokens set used = 1, used_at = ? where hash = ? and kind = 'refresh' "
                                  "and used = 0", (self.clock(), digest(raw))).rowcount == 1
            finally:
                con.close()
        if not won:
            self._reused(raw)
        return won

    def _reused(self, raw: str) -> None:
        row = self._row(raw, "refresh")
        self.revoke(family=row[2])

    def revoke(self, *, family: str | None = None, every: bool = False) -> None:
        if every:
            self._run("update tokens set revoked = 1")
        elif family:
            self._run("update tokens set revoked = 1 where family = ?", (family,))

    def forget_clients(self, keep) -> list[str]:
        """Ends, by deleting them, every sign-in of a client not in `keep` (the client ids the connector serves now):
        its enrolment, its codes and its tokens, live or not (DR-238). A client taken off `connector.clients` and
        chosen again later starts from nothing: a new window, pairing code and consent card. Returns the client ids
        whose rows were deleted, sorted."""
        keep = sorted(set(keep))
        marks = ", ".join("?" for _ in keep) or "''"
        found = set()
        with self._lock:
            con = self._con()
            try:
                for table in ("clients", "codes", "tokens"):
                    # The marks are "?" alone, one per kept id: no value is written into the statement.
                    rows = con.execute(f"select distinct client_id from {table} "  # nosec B608
                                       f"where client_id not in ({marks})", keep).fetchall()
                    found.update(r[0] for r in rows)
                    con.execute(f"delete from {table} where client_id not in ({marks})", keep)  # nosec B608
            finally:
                con.close()
            if found:                       # memory only, a hint for the guard: kept honest
                self._remembered.clear()
        return sorted(found)

    def sign_out(self, at: float) -> bool:
        """The user signed every outside client out at `at` (the gateway's time): tokens made before
        it are refused from now on. True when this was news."""
        if at <= self.signed_out():
            return False
        self._run("insert into state (key, value) values ('signed_out_at', ?) on conflict (key) "
                  "do update set value = excluded.value", (str(at),))
        return True

    def purge(self) -> None:
        now = self.clock()
        self._run("delete from codes where expires < ?", (now - 3600,))
        self._run("delete from tokens where expires < ?", (now - 86400,))

    # -- the spike close ----------------------------------------------------------------------------

    def closed(self) -> dict:
        rows = self._run("select value from state where key = 'closed'")
        return json.loads(rows[0][0]) if rows else {"closed": False, "told": True, "refused": 0}

    def set_closed(self, closed: bool, told: bool, refused: int = 0) -> None:
        self._run("insert into state (key, value) values ('closed', ?) on conflict (key) do update set "
                  "value = excluded.value", (json.dumps({"closed": closed, "told": told, "refused": refused}),))
