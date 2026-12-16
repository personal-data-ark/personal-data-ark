"""Callers, contracts and levels, in the store's gateway tables (contract §4, §5).

Each caller has exactly one contract in force; a change makes a new version and keeps the old
ones, so every log entry can be read against the contract it was answered under (PDA-7). The
gateway reads the contract in force at every call, so a change takes effect on the caller's next
call (PDA-19). The settings' `callers` block gives each listed caller its STARTING contract, copied
in the first time the gateway starts with it (`seed`); a caller not listed, and a domain a listed
caller leaves out, starts at none (beyond ask, which none leaves unused: PDA-11, DR-391). After that only the user changes a caller (PDA-9): `change`
is for the user's own interface (the page, stage F), never on a path a caller can reach.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from gateway import DOMAINS, LEVELS

START = {"level": "none", "beyond": "ask"}             # PDA-11: nothing until the user gives more (DR-391)
START_BUDGET = {"requests": 500, "minutes": 1440}
KINDS = ("outside", "local", "assistant")


class RuleError(ValueError):
    """A change the rules refuse."""


@dataclass(frozen=True)
class Contract:
    caller: str
    kind: str
    is_on: bool
    version: int
    budget_requests: int
    budget_period: dt.timedelta
    levels: dict           # domain -> (level, beyond)

    @property
    def name(self) -> str:
        """`<caller>@<version>`, as the footer names it (PDA-8)."""
        return f"{self.caller}@{self.version}"


def _insert_contract(cur, caller: str, version: int, budget: dict, levels: dict) -> None:
    cur.execute("insert into gateway.contracts (caller_id, version, in_force, budget_requests, budget_period) "
                "values (%s, %s, true, %s, make_interval(mins => %s))",
                (caller, version, budget["requests"], budget["minutes"]))
    for domain in DOMAINS:
        rule = levels.get(domain, START)
        cur.execute("insert into gateway.levels (caller_id, version, domain, level, beyond) values (%s, %s, %s, %s, %s)",
                    (caller, version, domain, rule["level"], rule["beyond"]))


def add_caller(conn, caller: str, *, kind: str, levels: dict | None = None, budget: dict | None = None) -> bool:
    """Add a caller with its first contract, unless it is there already (then nothing changes).
    True when it was added. Inside the caller's transaction."""
    if kind not in KINDS:
        raise RuleError(f"rules: {kind!r} is not a kind of caller")
    cur = conn.cursor()
    cur.execute("insert into gateway.callers (caller_id, kind) values (%s, %s) on conflict do nothing", (caller, kind))
    if cur.rowcount == 0:
        return False
    _insert_contract(cur, caller, 1, budget or START_BUDGET, levels or {})
    return True


# The assistant's own caller (DR-35): it serves the user alone, on the user's own page, so it starts
# at full in every domain, with beyond never (nothing is beyond full: no ticket, no card from a
# model). The user lowers or switches it on the Domains page like any caller. An outside caller's
# question (`ask`) never reads as this caller: it reads as that caller, at that caller's levels.
ASSISTANT = "assistant"
ASSISTANT_LEVELS = {d: {"level": "full", "beyond": "never"} for d in DOMAINS}
ASSISTANT_BUDGET = {"requests": 2000, "minutes": 1440}


def seed_assistant(conn) -> str | None:
    """The assistant's caller with its starting contract, unless it is there already: "added"; a
    caller of that name from before the assistant (an outside or local one) is made the assistant's
    own, keeping the levels the user gave it: "repaired" (it is never admitted at a door again,
    core.py); else None."""
    with conn.transaction():
        if add_caller(conn, ASSISTANT, kind="assistant", levels=ASSISTANT_LEVELS, budget=ASSISTANT_BUDGET):
            return "added"
        cur = conn.execute("update gateway.callers set kind = 'assistant' where caller_id = %s and kind <> 'assistant'",
                           (ASSISTANT,))
        return "repaired" if cur.rowcount else None


def seed(conn, settings) -> list[str]:
    """Copy each caller the settings list into the gateway's tables, if it is not there yet, with
    its starting contract. Callers already there are left as the user set them. A listed connector
    client's own caller waits until `connector.clients` chooses that client (`seeded_callers`)."""
    added = []
    with conn.transaction():
        for caller in settings.seeded_callers():
            levels = {d: settings.start_level(caller, d) for d in DOMAINS}
            if add_caller(conn, caller, kind=settings.caller_kind(caller), levels=levels,
                          budget=settings.caller_budget(caller)):
                added.append(caller)
    return added


