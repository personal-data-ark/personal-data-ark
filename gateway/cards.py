"""Approval cards (contract §9): every ticket raises one, the user answers it on the page alone.

A release card is a row of `gateway.cards` beside its ticket. What it shows as the value is read
from the ticket's own stored detail at the moment the page asks (`view`), never from a copy: the
card shows exactly what the release would send (PDA-37). Once the detail is wiped (collected,
declined, lapsed: PDA-36) the card says so and shows nothing of it. The card's other fields are
the caller and its contract, the domain and the levels (given, asked), the purpose as the caller
wrote it (shown as quoted data), and the ticket's id. The page words all of it from its own fixed
templates (PDA-39); this module gives fields, not sentences.

Stage K adds the **action** card (gateway/actions.py): an action the assistant proposed for the
action agent, shown as it is stored with its hash; Do it once (send) hands it to the action agent
once, and the report worded from what came back is shown on the card. Do it once on an action card
carries the page's signature of it (`approval`, made by the page's server, DR-68), stored with the
action in the same transaction; an answer without one is refused (`unsigned`).

Stage H adds two cards with no ticket (gateway/outside.py): a **consent** card for a sign-in
through the connector (the client, its callback and the short code its sign-in page shows: Allow
is Send once), and a **spike** card telling the user the connector closed itself (Reopen is Send
once; Not this time leaves it closed).

`answer` is the user's one decision on a card: **Send once** releases that ticket alone (PDA-35),
**Not this time** declines it and wipes its detail (PDA-32). There is no standing permission: a
card changes no level (PDA-38). Each answer is logged as it happens (PDA-41). Only the page's
listener calls it (gateway/page_api.py), never a path a caller can reach.
"""

from __future__ import annotations

import datetime as dt
import json
import secrets
from collections import Counter

from gateway import actions
from gateway.placeholders import MARK
from gateway.scrub import CONTACT_WORDS

KIND_WORDS = {"person": "[a person]", "place": "[a place]", "organisation": "[an organisation]"}
LIST_MOST = 100


