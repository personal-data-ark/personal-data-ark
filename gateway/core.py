"""The gateway's tools: `get_details` (records under the levels), and `ask` and `get_answer`, which
answer `unavailable` in fixed words until stage G gives `ask` the assistant and stage F gives
`get_answer` its tickets.

Every call, in this order: the caller's contract in force is read now (PDA-19); a caller unknown
or switched off is refused (PDA-6); over its budget, refused (PDA-10; `get_answer` counts against
none); without a purpose, refused before any data is read (PDA-20); an unknown domain or an
argument that cannot be read, refused (PDA-15, `bad-request`). Then the records are read and laid
out by code at the lower of the level asked and the level allowed (PDA-12), on a fork of the
session's placeholders. Beyond the level: with beyond `never`, the answer is `partial`,
`beyond-never`, no ticket (PDA-17); with `ask`, `partial`, `beyond-ask`, and a ticket (PDA-18): in
stage E the ticket is written to `gateway.tickets` holding only what was held back (each contact
detail with the placeholder the caller was shown for it; or, for a level beyond, the fields the
level asked adds to each record of the page, keyed by record), waiting, lapsing in an hour, and
no card yet; stage F raises its card and serves `get_answer`. A level ticket from summary holds
its records laid out with marks, not placeholders: the caller was shown none of those people,
so none enters the session's map until the detail is released (`layouts.release`, PDA-26,
PDA-27). Where nothing was held back, no ticket is stored and the answer is `ok`. Every call
first lapses the tickets past their hour (a released one an hour after its release, if not
collected) and wipes the detail of every ticket lapsed, collected or declined (PDA-33, PDA-36);
`serve` also runs that sweep every minute.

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
import json
import re
import secrets
from dataclasses import dataclass, field
from typing import Callable
from zoneinfo import ZoneInfo

from gateway import DOMAINS, LEVELS, rank, records, rules, words
from gateway.layouts import beyond as held_beyond, lay
from gateway.periods import BadPeriod, parse as parse_period
from gateway.placeholders import Session, Sessions
from gateway.scrub import Scrubber

PURPOSE_MAX = 2000
QUESTION_MAX = 2000
LAPSE = dt.timedelta(hours=1)          # an unanswered card lapses after an hour (PDA-33)
BUDGET_TOOLS = ("ask", "get_details")  # get_answer counts against no budget
EPOCH = dt.datetime(2000, 1, 3, tzinfo=dt.timezone.utc)  # a Monday: budget periods are counted from it
ARGUMENTS = {"get_details": {"domain", "purpose", "level", "period", "person", "page"},
             "ask": {"question", "purpose"}, "get_answer": {"ticket"}}
PLACEHOLDER = re.compile(r"\b(?:Person|Place|Organisation) [A-Z]{1,3}\b")
DOMAIN_TITLE = {"mail": "Mail", "calendar": "Calendar", "errands": "Errands"}


class Refusal(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class Result:
    text: str
    fields: dict

    @property
    def status(self) -> str:
        return self.fields["status"]


def sweep(conn, now: dt.datetime) -> None:
    """Lapse every waiting ticket past its hour and every released one not collected within the
    hour after its release, and wipe the detail of every ticket lapsed, collected or declined
    (PDA-33, PDA-36); lapse waiting cards past their time too."""
    conn.execute("update gateway.tickets set state = 'lapsed', detail = null "
                 "where state = 'waiting' and lapses_at <= %s", (now,))
    conn.execute("update gateway.tickets set state = 'lapsed', detail = null "
                 "where state = 'released' and coalesce(released_at + %s, lapses_at) <= %s", (LAPSE, now))
    conn.execute("update gateway.tickets set detail = null "
                 "where state in ('collected', 'declined', 'lapsed') and detail is not null")
    conn.execute("update gateway.cards set state = 'lapsed' "
                 "where state = 'waiting' and lapses_at is not null and lapses_at <= %s", (now,))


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


def _short(value, most: int = 200):
    if value is None or isinstance(value, (bool, int)):
        return value
    text = value if isinstance(value, str) else repr(value)
    return text[:most]


class Gateway:
    def __init__(self, config: Config, sessions: Sessions | None = None):
        self.config = config
        self.sessions = sessions or Sessions()

    # --- the one entry ---------------------------------------------------------------------------

    def sweep(self) -> None:
        """The lapse and wipe on its own (serve runs it every minute)."""
        with self.config.connect() as conn:
            sweep(conn, self.config.clock())
            conn.commit()

    def call(self, caller: str, session_id: str, tool: str, arguments: dict | None) -> Result:
        """Answer one tool call of `caller` in its session. Never raises: a failure is `unavailable`."""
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
                    return self._answer(conn, contract, session, caller, session_id, tool, arguments, now)
        except Exception:  # noqa: BLE001 - the store or the log failed: nothing goes out (PDA-40)
            return Result(words.UNAVAILABLE + "\n" + words.footer(
                status="unavailable", now=now, contract=contract.name if contract else None),
                {"status": "unavailable", **({"contract": contract.name} if contract else {}),
                 "given_at": words.given_at(now)})

    def _answer(self, conn, contract, session: Session, caller, session_id, tool, arguments, now) -> Result:
        entry = {"at": now, "caller_id": caller, "contract": contract.name if contract else None,
                 "session_id": session_id, "tool": tool if tool in ARGUMENTS else "unknown",
                 "domain": None, "purpose": None, "question": None, "status": None, "reason": None, "rule": None,
                 "level": None, "ticket_id": None,
                 "crossed": {"arguments": {k: _short(v) for k, v in list(arguments.items())[:10]}}}
        try:
            sweep(conn, now)
            if contract is None or not contract.is_on:
                raise Refusal("caller-off")
            if tool not in ARGUMENTS:
                raise Refusal("bad-request")
            purpose = arguments.get("purpose")
            entry["purpose"] = _short(purpose, PURPOSE_MAX) if isinstance(purpose, str) else None
            if tool in BUDGET_TOOLS and self._over_budget(conn, contract, now):
                raise Refusal("over-budget")
            if tool == "get_answer":
                return self._finish(conn, entry, session, None, words.ANSWER_UNAVAILABLE, "unavailable", contract, now)
            if purpose is None or (isinstance(purpose, str) and not purpose.strip()):
                raise Refusal("no-purpose")
            if not isinstance(purpose, str) or len(purpose) > PURPOSE_MAX or set(arguments) - ARGUMENTS[tool]:
                raise Refusal("bad-request")
            if tool == "ask":
                question = arguments.get("question")
                if not isinstance(question, str) or not question.strip() or len(question) > QUESTION_MAX:
                    raise Refusal("bad-request")
                entry["question"] = question
                return self._finish(conn, entry, session, None, words.ASK_UNAVAILABLE, "unavailable", contract, now)
            return self._details(conn, contract, session, arguments, entry, now)
        except Refusal as refusal:
            entry.update(status="refused", reason=refusal.reason)
            text = words.REFUSED[refusal.reason]
            return self._finish(conn, entry, session, None, text, "refused", contract, now, reason=refusal.reason)

    # --- get_details ------------------------------------------------------------------------------

    def _details(self, conn, contract, session: Session, args: dict, entry: dict, now) -> Result:
        domain = args.get("domain")
        if not isinstance(domain, str) or domain.strip().lower() not in DOMAINS:
            raise Refusal("unknown-domain")
        domain = domain.strip().lower()
        entry["domain"] = domain
        allowed, beyond = contract.levels[domain]
        asked = args.get("level") or allowed
        if not isinstance(asked, str) or asked.strip().lower() not in LEVELS:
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
        found = (records.mail(conn, period, zone) if domain == "mail" else
                 records.calendar(conn, period, zone) if domain == "calendar" else records.errands(conn, period))
        directory = (records.directory(conn, self.config.named_organisations)
                     if (given != "summary" or person or rank(asked) > rank(given)) else None)
        if person is not None:
            target = session.lookup(person)
            # A placeholder means only what this caller was shown under it in this session (PDA-27),
            # matched on what the level shows (basics: never notes or descriptions).
            found = (records.involving(domain, found, target[1], directory, "full" if given == "full" else "basics")
                     if target and target[0] == "person" else [])
        fork = session.fork()
        scrubber = Scrubber(directory, fork) if directory else None
        laid = lay(domain, given, found, page, period=period, zone=zone, today=self.config.today,
                   directory=directory, scrubber=scrubber)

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
            if items:
                status, reason = "partial", "beyond-ask"
                detail = json.dumps(held, ensure_ascii=False)
                ticket = "t-" + secrets.token_urlsafe(24)       # 192 random bits (PDA-36)

        note = None
        if reason == "beyond-never":
            note = words.BEYOND_NEVER.format(domain=domain)
        elif reason == "beyond-ask":
            note = words.BEYOND_ASK.format(domain=domain)
        text = self._text(domain, given, period, laid.lines, note)
        used = sorted(set(PLACEHOLDER.findall(text)))
        entry.update(status=status, reason=reason, ticket_id=ticket)
        entry["crossed"].update(records=laid.records, total=laid.total, page=page, removed=laid.removed,
                                text=text, placeholders={p: fork.lookup(p)[1] for p in used if fork.lookup(p)})
        if ticket:
            conn.execute("insert into gateway.tickets (ticket_id, caller_id, session_id, domain, detail, lapses_at) "
                         "values (%s, %s, %s, %s, %s, %s)",
                         (ticket, contract.caller, entry["session_id"], domain, detail, now + LAPSE))
        return self._finish(conn, entry, session, fork, text, status, contract, now, reason=reason, level=given,
                            ticket=ticket)

    def _text(self, domain: str, level: str, period, lines: list[str], note: str | None) -> str:
        label = period.label if period else "every errand"
        out = [f"{DOMAIN_TITLE[domain]}, {label}, at {level}. {words.QUOTED}", words.BEGIN,
               *(lines or ["No records."]), words.END]
        if note:
            out.append(note)
        return "\n".join(out)

    # --- budgets, the log -------------------------------------------------------------------------

    def _over_budget(self, conn, contract, now: dt.datetime) -> bool:
        period = contract.budget_period
        start = EPOCH + ((now - EPOCH) // period) * period
        used = conn.execute(
            "select count(*) from gateway.log where caller_id = %s and at >= %s and tool = any(%s) "
            "and coalesce(reason, '') <> 'over-budget'", (contract.caller, start, list(BUDGET_TOOLS))).fetchone()[0]
        return used >= contract.budget_requests

    def _finish(self, conn, entry, session: Session, fork: Session | None, text: str, status: str, contract, now,
                *, reason=None, level=None, ticket=None) -> Result:
        entry["status"] = status
        name = contract.name if contract else None
        full = text + "\n" + words.footer(status=status, now=now, reason=reason, contract=name, level=level,
                                          ticket=ticket)
        self.config.log(conn, entry)
        conn.commit()                       # the log entry (and any ticket) is in before the answer leaves
        if fork is not None:
            session.keep(fork)
        fields = {"status": status, **({"reason": reason} if reason else {}), **({"contract": name} if name else {}),
                  **({"level": level} if level else {}), **({"ticket": ticket} if ticket else {}),
                  "given_at": words.given_at(now)}
        return Result(full, fields)
