"""The action agent's gate, the gateway's half (stage K, DR-65 to DR-69): every action is first a card.

The assistant proposes an action through the chat's `propose_action` tool (assistant_api.py): a
request to act, never an act. The gateway checks it against the one action kind there is
(`fill-form`, on the made-up test page inside the action agent's VM: TEST_PAGE), writes it down
whole as the **action** (the page's address, each field's name and the exact value to type, the
button to press, the card's id and when it lapses), hashes it (SHA-256 over its canonical JSON:
`digest`) and raises an `action` card for it in the same transaction. The card shows the action as
it is stored, read at the moment the page asks, never a copy (as a release card shows its ticket's
detail, PDA-37), and the hash with it.

What the hash proves, and what it does not (stage K's fix round, DR-68): it proves the action the
VM runs is the one stored here and shown on the card, unchanged on the way from this table to the
VM. It does not prove that the user approved it: anything that can write this table or speak for
the gateway (the gateway's container, the act-link process in it, or a local process holding the
door's token) can make an action and its hash alike. The approval itself is the page's signature:
when the user presses Do it once, the page's server (a container of its own, holding an Ed25519 key
the gateway never sees: web/approvals.py) recomputes the hash from the text it shows, signs
`approve|<card>|<hash>|<lapse>` and passes the signature here with the answer (`approval`, stored
with the action); the door and the VM's agent check it with the page's public key before anything
runs. So an approval is made by the page's container alone (or by whoever controls it, or Docker
on this machine, or can replace the pinned public key there: this machine's user and its
administrators). An action can name one page alone today: the made-up test page on the VM's loopback.

Nothing happens until the user approves the card on the page (Do it once). The host side (a
process on this machine, action_agent/gate.py) asks through the act link (gateway/act_link.py)
for the next approved action: `claim` hands each approved action out once, with its hash and its
approval, and never again (`run` goes from nothing to `handed` under a row lock); an action whose
card lapsed, or whose approval came after the action's own lapse, is never handed out (`lapsed`).
The VM's agent recomputes the hash and checks the approval before it acts, and refuses any
difference; it runs a card once.

A value (and the button's label) is one line of text that shows as it is (`_plain_text`): NFC
(values are normalised to it before they are hashed), and no controls, format characters, line or
paragraph separators, spaces but the ASCII one, combining marks, default-ignorable or blank-looking
code points (UNSEEN, carried as a table), unassigned or private-use code points, and for now no
right-to-left letters (right-to-left text cannot be put in an action yet). The VM's agent refuses
the same (action_agent/vm/act.py; a test holds the two rules equal).

The card shows where the proposal came from (`provenance`): the assistant in the chat, the chat
turn's time, the user's message that started it (its first 200 characters) and the domains the
assistant read in that turn, so a proposal the user did not ask for stands out.

Values do not stay (as a ticket's detail does not, PDA-33, PDA-36): once the action is closed (its
report stored, or its card declined or lapsed) and the gateway's lapse has passed again (one hour
by default), the sweep wipes the action's text, its provenance, the values in its report, its hash
and the page's signature (either would let a guessed value be confirmed: Part K's second fix round,
L2; everything that compares them, the claim and the report, is done by then); what stays is the
card, the field names and the outcome. The log never holds a value, nor the hash.

What comes back (`report`) is checked against fixed shapes and worded HERE, by code, from fixed
words and the values the card showed (`report_words`): nothing the page in the VM wrote, and
nothing a model wrote, reaches the report. The report is stored with the action and logged. An
action handed out and never reported within REPORT_S is `unknown` (it may have run), never
handed out again.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import secrets
import unicodedata

FORMAT = "personal-data-ark/action/1"
KIND = "fill-form"
# The made-up test page the VM's own seed installs and serves on the VM's loopback (action_agent/vm/
# testpage.py): the one address an action may name in this release. A page elsewhere would need the
# proxy to grant its host for the task alone (DR-66): not built.
TEST_PAGE = "http://127.0.0.1:7463/form"
PAGES = (TEST_PAGE,)
LAPSE = dt.timedelta(minutes=10)       # an action card left alone this long lapses
REPORT_S = 5 * 60                      # an action handed out and not reported within this is `unknown`
MOST_FIELDS = 8
MOST_VALUE = 200
MOST_PRESS = 40
RUNS = ("handed", "done", "refused", "failed", "unknown", "lapsed")
OUTCOMES = ("done", "refused", "failed", "unknown")
# Why an action did not run, as the VM's agent, the door or this gateway says it: fixed words alone.
WHY = {
    "hash-differs": "the action it was handed differs from the one stored and shown on your card",
    "bad-action": "the action it was handed is not of the approved shape",
    "run-before": "this card was run once already",
    "not-recorded": "the action agent could not write the card down before acting, so it did not act",
    "door-not-recorded": ("the host side on this computer could not keep its record of the cards it passed on (its "
                          "window says why), so it did not pass this one to the VM"),
    "page-not-allowed": "the page is not the made-up test page",
    "page-silent": "the page did not answer",
    "form-not-found": "the page has no form with that button",
    "field-missing": "the form has no field of one of the names on the card",
    "form-elsewhere": "the form would send its answers to another address",
    "lapsed": "the card had lapsed",
    "lapse-too-far": "the action's lapse was further ahead than a card is given, so it was not trusted",
    "vm-silent": "the action agent in its VM did not answer",
    "bad-report": "the action agent's report was not of the expected shape",
    "no-door": "the host side could not reach the action agent's door",
    "not-approved": "the action that reached the action agent did not carry your page's signature of your approval",
    "no-approval-key": "the action agent has no key to check your page's approval with",
}
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")
_CARD = re.compile(r"^c-[A-Za-z0-9_-]{16,40}$")
_AT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_SIGNATURE = re.compile(r"^[0-9a-f]{128}$")
_DOMAIN = re.compile(r"^[a-z][a-z0-9_-]{0,19}$")
MOST_ASKED = 200                     # the user's message shown on the card, at most

# Code points that show as nothing, or as something else, refused in a value whatever this Python's
# Unicode version says of them: Unicode's Default_Ignorable_Code_Point (DerivedCoreProperties.txt),
# then blank look-alikes (the braille blank, the object replacement character, the null notehead). The VM's agent
# carries the same table (action_agent/vm/act.py; a test holds them equal).
UNSEEN = ((0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
          (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164),
          (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
          (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
          (0x2800, 0x2800), (0xFFFC, 0xFFFC), (0x1D159, 0x1D159))
# General categories refused: controls, format characters, surrogates, private use, unassigned,
# line and paragraph separators, and the marks that combine with the character before them.
UNSHOWN_CATEGORIES = frozenset(("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Mn", "Me"))
RIGHT_TO_LEFT = frozenset(("R", "AL"))


class ActionRefused(ValueError):
    """A proposal that is not an action this gate takes (the reason in fixed words)."""


def canonical(action: dict) -> bytes:
    """The action's one byte form: JSON, keys sorted, no spaces, every character outside ASCII
    escaped. The VM's agent computes the same (action_agent/vm/act.py; a test holds them equal)."""
    return json.dumps(action, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def digest(action: dict) -> str:
    return hashlib.sha256(canonical(action)).hexdigest()


def _shown(ch: str) -> bool:
    """Whether a character shows as itself (the rule in this module's docstring)."""
    point = ord(ch)
    if any(low <= point <= high for low, high in UNSEEN):
        return False
    category = unicodedata.category(ch)
    if category in UNSHOWN_CATEGORIES or (category == "Zs" and ch != " "):
        return False
    return unicodedata.bidirectional(ch) not in RIGHT_TO_LEFT


def _plain_text(value, most: int) -> bool:
    """One line of text, NFC, every character shown as itself (`_shown`), with no space at either
    end: so nothing on the card can read differently from what is typed."""
    if not (isinstance(value, str) and 0 < len(value) <= most and value.isprintable() and value == value.strip()):
        return False
    return value.isascii() or (unicodedata.normalize("NFC", value) == value and all(map(_shown, value)))


def nfc(value):
    """A value as it is hashed and shown: NFC (a string; anything else as it is, for the checks to refuse)."""
    return unicodedata.normalize("NFC", value) if isinstance(value, str) else value


def checked_fields(fields) -> list[dict]:
    """The fields as the model gave them ({name: value} or [{name, value}]), in order, or ActionRefused."""
    if isinstance(fields, dict):
        fields = [{"name": k, "value": v} for k, v in fields.items()]
    if not isinstance(fields, list) or not 0 < len(fields) <= MOST_FIELDS:
        raise ActionRefused(f"an action fills in 1 to {MOST_FIELDS} fields")
    out, seen = [], set()
    for item in fields:
        if not isinstance(item, dict) or set(item) != {"name", "value"}:
            raise ActionRefused("each field is a name and a value")
        name, value = item["name"], nfc(item["value"])
        if not isinstance(name, str) or not _NAME.fullmatch(name) or name in seen:
            raise ActionRefused("each field's name is a lowercase word (a-z, 0-9, _), once")
        if not _plain_text(value, MOST_VALUE):
            raise ActionRefused(f"each value is one line of up to {MOST_VALUE} characters that show as they are "
                                "(nothing invisible or combining, and no right-to-left text yet)")
        seen.add(name)
        out.append({"name": name, "value": value})
    return out


def shape_problem(action) -> str | None:
    """Why `action` is not an action of this gate's one shape (fixed words), or None."""
    keys = {"format", "card", "kind", "page", "fields", "press", "lapses_at"}
    if not isinstance(action, dict) or set(action) != keys:
        return "bad-action"
    if action["format"] != FORMAT or action["kind"] != KIND:
        return "bad-action"
    if not (isinstance(action["card"], str) and _CARD.fullmatch(action["card"])):
        return "bad-action"
    if not (isinstance(action["lapses_at"], str) and _AT.fullmatch(action["lapses_at"])):
        return "bad-action"
    if not _plain_text(action["press"], MOST_PRESS):
        return "bad-action"
    try:
        if checked_fields(action["fields"]) != action["fields"]:
            return "bad-action"
    except ActionRefused:
        return "bad-action"
    if action["page"] not in PAGES:
        return "page-not-allowed"
    return None


def stamp(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def lapse_of(action: dict) -> dt.datetime:
    return dt.datetime.strptime(action["lapses_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)


def provenance(asked, turn_at: dt.datetime | None, reads) -> dict:
    """Where a proposal came from, as its card shows it: the assistant in the chat, the turn's time,
    the user's message that started it (its first MOST_ASKED characters) and the domains read in it."""
    domains = []
    for read in reads or ():
        domain = read.get("domain") if isinstance(read, dict) else None
        if isinstance(domain, str) and _DOMAIN.fullmatch(domain) and domain not in domains:
            domains.append(domain)
    asked = asked[:MOST_ASKED] if isinstance(asked, str) and asked.strip() else None
    return {"via": "chat", "turn_at": stamp(turn_at) if turn_at else None, "asked": asked, "reads": domains}


def propose(conn, *, caller: str, fields, press, page, now: dt.datetime, log, lapse: dt.timedelta = LAPSE,
            origin: dict | None = None) -> str:
    """An action card for a proposal, the action written down whole and hashed, in one transaction
    with its log entry; the card's id. ActionRefused (nothing written) when it is not of the shape.
    `origin`: its provenance (above), shown on the card beside the action, never hashed."""
    page = TEST_PAGE if page in (None, "") else page
    if page not in PAGES:
        raise ActionRefused("the one page an action may name is the made-up test page")
    press = "Send" if press in (None, "") else nfc(press)
    if not _plain_text(press, MOST_PRESS):
        raise ActionRefused(f"the button is named in one line of up to {MOST_PRESS} characters that show as they are")
    fields = checked_fields(fields)
    card = "c-" + secrets.token_urlsafe(16)      # as every card's id (cards.new_id)
    lapses_at = now + lapse
    action = {"format": FORMAT, "card": card, "kind": KIND, "page": page, "fields": fields, "press": press,
              "lapses_at": stamp(lapses_at)}
    assert shape_problem(action) is None
    text, hashed = canonical(action).decode("ascii"), digest(action)
    with conn.transaction():
        conn.execute("insert into gateway.cards (card_id, kind, caller_id, shown, created_at, lapses_at) "
                     "values (%s, 'action', %s, %s, %s, %s)",
                     (card, caller, json.dumps({"kind": KIND}), now, lapse_of(action)))
        conn.execute("insert into gateway.actions (card_id, action, hash, lapses_at, fields, provenance) "
                     "values (%s, %s, %s, %s, %s, %s)",
                     (card, text, hashed, lapse_of(action), [f["name"] for f in fields],
                      json.dumps(origin or provenance(None, None, ()), ensure_ascii=False)))
        log(conn, _entry(now, caller, "proposed", {"card": card, "page": page,
                                                   "fields": [f["name"] for f in fields]}))
    return card


def _entry(now, caller, status, crossed) -> dict:
    return {"at": now, "caller_id": caller, "contract": None, "session_id": None, "tool": "action", "domain": None,
            "purpose": None, "question": None, "status": status, "reason": None, "rule": None, "level": None,
            "ticket_id": None, "crossed": crossed}


def wiped(names) -> dict:
    """An action whose values were wiped: its field names alone (report_words words it so)."""
    return {"page": None, "press": None, "lapses_at": None, "fields": [{"name": n, "value": None} for n in names or ()]}


def view(text: str | None, hashed: str | None, run: str | None, report, names=None, origin=None,
         wiped_at=None) -> dict:
    """What an action card shows of its action (cards._view): the action as stored (and its canonical
    text, from which the page's server computes the hash itself before it shows or signs it), its
    hash, where it came from, and once it ran, the report worded here. Once wiped: the field names
    and the outcome alone."""
    report = report if isinstance(report, dict) or report is None else json.loads(report)
    origin = origin if isinstance(origin, dict) or origin is None else json.loads(origin)
    out = {"hash": hashed, "run": run, "report": (report or {}).get("lines"), "text": text,
           "provenance": origin, "action_wiped": wiped_at is not None}
    if text is None:
        return {**out, "action": wiped(names) if wiped_at is not None else None}
    action = json.loads(text)
    return {**out, "action": {"page": action["page"], "fields": action["fields"], "press": action["press"],
                              "lapses_at": action["lapses_at"]}}


def claim(conn, now: dt.datetime, log) -> dict | None:
    """The next approved action, handed out once: {"card", "action", "hash", "approval"} (the page's
    signature, which the door and the VM check; this gateway carries it and cannot make one), or None.
    An approved action past its own lapse is marked lapsed, one whose stored text no longer gives its
    hash is refused; neither is ever handed out."""
    while True:
        with conn.transaction():
            row = conn.execute(
                "select a.card_id, a.action, a.hash, c.caller_id, a.approval from gateway.actions a join gateway.cards c "
                "on c.card_id = a.card_id where c.kind = 'action' and c.state = 'approved' and a.run is null "
                "order by c.answered_at, a.card_id limit 1 for update of a skip locked").fetchone()
            if row is None:
                return None
            card, text, hashed, caller, approval = row
            try:
                action = json.loads(text)
                whole = shape_problem(action) is None and action["card"] == card and digest(action) == hashed
            except (ValueError, TypeError, KeyError):
                whole = False
            if not whole:
                _close(conn, card, "refused", "hash-differs", None, now, log, caller)
                continue
            if lapse_of(action) <= now:
                _close(conn, card, "lapsed", "lapsed", action, now, log, caller)
                continue
            conn.execute("update gateway.actions set run = 'handed', handed_at = %s where card_id = %s and run is null",
                         (now, card))
            log(conn, _entry(now, caller, "handed", {"card": card}))
            return {"card": card, "action": action, "hash": hashed, "approval": approval}


def give_back(conn, card: str, now: dt.datetime, log) -> None:
    """An action handed to an act-link process that was gone before the action could be written to it:
    not handed after all (logged), so the next claim hands it out."""
    with conn.transaction():
        row = conn.execute("update gateway.actions a set run = null, handed_at = null from gateway.cards c "
                           "where a.card_id = %s and a.run = 'handed' and c.card_id = a.card_id returning c.caller_id",
                           (card,)).fetchone()
        if row is not None:
            log(conn, _entry(now, row[0], "given-back", {"card": card}))


def _close(conn, card, run, why, action, now, log, caller, status=None, sent=None) -> list[str]:
    lines = report_words(action, run if run in OUTCOMES else "refused", why, status)
    conn.execute("update gateway.actions set run = %s, reported_at = %s, report = %s where card_id = %s",
                 (run, now, json.dumps({"outcome": run, "why": why, "status": status, "lines": lines}), card))
    # The log keeps the outcome and the field names, never a value (the report's lines hold them).
    names = [f["name"] for f in action["fields"]] if isinstance(action, dict) else None
    log(conn, _entry(now, caller, run, {"card": card, "why": why, "status": status, "fields": names}))
    return lines


def checked_report(message, card: str, hashed: str, action: dict) -> tuple[str, str | None, int | None]:
    """The host side's report, of its one shape: (outcome, why, status); ValueError otherwise. A
    `done` carries the page's status code and the names of the fields sent, which must be the card's."""
    if not isinstance(message, dict) or not {"card", "hash", "outcome"} <= set(message) <= \
            {"card", "hash", "outcome", "why", "status", "sent"}:
        raise ValueError("bad-report")
    if message["card"] != card or message["hash"] != hashed or message["outcome"] not in OUTCOMES:
        raise ValueError("bad-report")
    why, status = message.get("why"), message.get("status")
    if message["outcome"] == "done":
        names = [f["name"] for f in action["fields"]]
        if why is not None or not (isinstance(status, int) and not isinstance(status, bool) and 100 <= status <= 599) \
                or message.get("sent") != names:
            raise ValueError("bad-report")
    else:
        if why not in WHY or "sent" in message or status is not None:
            raise ValueError("bad-report")
    return message["outcome"], why, status


def report(conn, message, now: dt.datetime, log) -> list[str] | None:
    """The host side's report on a handed action: checked, worded here, stored once and logged;
    the report's lines, or None when it is not a report on an action handed out and waiting for one."""
    card = message.get("card") if isinstance(message, dict) else None
    if not (isinstance(card, str) and _CARD.fullmatch(card)):
        return None
    with conn.transaction():
        row = conn.execute("select a.action, a.hash, a.run, c.caller_id from gateway.actions a join gateway.cards c "
                           "on c.card_id = a.card_id where a.card_id = %s for update of a", (card,)).fetchone()
        if row is None or row[2] != "handed":
            return None
        text, hashed, _, caller = row
        action = json.loads(text)
        try:
            outcome, why, status = checked_report(message, card, hashed, action)
        except ValueError:
            outcome, why, status = "unknown", "bad-report", None
        return _close(conn, card, outcome, why, action, now, log, caller, status)


def report_words(action: dict | None, outcome: str, why: str | None, status: int | None = None) -> list[str]:
    """The report, in fixed words and the card's own values alone."""
    if outcome == "done" and action is not None:
        if action["page"] is None:              # wiped: the field names alone stay
            lines = ["Done: the action agent opened the made-up test page in its VM and filled in the form."]
            lines += [f"Typed into {f['name']} (the value is wiped)." for f in action["fields"]]
            lines.append("Pressed the card's button.")
        else:
            lines = [f"Done: the action agent opened {action['page']} in its VM and filled in the form."]
            lines += [f"Typed into {f['name']}: “{f['value']}”" for f in action["fields"]]
            lines.append(f"Pressed “{action['press']}”.")
        if 200 <= status < 300:
            lines.append(f"The page took it (HTTP {status}).")
        elif 300 <= status < 400:
            lines.append(f"The page sent it on elsewhere, which was not followed (HTTP {status}).")
        else:
            lines.append(f"The page refused it (HTTP {status}).")
        return lines
    if outcome == "unknown" and why == "not-approved":
        return [f"Not run: {WHY[why]}, so it was refused and written in the door's log. Something between your page "
                "and the action agent carried what you did not approve: whether anything else ran is not known. "
                "It is not run again."]
    if outcome == "unknown":
        return [f"No clear report came back ({WHY.get(why, 'no answer')}): whether the action ran is not known. "
                "It is not run again."]
    if outcome == "lapsed" or why == "lapsed":
        return ["Not done: the card lapsed before the action agent took it. Nothing was typed."]
    return [f"Not done: {WHY.get(why, 'it was refused')}. Nothing was typed."]


def sweep(conn, now: dt.datetime, log, wipe_after: dt.timedelta = dt.timedelta(hours=1)) -> None:
    """Actions whose card lapsed unanswered, approved ones past their own lapse and never handed out,
    and handed ones with no report within REPORT_S: closed for good, each logged. Then the values of
    every action closed (reported, or declined) at least `wipe_after` ago (the gateway's lapse, as a
    ticket's detail, PDA-33, PDA-36): its text, provenance, hash and signature go, and its report
    is worded again from the field names alone; the card, the field names and the outcome stay."""
    rows = conn.execute(
        "select a.card_id, a.action, a.run, c.caller_id from gateway.actions a join gateway.cards c "
        "on c.card_id = a.card_id where a.action is not null and ((a.run is null and a.lapses_at <= %s "
        "and c.state in ('lapsed', 'approved', 'waiting')) or (a.run = 'handed' and a.handed_at <= %s)) "
        "for update of a skip locked",
        (now, now - dt.timedelta(seconds=REPORT_S))).fetchall()
    for card, text, run, caller in rows:
        action = json.loads(text)
        if run == "handed":
            _close(conn, card, "unknown", "vm-silent", action, now, log, caller)
        else:
            _close(conn, card, "lapsed", "lapsed", action, now, log, caller)
    due = now - wipe_after
    rows = conn.execute(
        "select a.card_id, a.fields, a.report from gateway.actions a join gateway.cards c on c.card_id = a.card_id "
        "where a.wiped_at is null and ((a.run is not null and a.run <> 'handed' and a.reported_at <= %s) "
        "or (a.run is null and c.state = 'declined' and c.answered_at <= %s)) for update of a skip locked",
        (due, due)).fetchall()
    for card, names, kept in rows:
        kept = kept if isinstance(kept, dict) or kept is None else json.loads(kept)
        report = None
        if kept:
            outcome = kept.get("outcome") if kept.get("outcome") in OUTCOMES else "refused"
            report = {**kept, "lines": report_words(wiped(names), outcome, kept.get("why"), kept.get("status"))}
        conn.execute("update gateway.actions set action = null, provenance = null, hash = null, approval = null, "
                     "wiped_at = %s, report = %s where card_id = %s",
                     (now, json.dumps(report) if report else None, card))


def signature_shaped(text) -> bool:
    """Whether `text` is of an approval's shape (128 hex digits); whether it is the page's signature
    is the door's and the VM's to check, with the page's public key."""
    return isinstance(text, str) and bool(_SIGNATURE.fullmatch(text))