class CardError(Exception):
    """A card that cannot be answered: `not-found`, `answered`, `lapsed`."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def new_id() -> str:
    return "c-" + secrets.token_urlsafe(16)  # 128 random bits


def raise_card(conn, *, ticket: str, caller: str, contract: str, purpose: str | None, domain: str, given: str,
               asked: str, held: str, now: dt.datetime, lapses_at: dt.datetime) -> str:
    """A release card for a ticket just written, in the same transaction (PDA-37)."""
    card = new_id()
    shown = {"contract": contract, "domain": domain, "given": given, "asked": asked, "held": held}
    conn.execute("insert into gateway.cards (card_id, kind, ticket_id, caller_id, purpose, shown, created_at, "
                 "lapses_at) values (%s, 'release', %s, %s, %s, %s, %s, %s)",
                 (card, ticket, caller, purpose, json.dumps(shown), now, lapses_at))
    return card


def contact_names(items: list[dict]) -> list[str]:
    """What names each held contact detail on a card and in a release: its placeholder, and, for a
    fixed word (`[an email]`, DR-100) that its record holds more than once, which of them it is, in
    order of appearance within that record alone (`[an email] (2 of 2 in this record)`). Each
    occurrence is its own item, equal values or not, and nothing counts across records, so the names
    never say whether two details are one."""
    fixed = set(CONTACT_WORDS.values())
    totals = Counter((item.get("record"), item["placeholder"]) for item in items if item["placeholder"] in fixed)
    seen: Counter = Counter()
    out = []
    for item in items:
        key = (item.get("record"), item["placeholder"])
        if item["placeholder"] in fixed and totals[key] > 1:
            seen[key] += 1
            out.append(f"{item['placeholder']} ({seen[key]} of {totals[key]} in this record)")
        else:
            out.append(item["placeholder"])
    return out


def value(detail: str | None) -> list[dict]:
    """What would leave, from the ticket's stored detail: one item per record, `{record, text}`.
    The people and places of a level ticket from summary leave as placeholders given at release:
    the card shows their kind (`[a person]`), as the caller will see a placeholder in their place."""
    if not detail:
        return []
    held = json.loads(detail)
    refs = held.get("refs") or []
    out = []
    if held.get("kind") == "contacts":
        items = held.get("contacts", [])
        for item, name in zip(items, contact_names(items)):
            out.append({"record": item.get("record"), "text": f"{name}: {item['value']}"})
        return out
    for item in held.get("records", []):
        if "line" in item:
            text = MARK.sub(lambda m: KIND_WORDS.get(refs[int(m.group(1))][0], "[someone]"), item["line"])
        else:
            text = "; ".join(f"{k}: {v}" for k, v in item.get("fields", {}).items())
        out.append({"record": item.get("record"), "text": text})
    return out


_SELECT = ("select c.card_id, c.kind, c.state, c.caller_id, c.purpose, c.shown, c.created_at, c.lapses_at, "
           "c.answered_at, c.ticket_id, t.state, t.detail, a.action, a.hash, a.run, a.report, a.fields, a.provenance, "
           "a.wiped_at from gateway.cards c "
           "left join gateway.tickets t on t.ticket_id = c.ticket_id "
           "left join gateway.actions a on a.card_id = c.card_id")


def _view(row) -> dict:
    card, kind, state, caller, purpose, shown, created, lapses, answered, ticket, ticket_state, detail, *act = row
    shown = shown if isinstance(shown, dict) else json.loads(shown or "{}")
    stamp = lambda t: t.astimezone(dt.timezone.utc).isoformat() if t else None  # noqa: E731
    return {"card": card, "kind": kind, "state": state, "caller": caller, "contract": shown.get("contract"),
            "domain": shown.get("domain"), "given": shown.get("given"), "asked": shown.get("asked"),
            "held": shown.get("held"), "purpose": purpose, "ticket": ticket, "ticket_state": ticket_state,
            "client": shown.get("client"), "redirect": shown.get("redirect"), "code": shown.get("code"),
            "pairing": shown.get("pairing"), "refused": shown.get("refused"),
            "value": value(detail), "wiped": detail is None, "created_at": stamp(created),
            "lapses_at": stamp(lapses), "answered_at": stamp(answered),
            **(actions.view(*act) if kind == "action" else {})}


def view(conn, card: str) -> dict | None:
    row = conn.execute(_SELECT + " where c.card_id = %s", (card,)).fetchone()
    return _view(row) if row else None


def listing(conn, *, waiting: bool | None = None, most: int = 50) -> list[dict]:
    """Cards newest first: the waiting ones (`waiting=True`), the answered and lapsed ones
    (`False`), or all."""
    where = "" if waiting is None else (" where c.state = 'waiting'" if waiting else " where c.state <> 'waiting'")
    rows = conn.execute(_SELECT + where + " order by c.created_at desc, c.card_id limit %s",
                        (min(max(most, 1), LIST_MOST),)).fetchall()
    return [_view(r) for r in rows]


def answer(conn, card: str, send: bool, now: dt.datetime, log, approval: str | None = None) -> dict:
    """The user's answer to a waiting card: Send once (`send`) or Not this time. The ticket and
    the card change together, under a lock on both, and the answer is logged in the same
    transaction (PDA-41). Raises CardError when the card is unknown, answered or lapsed.

    The locks are taken in the one order every writer uses, the ticket's and then the card's (the
    sweep's order too, so the two never wait on each other in a circle), and the states are read
    again under them; each update changes a waiting row alone, so an answer racing the lapse
    never releases a lapsed ticket."""
    with conn.transaction():
        found = conn.execute("select ticket_id from gateway.cards where card_id = %s", (card,)).fetchone()
        if found is None:
            raise CardError("not-found")
        ticket = found[0]
        ticket_row = None
        if ticket is not None:
            ticket_row = conn.execute("select state, lapses_at from gateway.tickets where ticket_id = %s for update",
                                      (ticket,)).fetchone()
        row = conn.execute("select state, caller_id, purpose, shown, lapses_at from gateway.cards "
                           "where card_id = %s for update", (card,)).fetchone()
        state, caller, purpose, shown, lapses_at = row
        if ticket is None:
            return _answer_ticketless(conn, card, send, now, log, state, caller, shown, lapses_at, approval)
        ticket_state, ticket_lapses = ticket_row if ticket_row else (None, None)
        due = [t for t in (lapses_at, ticket_lapses) if t is not None]
        if state == "lapsed" or (state == "waiting" and (ticket_state == "lapsed" or any(t <= now for t in due))):
            raise CardError("lapsed")
        if state != "waiting" or ticket_state != "waiting":
            raise CardError("answered")
        if send:
            changed = conn.execute("update gateway.tickets set state = 'released', released_at = %s "
                                   "where ticket_id = %s and state = 'waiting'", (now, ticket)).rowcount
        else:
            changed = conn.execute("update gateway.tickets set state = 'declined', detail = null "
                                   "where ticket_id = %s and state = 'waiting'", (ticket,)).rowcount
        new_state = "approved" if send else "declined"
        changed += conn.execute("update gateway.cards set state = %s, answered_at = %s "
                                "where card_id = %s and state = 'waiting'", (new_state, now, card)).rowcount
        if changed != 2:  # cannot happen under the locks; never half an answer
            raise CardError("answered")
        shown = shown if isinstance(shown, dict) else json.loads(shown or "{}")
        log(conn, {"at": now, "caller_id": caller, "contract": shown.get("contract"), "session_id": None,
                   "tool": "card", "domain": shown.get("domain"), "purpose": purpose, "question": None,
                   "status": new_state, "reason": None, "rule": None, "level": None, "ticket_id": ticket,
                   "crossed": {"card": card, "answer": "send once" if send else "not this time"}})
    return view(conn, card)


def _answer_ticketless(conn, card, send, now, log, state, caller, shown, lapses_at, approval=None) -> dict:
    """A consent or spike card (stage H): the card alone changes, under its lock; a spike card's
    Send once reopens the connector in the same transaction."""
    if state == "lapsed" or (state == "waiting" and lapses_at is not None and lapses_at <= now):
        raise CardError("lapsed")
    if state != "waiting":
        raise CardError("answered")
    shown = shown if isinstance(shown, dict) else json.loads(shown or "{}")
    kind = conn.execute("select kind from gateway.cards where card_id = %s", (card,)).fetchone()[0]
    if kind == "action" and send:
        # The page's signature of this approval: the door and the VM check it (DR-68); here, its shape.
        if not (isinstance(approval, str) and actions.signature_shaped(approval)):
            raise CardError("unsigned")
        conn.execute("update gateway.actions set approval = %s where card_id = %s", (approval, card))
    new_state = "approved" if send else "declined"
    conn.execute("update gateway.cards set state = %s, answered_at = %s where card_id = %s and state = 'waiting'",
                 (new_state, now, card))
    words = {"consent": ("allow", "not this time"), "spike": ("reopen", "keep closed"),
             "action": ("do it once", "not this time")}.get(kind, ("send once",
                                                                                                "not this time"))
    log(conn, {"at": now, "caller_id": caller, "contract": None, "session_id": None, "tool": "card", "domain": None,
               "purpose": None, "question": None, "status": new_state, "reason": None, "rule": None, "level": None,
               "ticket_id": None, "crossed": {"card": card, "answer": words[0] if send else words[1]}})
    if kind == "spike" and send:
        from gateway import outside

        outside.reopen(conn, now, log)
    return view(conn, card)


def claim_for_notice(conn, now: dt.datetime, most: int = 20) -> list[str]:
    """The waiting cards no notification was sent for yet, marked as taken now: the page's server
    hands each id to the push sender (the id alone, PDA-39). A card is taken once."""
    with conn.transaction():
        rows = conn.execute(
            "update gateway.cards set notified_at = %s where card_id in (select card_id from gateway.cards "
            "where state = 'waiting' and notified_at is null and (lapses_at is null or lapses_at > %s) "
            "order by created_at limit %s for update skip locked) returning card_id", (now, now, most)).fetchall()
    return [r[0] for r in rows]
