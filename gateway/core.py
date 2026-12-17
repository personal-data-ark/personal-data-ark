"""The gateway's tools: `get_details` (records under the levels), `get_answer` (a ticket's state,
and its detail once released), and `ask`, which answers `unavailable` in fixed words until stage G
gives it the assistant.

Every call, in this order: the caller's contract in force is read now (PDA-19); a caller unknown
or switched off is refused (PDA-6); over its budget, refused (PDA-10; `get_answer` counts against
none); without a purpose, refused before any data is read (PDA-20); an unknown domain or an
argument that cannot be read, refused (PDA-15, `bad-request`). Then the records are read and laid
out by code at the lower of the level asked and the level allowed (PDA-12), on a fork of the
session's placeholders. Beyond the level: with beyond `never`, the answer is `partial`,
`beyond-never`, no ticket (PDA-17); with `ask`, `partial`, `beyond-ask`, and a ticket (PDA-18): in
the ticket is written to `gateway.tickets` holding only what was held back (each contact detail
with the placeholder the caller was shown for it; or, for a level beyond, the fields the level
asked adds to each record of the page, keyed by record), waiting, lapsing in an hour, and its
approval card is raised beside it (gateway/cards.py, PDA-37). A level ticket from summary holds
its records laid out with marks, not placeholders: the caller was shown none of those people,
so none enters the session's map until the detail is released (`layouts.release`, PDA-26,
PDA-27). Where nothing was held back, no ticket is stored and the answer is `ok`. Every call
first lapses the tickets past their hour (a released one an hour after its release, if not
collected) and wipes the detail of every ticket lapsed, collected or declined (PDA-33, PDA-36);
`serve` also runs that sweep every minute.

`get_answer` (contract §8): a ticket of another caller, or none, is `unknown` (PDA-34); waiting,
`waiting` (PDA-30); declined, `declined` (PDA-32); lapsed, `lapsed` (PDA-33); released by the
user's card, `released` with the detail, once, under a row lock, and the detail wiped in the same
transaction, so every later call is `collected` (PDA-31, PDA-36). A level ticket's people and
places become placeholders of the caller's session at that moment (`layouts.release`); a contact
ticket's detail names the placeholders the caller was shown with the ticket. Collecting counts
against no budget and needs no purpose; every collection is logged (PDA-41).

`person` selects only what the caller was shown: refused (`bad-request`, before anything is read
and before the placeholder is looked up, so the refusal is the same whether it exists or not)
where the domain is at summary for the caller; at basics, matched on what the basics line shows,
never on notes or descriptions (PDA-27). A caller unknown or switched off is refused before any
session is made for it.

The log entry is written in the same transaction as any ticket, and committed before the answer
is returned; if that fails, nothing goes out but `status: unavailable` (PDA-40, P8), and the
session keeps none of the placeholders the answer would have given. Refusals are logged too
(PDA-42). Nothing here writes outside the gateway's own tables.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import re
import secrets
import threading
from dataclasses import dataclass, field
from typing import Callable
from zoneinfo import ZoneInfo

from gateway import DOMAINS, READ_LEVELS, ask, cards, outside, rank, records, rules, words
from gateway.layouts import beyond as held_beyond, lay, release
from gateway.periods import BadPeriod, parse as parse_period
from gateway.placeholders import Session, Sessions
from gateway.scrub import Own, Scrubber

PURPOSE_MAX = 2000
QUESTION_MAX = 2000
LAPSE = dt.timedelta(hours=1)          # an unanswered card lapses after an hour (PDA-33)
# What the log keeps for a contact detail released through a ticket, in its value's place (DR-77);
# and what stands for a full-level entry's text once the hour has passed (store/schema/50_gateway.sql).
RELEASED_VALUE = "[released: the value is not kept]"
LOG_TEXT_WIPED = "[full-level text wiped an hour after it crossed (DR-77)]"
BUDGET_TOOLS = ("ask", "get_details")  # get_answer counts against no budget
EPOCH = dt.datetime(2000, 1, 3, tzinfo=dt.timezone.utc)  # a Monday: budget periods are counted from it
ARGUMENTS = {"get_details": {"domain", "purpose", "level", "period", "person", "page"},
             "ask": {"question", "purpose"}, "get_answer": {"ticket"}}
PLACEHOLDER = re.compile(r"\b(?:Person|Place|Organisation) [A-Z]{1,3}\b")
DOMAIN_TITLE = {"mail": "Mail", "calendar": "Calendar", "errands": "Errands"}
# Through the connector, the log takes this many entries a minute per caller of answers that carry
# nothing (refusals, and get_answer's with no detail); the rest of that minute are counted into one
# entry, written once the minute is over (security review; as the connector's sign-in refusals).
QUIET_PER_MINUTE = 20
NOTHING_GIVEN = ("refused", "unknown", "waiting", "collected", "declined", "lapsed")


class Folds:
    """Per caller and minute: the first QUIET_PER_MINUTE answers through the connector that carry
    nothing get an entry each; the rest are counted, and written as one entry once the minute is
    over (by the next such answer of any caller, or the connector listener's timer)."""

    def __init__(self, most: int = QUIET_PER_MINUTE):
        self.most, self._lock, self._minutes = most, threading.Lock(), {}   # caller -> [minute, written, more]

    def _finished(self, minute) -> list[tuple]:
        done = []
        for caller, (at, _written, more) in list(self._minutes.items()):
            if at != minute:
                if more:
                    done.append((caller, at, more))
                del self._minutes[caller]
        return done

    def slot(self, caller: str, now) -> tuple[bool, list[tuple]]:
        """Whether this answer gets its own entry, and the finished minutes' counts to write
        (caller, minute, how many)."""
        minute = now.replace(second=0, microsecond=0)
        with self._lock:
            done = self._finished(minute)
            found = self._minutes.setdefault(caller, [minute, 0, 0])
            if found[1] < self.most:
                found[1] += 1
                return True, done
            found[2] += 1
            return False, done

    def finished(self, now) -> list[tuple]:
        with self._lock:
            return self._finished(now.replace(second=0, microsecond=0))


class Refusal(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class Result:
    text: str
    fields: dict
    # a read at full: the people it showed in clear (layouts.Laid.shown); kept inside, never sent
    shown: list = field(default_factory=list)
    # a read below full: the placeholders its structured fields gave (layouts.Laid.given); kept inside
    given: list = field(default_factory=list)
    # a read given (ok or partial): its figures, {title, person, lines, stated}: the summary's lines for its records
    # (layouts.Laid.counts, GF6), which a worded answer's figures block shows (GF9, DR-264), and the numbers code
    # wrote into the page beyond them (layouts.Laid.stated): with the lines, the numbers the read gave an answer
    # (GF10, DR-266 amended); kept inside
    figures: dict | None = None
    # a read given: the period it read, None for every record (the errands' default); kept inside. The worded
    # path checks the dates its question names against it (gateway/asked.py, DR-383)
    period: object = None

    @property
    def status(self) -> str:
        return self.fields["status"]


def sweep(conn, now: dt.datetime, lapse: dt.timedelta = LAPSE) -> None:
    """Lapse every waiting ticket past its hour and every released one not collected within the
    hour after its release, and wipe the detail of every ticket lapsed, collected or declined
    (PDA-33, PDA-36); lapse waiting cards past their time too; and have the store wipe the text of
    every log entry at full older than the hour (DR-77: `gateway.wipe_log_text`, the one change the
    log takes, at the store's clock at the latest)."""
    conn.execute("update gateway.tickets set state = 'lapsed', detail = null "
                 "where state = 'waiting' and lapses_at <= %s", (now,))
    conn.execute("update gateway.tickets set state = 'lapsed', detail = null "
                 "where state = 'released' and coalesce(released_at + %s, lapses_at) <= %s", (lapse, now))
    conn.execute("update gateway.tickets set detail = null "
                 "where state in ('collected', 'declined', 'lapsed') and detail is not null")
    conn.execute("update gateway.cards set state = 'lapsed' "
                 "where state = 'waiting' and lapses_at is not null and lapses_at <= %s", (now,))
    conn.execute("select gateway.wipe_log_text(%s)", (now,))


def write_log(conn, entry: dict) -> None:
    """One crossing into gateway.log (append-only), inside the caller's transaction."""
    conn.execute(
        "insert into gateway.log (at, caller_id, contract, session_id, tool, domain, purpose, question, status, "
        "reason, rule, level, ticket_id, crossed) values (%(at)s, %(caller_id)s, %(contract)s, %(session_id)s, "
        "%(tool)s, %(domain)s, %(purpose)s, %(question)s, %(status)s, %(reason)s, %(rule)s, %(level)s, "
        "%(ticket_id)s, %(crossed)s)",
        {**entry, "crossed": json.dumps(entry.get("crossed") or {}, ensure_ascii=False, default=str)})


@dataclass
class Config:
    connect: Callable                         # a new connection to the database this gateway serves
    today: dt.date                            # the reference date periods are counted from
    zone: ZoneInfo = field(default_factory=lambda: ZoneInfo("UTC"))
    clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc)
    log: Callable = write_log                 # tests replace it with one that fails (P8)
    named_organisations: dict = field(default_factory=dict)  # domain -> the label the user gave it
    # The user's own side is the sources' decision, carried by every record gold gives (G1, DR-241); this serves
    # only records made by hand without it (the tests' stand-ins). The served gateway leaves it empty.
    own: Own = field(default_factory=Own)
    lapse: dt.timedelta = LAPSE               # a card unanswered this long lapses (short in conformance mode)
    assistant: object | None = None           # the assistant's ask profile (assistant/client.py); None: ask unavailable
    chat: object | None = None                # its chat profile, for the user's page; None: no chat
    ask_wait: float = ask.ASK_WAIT            # seconds a question waits for the assistant to be free
    # mail bodies served at full: the demo's made-up mail alone (DR-390); an Ark of the user's own serves none until
    # bodies have a guard against prompt injection (the final security round, DR-398)
    bodies: bool = False


NOT_A_PLACEHOLDER = "[not a placeholder of this session]"


def _logged_arguments(arguments: dict, session: Session) -> dict:
    """A call's arguments as the log keeps them: the `person` selector only as a placeholder the session
    gave (a name or an address written there is never kept, DR-77); the rest shortened."""
    logged = {k: _short(v) for k, v in list(arguments.items())[:10]}
    if "person" in logged and logged["person"] is not None:
        person = arguments.get("person")
        logged["person"] = person.strip() if isinstance(person, str) and session.lookup(person) else NOT_A_PLACEHOLDER
    return logged


def _short(value, most: int = 200):
    if value is None or isinstance(value, (bool, int)):
        return value
    text = value if isinstance(value, str) else repr(value)
    return text[:most]


def window_line(window: tuple[dt.date, dt.date] | None, period) -> str | None:
    """The fixed line for a calendar period that reaches past gold's window (GF12), naming the window's dates;
    None when the period lies inside it, or before the sources' first build (no window yet)."""
    if window is None or period is None or (window[0] <= period.first and period.last <= window[1]):
        return None
    return words.CALENDAR_WINDOW.format(first=window[0].isoformat(), last=window[1].isoformat())


class Gateway:
    def __init__(self, config: Config, sessions: Sessions | None = None):
        self.config = config
        self.sessions = sessions or Sessions()
        # What the assistant may read while a question or a chat is open, and its profile closed
        # until Hermes says the run is over (ask.Leases): Hermes is asked through the profile's client.
        self.leases = ask.Leases(probes={"ask": lambda: ask.idle_of(self.config.assistant),
                                         "chat": lambda: ask.idle_of(self.config.chat)})
        # The connector (stage H): its enrolment window, in memory; whether this gateway serves its
        # listener (gateway/connector_api.py). Its switch is in the store (gateway/outside.py).
        self.window = outside.Window()
        self.connector_set_up = False
        self.connector_public_url = None   # its https address from the settings, or None (not on the internet)
        self.folds = Folds()
        # The key the log's placeholder map is hashed with (DR-77, round 2): made anew at each start and
        # held in memory alone, like the sessions it stands for, so an entry's map names no one once
        # this gateway has stopped.
        self._log_key = secrets.token_bytes(32)
        # The key records at the same moment are ordered by (DR-103, DR-115), made anew at each start.
        self._order_key = secrets.token_bytes(32)

    def log_ref(self, kind: str, key: str) -> str:
        """What the log keeps for a placeholder's key (an address, a place's street): its kind and a
        keyed hash of it, never the key itself (DR-77)."""
        digest = hmac.new(self._log_key, f"{kind}\0{key}".encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{kind} {digest[:32]}"

    def logged_placeholders(self, fork: Session, used) -> dict:
        """The placeholder map a log entry keeps: each placeholder the text holds, and its key's `log_ref`."""
        return {p: self.log_ref(*fork.lookup(p)) for p in used if fork.lookup(p)}

    def resolve_log_ref(self, caller: str, session_id: str, ref: str) -> tuple[str, str, str] | None:
        """What a logged placeholder stands for, while its session lives in this gateway: (placeholder,
        kind, key); once the session has gone (or the gateway restarted), None."""
        session = self.sessions.peek(caller, session_id)
        if session is None:
            return None
        for placeholder, (kind, key) in list(session.by_placeholder.items()):
            if hmac.compare_digest(self.log_ref(kind, key), ref):
                return placeholder, kind, key
        return None

    def log_quiet(self, conn, entry: dict, now) -> None:
        """An entry of an answer through the connector that carries nothing: written while its
        caller's share of this minute lasts (QUIET_PER_MINUTE), else counted; finished minutes'
        counts are written as one entry each."""
        own, done = self.folds.slot(entry.get("caller_id") or "?", now)
        self._write_folded(conn, done, now)
        if own:
            self.config.log(conn, entry)

    def flush_quiet(self, now) -> None:
        """Writes the finished minutes' counts (the connector listener's timer)."""
        done = self.folds.finished(now)
        if done:
            with self.config.connect() as conn:
                self._write_folded(conn, done, now)
                conn.commit()

    def _write_folded(self, conn, done: list[tuple], now) -> None:
        for caller, minute, count in done:
            self.config.log(conn, outside.entry(now, "refused", {"calls": "more", "count": int(count),
                                                                 "minute": minute.isoformat()}, caller=caller))

    # --- the one entry ---------------------------------------------------------------------------

    def sweep(self) -> None:
        """The lapse and wipe on its own (serve runs it every minute)."""
        from gateway import actions

        with self.config.connect() as conn:
            now = self.config.clock()
            sweep(conn, now, self.config.lapse)
            # stage K: lapsed and unreported actions closed; values wiped a lapse after they close
            actions.sweep(conn, now, self.config.log, self.config.lapse)
            conn.commit()

    def call(self, caller: str, session_id: str, tool: str, arguments: dict | None, *, via: str | None = None,
             door: str | None = None, after: dt.date | None = None) -> Result:
        """Answer one tool call of `caller` in its session. Never raises: a failure is `unavailable`.
        `via` marks the assistant's own reads while it answers this caller's question (`ask`) or
        the user's chat (`chat`): get_details alone, at the level allowed (assistant_api.py).
        `door` is "connector" for a call through the internet-facing connector (connector_api.py):
        refused `connector-off` while its switch is off (PDA-46; a spike close shuts new sign-ins
        alone, DR-41), and served to outside callers alone. `after`, with `via` alone: the one day the question
        the assistant is answering names, as code worked it out (gateway/asked.py): a calendar read that holds
        it gives its first event after that day (layouts.Lines.first_events, DR-386). A date, never a record's."""
        now = self.config.clock()
        arguments = arguments if isinstance(arguments, dict) else {}
        contract = None
        try:
            with self.config.connect() as conn:
                contract = rules.contract(conn, caller)
                # A caller unknown or switched off gets no session: it is refused on one thrown away.
                session = (self.sessions.get(caller, session_id) if contract is not None and contract.is_on
                           else Session())
                with session.guard:
                    result = self._answer(conn, contract, session, caller, session_id, tool, arguments, now, via,
                                          door, after if via else None)
            if isinstance(result, ask.Pending):   # the model works with no lock and no connection held
                return ask.complete(self, result, caller, session_id, session, contract)
            return result
        except Exception:  # noqa: BLE001 - the store or the log failed: nothing goes out (PDA-40)
            return Result(words.UNAVAILABLE + "\n" + words.footer(
                status="unavailable", now=now, contract=contract.name if contract else None),
                {"status": "unavailable", **({"contract": contract.name} if contract else {}),
                 "given_at": words.given_at(now), "data_as_of": words.given_at(now)})

    def _answer(self, conn, contract, session: Session, caller, session_id, tool, arguments, now, via=None,
                door=None, after=None):
        entry = {"at": now, "caller_id": caller, "contract": contract.name if contract else None,
                 "session_id": session_id, "tool": tool if tool in ARGUMENTS else "unknown",
                 "domain": None, "purpose": None, "question": None, "status": None, "reason": None, "rule": None,
                 "level": None, "ticket_id": None,
                 "crossed": {"arguments": _logged_arguments(arguments, session),
                             **({"via": via} if via else {}), **({"door": door} if door else {})}}
        try:
            sweep(conn, now, self.config.lapse)
            if door == "connector" and not outside.switched_on(conn):
                raise Refusal("connector-off")      # the kill switch, held here (PDA-46, PDA-55)
            if contract is None or not contract.is_on:
                raise Refusal("caller-off")
            # The assistant's own caller (DR-35) is read as by the chat alone, never at a door; a
            # door caller is never read as by the chat (an `assistant` from before the assistant).
            if via == "chat":
                admitted = caller == rules.ASSISTANT and contract.kind == "assistant"
            elif door == "connector":
                admitted = contract.kind == "outside"
            else:
                admitted = caller != rules.ASSISTANT and contract.kind != "assistant"
            if not admitted:
                raise Refusal("caller-off")
            if tool not in ARGUMENTS or (via and tool != "get_details"):
                raise Refusal("bad-request")
            if via:   # the assistant reads at the level allowed: never more, never a level of its asking
                arguments = {k: v for k, v in arguments.items() if k != "level"}
            purpose = arguments.get("purpose")
            entry["purpose"] = _short(purpose, PURPOSE_MAX) if isinstance(purpose, str) else None
            if tool in BUDGET_TOOLS and self._over_budget(conn, contract, now):
                raise Refusal("over-budget")
            if tool == "get_answer":
                return self._collect(conn, contract, session, arguments, entry, now)
            if purpose is None or (isinstance(purpose, str) and not purpose.strip()):
                raise Refusal("no-purpose")
            if not isinstance(purpose, str) or len(purpose) > PURPOSE_MAX or set(arguments) - ARGUMENTS[tool]:
                raise Refusal("bad-request")
            if tool == "ask":
                question = arguments.get("question")
                if not isinstance(question, str) or not question.strip() or len(question) > QUESTION_MAX:
                    raise Refusal("bad-request")
                entry["question"] = question
                if all(contract.levels[d][0] == "none" for d in DOMAINS):
                    # nothing the model could read: refused before it runs, as each read would be (PDA-62)
                    entry["rule"] = "every domain: none"
                    raise Refusal("no-access")
                if self.config.assistant is None:
                    return self._finish(conn, entry, session, None, words.ASK_UNAVAILABLE, "unavailable", contract,
                                        now)
                return ask.Pending(entry, question, purpose, now)
            return self._details(conn, contract, session, arguments, entry, now, after)
        except Refusal as refusal:
            entry.update(status="refused", reason=refusal.reason)
            text = words.REFUSED[refusal.reason]
            return self._finish(conn, entry, session, None, text, "refused", contract, now, reason=refusal.reason)

    # --- get_details ------------------------------------------------------------------------------

    def _details(self, conn, contract, session: Session, args: dict, entry: dict, now, after=None) -> Result:
        domain = args.get("domain")
        if not isinstance(domain, str) or domain.strip().lower() not in DOMAINS:
            raise Refusal("unknown-domain")
        domain = domain.strip().lower()
        entry["domain"] = domain
        allowed, beyond = contract.levels[domain]
        if allowed == "none":
            # nothing of this domain for this caller: refused in fixed words before anything is read or
            # checked, whatever beyond says (no count, no ticket, no card: PDA-62, DR-391)
            entry["rule"] = f"{domain}: none"
            raise Refusal("no-access")
        asked = args.get("level") or allowed
        if not isinstance(asked, str) or asked.strip().lower() not in READ_LEVELS:
            raise Refusal("bad-request")
        asked = asked.strip().lower()
        page = args.get("page")
        page = 1 if page is None else page
        if isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= 10_000:
            raise Refusal("bad-request")
        person = args.get("person")
        if person is not None and (not isinstance(person, str) or len(person) > 40):
            raise Refusal("bad-request")
        if person is not None and allowed == "summary":
            raise Refusal("bad-request")   # no one person's records where the caller sees counts alone
        period_arg = args.get("period")
        try:
            period = parse_period(period_arg, self.config.today) if (domain != "errands" or period_arg) else None
        except BadPeriod:
            raise Refusal("bad-request") from None
        given = asked if rank(asked) <= rank(allowed) else allowed
        entry.update(rule=f"{domain}: {allowed}, beyond {beyond}", level=given)

        zone = self.config.zone
        # a message's body only for a read given at full or asked there (a ticket's detail), never below (DR-390),
        # and only in the demo (DR-398)
        bodies = self.config.bodies and "full" in (given, asked)
        found = (records.mail(conn, period, zone, self._order_key, bodies=bodies) if domain == "mail" else
                 records.calendar(conn, period, zone, self._order_key) if domain == "calendar"
                 else records.errands(conn, period, self._order_key))
        directory = (records.directory(conn, self.config.named_organisations, self.config.own)
                     if (given != "summary" or person or rank(asked) > rank(given)) else None)
        if person is not None:
            target = session.lookup(person)
            # A placeholder means only what this caller was shown under it in this session (PDA-27),
            # matched on what the level shows (basics: never notes or descriptions).
            found = (records.involving(domain, found, target[1], directory, "full" if given == "full" else "basics")
                     if target and target[0] == "person" else [])
        fork = session.fork()
        scrubber = Scrubber(directory, fork) if directory else None
        # errands read for a period are those due in it: how many are overdue among every errand is counted
        # apart, so the figure a question about overdue errands means does not hang on the period read (DR-386).
        # A count, which a read of every errand gives this caller at any level; not for one person's records.
        late_in_all = (sum(1 for r in records.errands(conn, None, self._order_key) if records.overdue(r, self.config.today))
                       if domain == "errands" and period is not None and person is None else None)
        laid = lay(domain, given, found, page, period=period, zone=zone, today=self.config.today,
                   directory=directory, scrubber=scrubber, late_in_all=late_in_all,
                   after=after if isinstance(after, dt.date) else None)
        # gold holds the calendar for its window alone (GF12): a period reaching past it is answered for the part
        # inside, and says so in fixed words naming the window (the window's dates, never a record's)
        past = window_line(records.calendar_window(conn), period) if domain == "calendar" else None
        # how fresh the records are (GF8): the oldest last good run of the domain's sources; errands are live
        as_of = records.data_as_of(conn, domain, now)

        status, reason, ticket, detail = "ok", None, None, None
        beyond_level = rank(asked) > rank(given)
        held_contacts = given != "full" and bool(scrubber and scrubber.held)
        if beyond_level and beyond == "never":
            status, reason = "partial", "beyond-never"
        elif (beyond_level or held_contacts) and beyond == "ask":
            # Only what was held back, keyed by record, never the page again at a higher level
            # (PDA-25, PDA-35); no placeholder the caller was not shown is given for it.
            if beyond_level:
                items, refs = held_beyond(domain, given, asked, found, page, zone=zone, today=self.config.today,
                                          directory=directory, session=fork)
                held = {"kind": "level", "level": asked, "records": items, **({"refs": refs} if refs else {})}
            else:
                items = [dict(each) for each in scrubber.held]
                held = {"kind": "contacts", "contacts": items}
            held["data_as_of"] = as_of          # the release's footer says how fresh the held detail is (GF8)
            if items:
                status, reason = "partial", "beyond-ask"
                detail = json.dumps(held, ensure_ascii=False)
                ticket = "t-" + secrets.token_urlsafe(24)       # 192 random bits (PDA-36)

        note = None
        if reason == "beyond-never":
            note = words.BEYOND_NEVER.format(domain=domain)
        elif reason == "beyond-ask":
            note = words.BEYOND_ASK.format(domain=domain)
        text = self._text(domain, given, period, laid.lines, note, past, head=laid.head)
        used = sorted(set(PLACEHOLDER.findall(text)))
        entry.update(status=status, reason=reason, ticket_id=ticket)
        entry["crossed"].update(records=laid.records, total=laid.total, page=page, removed=laid.removed,
                                text=text, placeholders=self.logged_placeholders(fork, used))
        if ticket:
            lapses_at = now + self.config.lapse
            conn.execute("insert into gateway.tickets (ticket_id, caller_id, session_id, domain, detail, lapses_at) "
                         "values (%s, %s, %s, %s, %s, %s)",
                         (ticket, contract.caller, entry["session_id"], domain, detail, lapses_at))
            card = cards.raise_card(conn, ticket=ticket, caller=contract.caller, contract=contract.name,
                                    purpose=entry["purpose"], domain=domain, given=given,
                                    asked=asked if beyond_level else "full", held=json.loads(detail)["kind"],
                                    now=now, lapses_at=lapses_at)
            entry["crossed"]["card"] = card
        result = self._finish(conn, entry, session, fork, text, status, contract, now, reason=reason, level=given,
                              ticket=ticket, data_as_of=as_of)
        if given == "full":
            result.shown = list(laid.shown)
        else:
            result.given = list(laid.given)
        result.figures = {"title": f"{DOMAIN_TITLE[domain]}, {period.label if period else 'every errand'}",
                          "person": person is not None, "lines": list(laid.counts), "stated": list(laid.stated),
                          # what the read's level adds to the counts (layouts.Laid.detail, DR-383): people as that
                          # level shows them, so the figures block gives them only where it may (ask.figures_block)
                          "detail": list(laid.detail), "level": given,
                          # a full mail read's "wrote most" as basics lays it, its senders as marks: given by a
                          # worded answer held to placeholders, with that answer's own (ask.distinct_figures, DR-386)
                          **({"placed": dict(laid.placed)} if laid.placed and person is None else {})}
        result.period = period
        return result

    # --- get_answer -------------------------------------------------------------------------------

    def _collect(self, conn, contract, session: Session, args: dict, entry: dict, now) -> Result:
        ticket = args.get("ticket")
        if not isinstance(ticket, str) or not 1 <= len(ticket) <= 64 or set(args) - ARGUMENTS["get_answer"]:
            raise Refusal("bad-request")
        entry["crossed"]["arguments"] = {"ticket": ticket}
        row = conn.execute("select state, detail, domain from gateway.tickets where ticket_id = %s and caller_id = %s "
                           "for update", (ticket, contract.caller)).fetchone()
        if row is None:  # a made-up ticket and another caller's are the same (PDA-34)
            return self._finish(conn, entry, session, None, words.TICKET["unknown"], "unknown", contract, now)
        state, detail, domain = row
        entry["ticket_id"], entry["domain"] = ticket, domain
        if contract.levels[domain][0] == "none":
            # the domain was lowered to none since the ticket was issued: nothing of it is given, released or not,
            # whatever the ticket's state (DR-391); the same words as a read of it
            entry["rule"] = f"{domain}: none"
            raise Refusal("no-access")
        if state != "released" or detail is None:
            shown = "collected" if state == "released" else state
            return self._finish(conn, entry, session, None, words.TICKET[shown], shown, contract, now)
        held = json.loads(detail)
        fork = session.fork()
        out = release(held, fork)
        level = held.get("level") if held.get("kind") == "level" else "full"
        lines, kept = [], []
        items = out.get("contacts") or out.get("records") or []
        # a fixed word a record holds more than once is told apart within that record alone (DR-100)
        names = cards.contact_names([i for i in items if "placeholder" in i])
        named = iter(names)
        for item in items:
            if "placeholder" in item:
                name = next(named)
                text = f"{name}: {item['value']}"
                # the log keeps that it crossed, to whom and under which placeholder, never the value (DR-77)
                kept.append(f"{item.get('record')}. {name}: {RELEASED_VALUE}")
            elif "line" in item:
                text = item["line"]
            else:
                text = " - ".join(f"{k}: {v}" for k, v in item.get("fields", {}).items())
            lines.append(f"{item.get('record')}. {text}")
            if "placeholder" not in item:
                kept.append(lines[-1])
        head = f"{DOMAIN_TITLE[domain]}, released at {level}. {words.QUOTED}"
        text = "\n".join([head, words.BEGIN, *lines, words.END, words.RELEASED])
        logged = "\n".join([head, words.BEGIN, *kept, words.END, words.RELEASED])
        conn.execute("update gateway.tickets set state = 'collected', collected_at = %s, detail = null "
                     "where ticket_id = %s", (now, ticket))
        used = sorted(set(PLACEHOLDER.findall(text)))
        entry["level"] = level
        entry["crossed"].update(text=logged, records=len(lines),
                                placeholders=self.logged_placeholders(fork, used))
        # as fresh as when it was held (GF8); a ticket held before G2 carries no time: not known
        return self._finish(conn, entry, session, fork, text, "released", contract, now, level=level,
                            data_as_of=held.get("data_as_of") or records.NOT_KNOWN)

    def _text(self, domain: str, level: str, period, lines: list[str], note: str | None,
              window: str | None = None, head: list[str] = ()) -> str:
        """A result's text. At basics and full the records begin with `head`, the summary's lines for the same
        records and, for mail at full, the terms line (GF6: `layouts.lay`), then the page's records."""
        label = period.label if period else "every errand"
        out = [f"{DOMAIN_TITLE[domain]}, {label}, at {level}. {words.QUOTED}", words.BEGIN,
               *head, *(lines or [words.NO_RECORDS]), words.END]
        if window:
            out.append(window)
        if note:
            out.append(note)
        return "\n".join(out)

    # --- budgets, the log -------------------------------------------------------------------------

    def _over_budget(self, conn, contract, now: dt.datetime) -> bool:
        period = contract.budget_period
        start = EPOCH + ((now - EPOCH) // period) * period
        used = conn.execute(
            "select count(*) from gateway.log where caller_id = %s and at >= %s and tool = any(%s) "
            "and coalesce(reason, '') <> 'over-budget' and coalesce(crossed->>'via', '') <> 'ask'",
            (contract.caller, start, list(BUDGET_TOOLS))).fetchone()[0]
        return used >= contract.budget_requests

    def _finish(self, conn, entry, session: Session, fork: Session | None, text: str, status: str, contract, now,
                *, reason=None, level=None, ticket=None, data_as_of: str | None = None) -> Result:
        """Log the crossing, commit, and return the text with its footer. `data_as_of` (GF8): how fresh the records
        given are; a result that gives none (a refusal, a ticket's state) is as of the time it is given."""
        entry["status"] = status
        name = contract.name if contract else None
        as_of = data_as_of or words.given_at(now)
        full = text + "\n" + words.footer(status=status, now=now, reason=reason, contract=name, level=level,
                                          ticket=ticket, data_as_of=as_of)
        if (entry.get("crossed") or {}).get("door") == "connector" and status in NOTHING_GIVEN:
            self.log_quiet(conn, entry, now)   # nothing crossed: a caller's flood of these is counted
        else:
            self.config.log(conn, entry)
        conn.commit()                       # the log entry (and any ticket) is in before the answer leaves
        if fork is not None:
            session.keep(fork)
        fields = {"status": status, **({"reason": reason} if reason else {}), **({"contract": name} if name else {}),
                  **({"level": level} if level else {}), **({"ticket": ticket} if ticket else {}),
                  "given_at": words.given_at(now), "data_as_of": as_of}
        return Result(full, fields)