def contract(conn, caller: str) -> Contract | None:
    """The caller's contract in force, read now (PDA-19); None for a caller the gateway does not know."""
    row = conn.execute(
        "select c.kind, c.is_on, k.version, k.budget_requests, k.budget_period from gateway.callers c "
        "join gateway.contracts k on k.caller_id = c.caller_id and k.in_force where c.caller_id = %s",
        (caller,)).fetchone()
    if row is None:
        return None
    kind, is_on, version, requests, period = row
    levels = {d: (START["level"], START["beyond"]) for d in DOMAINS}
    for domain, level, beyond in conn.execute(
            "select domain, level, beyond from gateway.levels where caller_id = %s and version = %s",
            (caller, version)).fetchall():
        levels[domain] = (level, beyond)
    return Contract(caller, kind, is_on, version, requests, period, levels)


def change(conn, caller: str, *, levels: dict | None = None, budget: dict | None = None,
           now: dt.datetime | None = None, closed: list | None = None) -> int:
    """A new contract version for `caller`: the one in force with `levels` ({domain: {level?,
    beyond?}}) and `budget` ({requests?, minutes?}) changed. The old version stays, out of force.
    For the user's own interface alone (PDA-9). Returns the new version.

    A domain lowered to none takes with it, in the same transaction, the caller's waiting tickets of that
    domain and their cards: declined, the held detail dropped (DR-391), so no card can still send what none
    withholds. Each is added to `closed` ({"ticket", "card", "domain"}) for the caller to log."""
    with conn.transaction():
        current = contract(conn, caller)
        if current is None:
            raise RuleError("rules: no such caller")
        merged = {d: {"level": lv, "beyond": bd} for d, (lv, bd) in current.levels.items()}
        for domain, rule in (levels or {}).items():
            if domain not in DOMAINS:
                raise RuleError(f"rules: {domain!r} is not a domain")
            merged[domain] = {**merged[domain], **rule}
            if merged[domain]["level"] not in LEVELS or merged[domain]["beyond"] not in ("ask", "never"):
                raise RuleError(f"rules: {domain}: not a level and beyond setting")
        minutes = int(current.budget_period.total_seconds() // 60)
        new_budget = {"requests": current.budget_requests, "minutes": minutes, **(budget or {})}
        cur = conn.cursor()
        cur.execute("update gateway.contracts set in_force = false where caller_id = %s and in_force", (caller,))
        version = current.version + 1
        _insert_contract(cur, caller, version, new_budget, merged)
        lowered = [d for d in DOMAINS if merged[d]["level"] == "none" and current.levels[d][0] != "none"]
        found = close_at_none(conn, caller, lowered, now or dt.datetime.now(dt.timezone.utc))
        if closed is not None:
            closed.extend(found)
    return version


def close_at_none(conn, caller: str, domains: list, now: dt.datetime) -> list[dict]:
    """Decline the caller's waiting tickets of `domains` (now at none) and their waiting cards, the detail
    dropped: locks in the one order every writer takes, the ticket's then the card's (cards.answer, the sweep).
    Inside the caller's transaction."""
    closed = []
    for domain in domains:
        tickets = conn.execute("select ticket_id from gateway.tickets where caller_id = %s and domain = %s "
                               "and state = 'waiting' order by ticket_id for update", (caller, domain)).fetchall()
        for (ticket,) in tickets:
            conn.execute("update gateway.tickets set state = 'declined', detail = null "
                         "where ticket_id = %s and state = 'waiting'", (ticket,))
            cards = conn.execute("update gateway.cards set state = 'declined', answered_at = %s "
                                 "where ticket_id = %s and state = 'waiting' returning card_id",
                                 (now, ticket)).fetchall()
            closed.append({"ticket": ticket, "card": cards[0][0] if cards else None, "domain": domain})
    return closed


def switch(conn, caller: str, on: bool) -> None:
    """Switch a caller off or on (PDA-6). For the user's own interface alone."""
    with conn.transaction():
        cur = conn.execute("update gateway.callers set is_on = %s where caller_id = %s", (on, caller))
        if cur.rowcount != 1:
            raise RuleError("rules: no such caller")
