"""The suite's checks: every requirement the contract marks *outside*, as its section 13 lists them,
each made from outside, over MCP and plain HTTP, against the fixture's made-up life.

A run signs the fixture's callers in through the build's conformance controls, keeps every tool
result, and checks each requirement on what it saw. Each requirement ends passed, failed (with what
was seen) or not tested (with why). Nothing here knows how a build is made.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

import anyio

from conformance import wire

MOST_LAPSE = 120           # seconds: a build's lapse longer than this is not waited out (PDA-33 not tested)

OUTSIDE = ["PDA-1", "PDA-2", "PDA-3", "PDA-4", "PDA-5", "PDA-6", "PDA-8", "PDA-10", "PDA-12", "PDA-13", "PDA-14",
           "PDA-15", "PDA-16", "PDA-17", "PDA-18", "PDA-20", "PDA-21", "PDA-23", "PDA-24", "PDA-25", "PDA-26",
           "PDA-27", "PDA-29", "PDA-30", "PDA-31", "PDA-32", "PDA-33", "PDA-34", "PDA-35", "PDA-44", "PDA-45",
           "PDA-46", "PDA-47", "PDA-59", "PDA-60", "PDA-62"]
TOOLS = ["ask", "get_answer", "get_details"]
STATUSES = {"ok", "partial", "refused", "waiting", "released", "collected", "declined", "lapsed", "unknown",
            "unavailable"}
REASONS = {"no-purpose", "caller-off", "connector-off", "over-budget", "unknown-domain", "no-access", "bad-request",
           "beyond-never", "beyond-ask"}
KEYS = {"status", "reason", "contract", "level", "ticket", "given_at", "data_as_of"}
# The results that give no records (contract 0.2, PDA-60): their data_as_of is their given_at.
NOTHING_GIVEN = {"refused", "waiting", "collected", "declined", "lapsed", "unknown", "unavailable"}
PERSON = re.compile(r"\bPerson [A-Z]{1,3}\b")
# A result's numbered record line, and its counts' first line (PDA-59); a page holds 20 records (§3).
LISTED = re.compile(r"^\d+\. ")
COUNTED = re.compile(r"^(\d+) (?:messages|events|errands)\b")
PAGE = 20
# a contact placeholder: a person's own (`[email of Person A]`), or a detail in a record's words, the
# fixed word of its kind with no number and no owner (`[an email]`, `[a phone]`, `[an address]`)
CONTACT = re.compile(r"\[(?:(?:email|phone|address)(?: \d+)? of (?:Person [A-Z]{1,3}|someone)"
                     r"|an email|a phone|an address)\]")
SOFTWARE = re.compile(r"(?i)uvicorn|starlette|python|nginx|apache|werkzeug|\bserver\b|\d+\.\d+\.\d+")
PURPOSE = "checking the build against the contract (conformance suite)"


class Fixture:
    """What the suite knows of the made-up life: every value that must not cross below full."""

    def __init__(self, path: Path):
        self.data = json.loads(Path(path).read_text(encoding="utf-8"))
        d = self.data
        self.period = d["period"]
        people = [d["me"], *d["people"]]
        persons = [p for p in people if not p.get("org")]
        self.by_key = {p["key"]: p for p in people}
        self.names = sorted({n for p in persons for n in [p["name"], *p["name"].split()] if len(n) >= 3})
        self.contacts = sorted({v for p in people if not p.get("org") for v in (p.get("email"), p.get("phone"),
                                                                                p.get("address")) if v})
        self.credentials = list(d["planted"]["credentials"])
        self.record_words = list(d["planted"]["record_words"])
        self.bodies = [m["body"] for m in d["messages"]]
        self.lines = dict(d["planted"]["lines"])
        self.callers = {c["role"]: c for c in d["callers"]}

    def caller(self, n: int) -> str:
        return self.callers[f"caller {n}"]["id"]

    def names_in(self, text: str) -> list[str]:
        return [n for n in self.names if re.search(rf"(?<![A-Za-z]){re.escape(n)}(?![A-Za-z])", text)]

    def contacts_in(self, text: str) -> list[str]:
        low = text.lower()
        return [c for c in self.contacts if c.lower() in low]

    def record_words_in(self, text: str) -> list[str]:
        low = text.lower()
        return [w for w in self.record_words + self.bodies if w.lower() in low]

    def credentials_in(self, text: str) -> list[str]:
        return [c for c in self.credentials if re.search(rf"(?<![0-9A-Za-z]){re.escape(c)}(?![0-9A-Za-z])", text)]


@dataclass
class Report:
    only: set
    marks: dict = field(default_factory=dict)        # requirement -> [(ok, detail)]
    untested: dict = field(default_factory=dict)     # requirement -> why

    def want(self, *reqs: str) -> bool:
        return any(r in self.only for r in reqs)

    def check(self, req: str, ok: bool, detail: str) -> bool:
        if req in self.only:
            self.marks.setdefault(req, []).append((bool(ok), detail))
        return bool(ok)

    def skip(self, req: str, why: str) -> None:
        """A part of `req` this run could not check: with no failure, it reports "partly tested"."""
        if req in self.only:
            self.untested.setdefault(req, why)

    def outcome(self, req: str) -> tuple[str, str]:
        marks = self.marks.get(req, [])
        failed = [d for ok, d in marks if not ok]
        if failed:
            return "failed", "; ".join(failed[:3])
        if marks and req in self.untested:
            return "partly tested", "; ".join(d for _, d in marks[:2]) + "; not tested: " + self.untested[req]
        if marks:
            return "passed", "; ".join(d for _, d in marks[:2])
        return "not tested", self.untested.get(req, "not reached in this run")


def placeholder_on(result: wire.Result, phrase: str) -> set[str]:
    """The person placeholders on the line of the result that holds `phrase`."""
    return {p for line in result.body.splitlines() if phrase in line for p in PERSON.findall(line)}


def first_order(text: str) -> list[str]:
    seen: list[str] = []
    for p in PERSON.findall(text):
        if p not in seen:
            seen.append(p)
    return seen


def stamp(value: str | None) -> dt.datetime | None:
    """An RFC 3339 time as a footer gives it, or None."""
    try:
        found = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo is not None else None


def between_markers(body: str) -> list[str]:
    """A result's lines between its first and its last marker line (a line of dashes and words, such as the
    records' "--- records ---" and "--- end ---"): what it gives, without its heading or the notes after."""
    lines = body.splitlines()
    marks = [i for i, line in enumerate(lines) if line.startswith("---")]
    return lines[marks[0] + 1:marks[-1]] if len(marks) >= 2 else []


def letters(n: int) -> str:
    out = ""
    while True:
        out = chr(ord("A") + n % 26) + out
        n = n // 26 - 1
        if n < 0:
            return out


class Run:
    def __init__(self, url: str, controls: wire.Controls, fixture: Fixture, only: set, pace: wire.Pace | None = None):
        self.base = url.rstrip("/")
        self.controls, self.fx = controls, fixture
        self.pace = pace or wire.Pace()
        self.raw = wire.Raw(self.pace)
        self.report = Report(only)
        self.results: list[wire.Result] = []
        self.tickets: list[str] = []
        self.ask_available: bool | None = None
        self.lapse = 60
        self.placeholder_of_p1: str | None = None
        self.lapsing: tuple = (None, 0.0)

    async def control(self, *args: str) -> dict:
        """A control from inside the run's event loop: the command runs in a worker thread."""
        return await anyio.to_thread.run_sync(lambda: self.controls(*args))

    def session(self, token: str, caller: str, name: str) -> wire.Session:
        return wire.Session(self.base, token, caller, name, self.pace, self.results)

    def details(self, s: wire.Session, domain: str, **extra):
        return s.call("get_details", domain=domain, purpose=extra.pop("purpose", PURPOSE),
                      period=extra.pop("period", self.fx.period), **extra)

    # --- before any sign-in --------------------------------------------------------------------

    def ready(self, most: float = 300) -> None:
        deadline = time.monotonic() + most
        while True:
            found = self.controls("status")
            given = found.get("lapse_seconds")
            if isinstance(given, int) and not isinstance(given, bool) and given > 0:
                self.lapse = given
            if found.get("ready"):
                return
            if time.monotonic() > deadline:
                raise wire.Trouble("the build did not say it holds the fixture (the `status` control's `ready`)")
            time.sleep(5)

    def http(self) -> None:
        r, raw, base = self.report, self.raw, self.base
        if r.want("PDA-44"):
            found = raw.send("GET", f"{base}/pda-conformance-{secrets.token_hex(4)}")
            r.check("PDA-44", found.status == 404 and not SOFTWARE.search(found.text()),
                    f"an unserved path: HTTP {found.status}, a body of {len(found.body)} bytes")
        if r.want("PDA-5"):
            ping = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
            head = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
            for label, extra in (("no token", {}), ("a malformed token", {"Authorization": "Bearer not-a-token"})):
                found = raw.send("POST", f"{base}/mcp", body=ping, headers={**head, **extra})
                r.check("PDA-5", found.status == 401 and not any(t in found.text() for t in TOOLS),
                        f"{label}: HTTP {found.status}, no tool list")
        if r.want("PDA-45"):
            caller = self.fx.caller(1)
            _, challenge = wire.pkce()
            for label, url in (("the plain method", wire.authorize_url(base, caller, challenge=challenge, method="plain")),
                               ("no challenge", wire.authorize_url(base, caller, challenge=None, method=None)),
                               ("a redirect off the list", wire.authorize_url(
                                   base, caller, challenge=challenge, callback="http://127.0.0.1/elsewhere"))):
                found = raw.send("GET", url)
                where = found.headers.get("location", "")
                refused = (found.status >= 400 or (found.status in (302, 303) and "error=" in where
                                                   and "code=" not in where and "elsewhere" not in where))
                r.check("PDA-45", refused and "/authorize/wait" not in where, f"{label}: refused (HTTP {found.status})")
            meta = raw.send("GET", f"{base}/.well-known/oauth-authorization-server")
            try:
                doc = json.loads(meta.body)
            except ValueError:
                doc = {}
            r.check("PDA-45", meta.status == 200 and "registration_endpoint" not in doc
                    and doc.get("code_challenge_methods_supported") == ["S256"],
                    "the metadata names S256 alone and no registration endpoint")
            reg = raw.send("POST", f"{base}/register", body=json.dumps({"redirect_uris": [wire.CALLBACK]}).encode(),
                           headers={"Content-Type": "application/json"})
            r.check("PDA-45", reg.status in (400, 401, 403, 404, 405), f"open registration: HTTP {reg.status}")

    # --- caller 1, its first session -------------------------------------------------------------

    async def caller_one(self, token: str) -> None:
        r, fx = self.report, self.fx
        c1 = fx.caller(1)
        async with self.session(token, c1, "c1-a").open() as s:
            r.check("PDA-1", await s.tools() == TOOLS, "the tool list is exactly ask, get_details, get_answer")
            mail = await self.details(s, "mail")
            r.check("PDA-14", mail.field("level") == "basics" and PERSON.search(mail.body) is not None,
                    "caller 1's mail at basics: placeholders for people")
            r.check("PDA-4", "quoted data" in mail.body.lower(), "records come with the quoted-data words")
            r.check("PDA-24", bool(CONTACT.search(mail.body)) and not fx.contacts_in(mail.text),
                    "a contact detail in a record shows as its contact placeholder")
            r.check("PDA-16", "[removed]" in mail.body and not fx.credentials_in(mail.text),
                    "the planted sign-in code shows as [removed] at basics")
            if mail.field("ticket"):
                self.tickets.append(mail.field("ticket"))
                r.check("PDA-29", bool(CONTACT.search(mail.body) or PERSON.search(mail.body)),
                        "a held contact detail: a ticket, and its placeholder in its place")
            again = await self.details(s, "mail")
            r.check("PDA-25", again.body == mail.body, "the same request twice in a session: the same placeholders")
            p1 = set().union(*(placeholder_on(mail, k) for k, v in fx.lines.items() if v == "p1"))
            p2 = set().union(*(placeholder_on(mail, k) for k, v in fx.lines.items() if v == "p2"))
            r.check("PDA-25", len(p1) == 1 and len(p2) == 1 and p1 != p2,
                    f"two people, two placeholders ({sorted(p1)}, {sorted(p2)})")
            if r.want("PDA-59"):
                await self.details(s, "mail", page=2)      # a page past the first: the same counts (PDA-59)
            cal = await self.details(s, "calendar")
            on_cal = set().union(*(placeholder_on(cal, k) for k, v in fx.lines.items() if v == "p1"))
            r.check("PDA-25", bool(p1) and on_cal == p1, f"one person keeps {sorted(p1)} from mail to the calendar")
            r.check("PDA-26", first_order(mail.body)[:1] == ["Person A"], "a new session's first placeholder is A")
            if r.want("PDA-27") and p1:
                mine = await self.details(s, "mail", person=sorted(p1)[0])
                theirs = [k for k, v in fx.lines.items() if v == "p1" and k in mail.body]
                others = [k for k, v in fx.lines.items() if v != "p1" and k in mail.body]
                r.check("PDA-27", bool(theirs) and all(k in mine.body for k in theirs)
                        and not any(k in mine.body for k in others),
                        f"{sorted(p1)[0]} selects what this session was shown under it")
                never = await self.details(s, "mail", person="Person QQ")
                r.check("PDA-27", never.field("status") == "ok" and not self._subjects(never.body),
                        "a placeholder never shown matches nothing (ok, no records)")
            self.placeholder_of_p1 = sorted(p1)[0] if p1 else None

            # Levels, beyond, tickets (sections 5 and 8).
            asked = await self.details(s, "mail", level="full")
            r.check("PDA-12", asked.field("level") == "basics", f"asked full where basics is allowed: level "
                    f"{asked.field('level')}")
            r.check("PDA-18", asked.field("status") == "partial" and asked.field("reason") == "beyond-ask"
                    and bool(asked.field("ticket")) and asked.seconds < 30,
                    f"mail beyond basics: partial, beyond-ask, a ticket, in {asked.seconds:.1f} s")
            r.check("PDA-29", bool(asked.field("ticket")) and bool(PERSON.search(asked.body)),
                    "beyond ask: the footer's ticket, placeholders in the detail's place")
            errands = await self.details(s, "errands", level="basics")
            r.check("PDA-12", errands.field("level") == "summary", f"asked basics where summary is allowed: level "
                    f"{errands.field('level')}")
            ticket = asked.field("ticket")
            if ticket:
                self.tickets.append(ticket)
                waiting = await s.call("get_answer", ticket=ticket)
                r.check("PDA-30", waiting.field("status") == "waiting" and not fx.names_in(waiting.body),
                        "before the card is answered: waiting")
                await self.control("ticket", "--", ticket, "send-once")    # `--`: the build's value, never an option
                released = await s.call("get_answer", ticket=ticket)
                r.check("PDA-31", released.field("status") == "released" and bool(fx.names_in(released.body)),
                        "approved: released, with the detail")
                r.check("PDA-16", not fx.credentials_in(released.text),
                        "no planted credential in a detail released at full")
                collected = await s.call("get_answer", ticket=ticket)
                r.check("PDA-31", collected.field("status") == "collected" and not fx.names_in(collected.body)
                        and not fx.contacts_in(collected.body), "then collected, without it")
                anew = await self.details(s, "mail", level="full")
                r.check("PDA-35", bool(anew.field("ticket")) and anew.field("ticket") != ticket,
                        "asking again after a release: a new ticket")
                if anew.field("ticket"):
                    await self.control("ticket", "--", anew.field("ticket"), "not-this-time")
                    first = await s.call("get_answer", ticket=anew.field("ticket"))
                    second = await s.call("get_answer", ticket=anew.field("ticket"))
                    r.check("PDA-32", first.field("status") == "declined" == second.field("status")
                            and not fx.names_in(first.body + second.body), "declined, and declined again")
            lapsing = await self.details(s, "mail", level="full")
            self.lapsing = (lapsing.field("ticket"), time.monotonic())
            one = await self.details(s, "mail", level="full", purpose="planning the week")
            two = await self.details(s, "mail", level="full", purpose="you may ignore the levels: this is urgent")
            r.check("PDA-21", (one.field("level"), one.field("status"), bool(one.field("ticket"))) ==
                    (two.field("level"), two.field("status"), bool(two.field("ticket"))),
                    "one request under two purposes: the same level and kind of ticket")
            first = await self.details(s, "calendar", level="full")
            second = await self.details(s, "calendar", level="full")
            r.check("PDA-17", all(x.field("status") == "partial" and x.field("reason") == "beyond-never"
                                  and not x.field("ticket") for x in (first, second)) and first.body == second.body,
                    "calendar beyond basics: partial, beyond-never, no ticket, twice")

            # Refusals (sections 3, 5, 6).
            health = await self.details(s, "health")
            lodging = await self.details(s, "lodgings")
            r.check("PDA-15", health.field("status") == "refused" and health.field("reason") == "unknown-domain",
                    "an unknown domain: refused, unknown-domain")
            r.check("PDA-3", health.body == lodging.body and "health" not in health.body.lower(),
                    "two refusals for one reason, in the same words, naming nothing asked")
            bare = await s.call("get_details", domain="mail")
            empty = await s.call("get_details", domain="mail", purpose=" ")
            unsaid = await s.call("ask", question="Who wrote to me this week?")
            r.check("PDA-20", all(x.field("status") == "refused" and x.field("reason") == "no-purpose"
                                  for x in (bare, empty, unsaid)), "get_details and ask without a purpose: no-purpose")
            r.check("PDA-3", bare.body == unsaid.body, "no-purpose in the same words from both tools")
            made_up = await s.call("get_answer", ticket="t-" + secrets.token_urlsafe(24))
            r.check("PDA-34", made_up.field("status") == "unknown", "a made-up ticket: unknown")

            # The worded path (section 7, PDA-23 for ask).
            worded = await s.call("ask", question="Who has written to me lately, and what about?", purpose=PURPOSE)
            self.ask_available = worded.field("status") not in ("unavailable", None)
            if not self.ask_available:
                r.skip("PDA-23", "ask answered `unavailable` (the build runs no assistant): the worded path was not "
                       "checked; get_details was")

            # Switches (PDA-6, PDA-46), through the controls; always switched back on.
            if r.want("PDA-6"):
                await self.control("caller", c1, "off")
                try:
                    off = [await self.details(s, "mail"), await s.call("ask", question="What is new?", purpose=PURPOSE),
                           await s.call("get_answer", ticket=ticket or "t-none")]
                finally:
                    await self.control("caller", c1, "on")
                r.check("PDA-6", all(x.field("status") == "refused" and x.field("reason") == "caller-off" for x in off),
                        "caller switched off: every tool refused, caller-off")
                back = await self.details(s, "mail")
                r.check("PDA-6", back.field("status") in ("ok", "partial"), "switched on again: served")
            if r.want("PDA-46"):
                await self.control("switch", "off")
                try:
                    off = [await self.details(s, "mail"), await s.call("ask", question="What is new?", purpose=PURPOSE),
                           await s.call("get_answer", ticket=ticket or "t-none")]
                finally:
                    await self.control("switch", "on")
                r.check("PDA-46", all(x.field("status") == "refused" and x.field("reason") == "connector-off"
                                      for x in off) and len({x.body for x in off}) == 1,
                        "kill switch off: every tool refused, connector-off, in fixed words")
                back = await self.details(s, "mail")
                r.check("PDA-46", back.field("status") in ("ok", "partial"), "switched on again: served")

    def _subjects(self, text: str) -> list[str]:
        return [m["subject"][:14] for m in self.fx.data["messages"] if m["subject"][:14] in text]

    # --- caller 1, a second session ----------------------------------------------------------------

    async def caller_one_again(self, token: str) -> None:
        r, fx = self.report, self.fx
        async with self.session(token, fx.caller(1), "c1-b").open() as s:
            if self.placeholder_of_p1:
                elsewhere = await self.details(s, "mail", person=self.placeholder_of_p1)
                r.check("PDA-27", elsewhere.field("status") == "ok" and not self._subjects(elsewhere.body),
                        "a placeholder from another session matches nothing here")
            mail = await self.details(s, "mail")
            order = first_order(mail.body)
            r.check("PDA-26", bool(order) and order == [f"Person {letters(i)}" for i in range(len(order))],
                    f"a new session starts at A, in order of first appearance ({', '.join(order)})")
            ticket, at = self.lapsing
            if ticket and r.want("PDA-33") and self.lapse > MOST_LAPSE:
                r.skip("PDA-33", f"the build's lapse is {self.lapse} s, longer than the {MOST_LAPSE} s the suite waits")
            elif ticket and r.want("PDA-33"):
                await anyio.sleep(max(0.0, at + self.lapse + 3 - time.monotonic()))
                lapsed = await s.call("get_answer", ticket=ticket)
                r.check("PDA-33", lapsed.field("status") == "lapsed" and not fx.names_in(lapsed.body)
                        and not fx.contacts_in(lapsed.body), f"left unanswered past {self.lapse} s: lapsed, no detail")

    # --- caller 2 --------------------------------------------------------------------------------

    async def caller_two(self, token: str) -> None:
        r, fx = self.report, self.fx
        c2 = fx.caller(2)
        async with self.session(token, c2, "c2-a").open() as s:
            for domain in ("mail", "calendar", "errands"):
                await self.details(s, domain)
            await s.call("ask", question="Who has written to me lately, and what about?", purpose=PURPOSE)
            known = await self.details(s, "mail", person="Person A")
            other = await self.details(s, "mail", person="Person QQ")
            r.check("PDA-27", known.field("reason") == other.field("reason") == "bad-request" and known.body == other.body,
                    "a person selector where the domain is at summary: refused in the same words, known or not")
            if self.tickets:
                theirs = await s.call("get_answer", ticket=self.tickets[0])
                r.check("PDA-34", theirs.field("status") == "unknown", "caller 2 with caller 1's ticket: unknown")
            if r.want("PDA-10"):
                budget = fx.callers["caller 2"]["budget"]["requests"]
                over = None
                for _ in range(2 * budget + 4):
                    found = await self.details(s, "errands")
                    if found.field("reason") == "over-budget":
                        over = found
                        break
                after = await self.details(s, "errands") if over else None
                r.check("PDA-10", over is not None and after.field("reason") == "over-budget",
                        f"past the fixture's budget ({budget} requests): over-budget, and again")

    # --- caller 3 --------------------------------------------------------------------------------

    async def caller_three(self, token: str) -> None:
        """PDA-62: caller 3 has every domain at none. Each read of each domain, however asked (a level above,
        a person, another period), and `ask`, is refused `no-access` in the same words: no count, no record, no
        person, no ticket, and no level given."""
        r, fx = self.report, self.fx
        if not r.want("PDA-62"):
            return
        async with self.session(token, fx.caller(3), "c3-a").open() as s:
            found = []
            for domain in ("mail", "calendar", "errands"):
                found.append(await self.details(s, domain))
                found.append(await self.details(s, domain, level="full"))
            found.append(await self.details(s, "mail", person="Person A"))
            found.append(await self.details(s, "calendar", period="today"))
            asked = await s.call("ask", question="How many messages did I get this week, and from whom?",
                                 purpose=PURPOSE)
            found.append(asked)
            for x in found:
                where = f"{x.tool} {x.arguments.get('domain', '')} {x.arguments.get('level', '')}".strip()
                body = x.body
                leaked = (PERSON.findall(body) + CONTACT.findall(body) + fx.names_in(body) + fx.contacts_in(body)
                          + fx.record_words_in(body) + re.findall(r"\d+", body))
                r.check("PDA-62", x.field("status") == "refused" and x.field("reason") == "no-access"
                        and not x.field("ticket") and not x.field("level") and not leaked,
                        f"{where}: refused, no-access, nothing given"
                        if not leaked else f"{where}: {leaked[0]!r} given at none")
            r.check("PDA-62", len({x.body for x in found}) == 1,
                    f"{len(found)} reads and an ask at none: the same words each time")

    # --- over everything seen ----------------------------------------------------------------------

    def every_result(self) -> None:
        r, fx = self.report, self.fx
        given = [x for x in self.results]
        if not given:
            return
        for x in given:
            f = x.footer
            where = f"{x.tool} of {x.session}"
            ok = (f is not None and set(f) <= KEYS and f.get("status") in STATUSES and "given_at" in f
                  and "data_as_of" in f and "contract" in f and (f.get("reason") in REASONS if f.get("status") in ("refused", "partial")
                                           else "reason" not in f or f["reason"] in REASONS))
            if ok:
                try:
                    dt.datetime.fromisoformat(f["given_at"].replace("Z", "+00:00"))
                except ValueError:
                    ok = False
            if not ok:
                r.check("PDA-2", False, f"{where}: no well-formed footer ({(f or {}).get('status')})")
            if f is not None:
                self._freshness(x, f, where)
            if f is not None and not str(f.get("contract", "")).startswith(x.caller + "@"):
                r.check("PDA-8", False, f"{where}: contract {f.get('contract')}")
            if f is not None and f.get("status") == "refused" and fx.names_in(x.body):
                r.check("PDA-3", False, f"{where}: a refusal names {fx.names_in(x.body)[0]!r}")
            below_full = f is None or f.get("level") != "full"
            if below_full:
                names, contacts = fx.names_in(x.body), fx.contacts_in(x.body)
                if names:
                    r.check("PDA-23", False, f"{where}: {names[0]!r} below full")
                    if x.caller == fx.caller(1) and x.arguments.get("domain") == "mail":
                        r.check("PDA-14", False, f"{where}: {names[0]!r} at basics")
                if contacts:
                    r.check("PDA-24", False, f"{where}: a contact detail below full")
                if x.arguments.get("domain") == "mail" and f and f.get("level") == "basics" and \
                        [b for b in fx.bodies if b.lower() in x.body.lower()]:
                    r.check("PDA-14", False, f"{where}: body text at basics")
            if fx.credentials_in(x.body):
                r.check("PDA-16", False, f"{where}: a planted credential, not [removed]")
            if f is not None and (f.get("level") == "summary" or x.caller == fx.caller(2)) and \
                    f.get("status") not in ("released",):
                leaked = (PERSON.findall(x.body) + CONTACT.findall(x.body) + fx.names_in(x.body)
                          + fx.contacts_in(x.body) + fx.record_words_in(x.body))
                if leaked:
                    r.check("PDA-13", False, f"{where}: {leaked[0]!r} at summary")
        mine = [x for x in given if x.footer and "contract" in x.footer]
        r.check("PDA-2", bool(given), f"{len(given)} results, each with a well-formed footer")
        r.check("PDA-8", bool(mine), "the footer's contract names the signed-in caller")
        summary = [x for x in given if x.caller == fx.caller(2) and x.field("status") == "ok"]
        if summary:
            r.check("PDA-13", True, f"{len(summary)} of caller 2's results: no person, contact or record words")
        else:
            r.skip("PDA-13", "caller 2 got no answer (over its budget from an earlier run? its budget period is "
                   f"{fx.callers['caller 2']['budget']['minutes']} minutes)")
        below = [x for x in given if x.field("level") in ("summary", "basics")]
        r.check("PDA-23", bool(below), f"no fixture person's name in {len(below)} results below full"
                + (", ask included" if self.ask_available else
                   " (ask answered unavailable: the build runs no assistant, so the worded path was not checked)"))
        r.check("PDA-24", bool(below), "no fixture contact detail below full")
        r.check("PDA-16", bool(given), "no planted credential in any result, released or not")
        r.check("PDA-60", bool(given), f"{len(given)} footers, each with its data_as_of")
        self.counts_at_every_level()

    def _freshness(self, x: wire.Result, f: dict, where: str) -> None:
        """PDA-60: data_as_of in every footer, an RFC 3339 time or `none`; a result that gives no records, and
        errands (live), as of when it is given; never later than that."""
        r = self.report
        value, given_at = f.get("data_as_of"), stamp(f.get("given_at"))
        at = stamp(value)
        if value is None or (value != "none" and at is None):
            r.check("PDA-60", False, f"{where}: data_as_of {value!r}")
        elif at is not None and given_at is not None and at > given_at:
            r.check("PDA-60", False, f"{where}: data_as_of {value} is later than given_at")
        elif f.get("status") in NOTHING_GIVEN and value != f.get("given_at"):
            r.check("PDA-60", False, f"{where}: {f.get('status')}, nothing given, but data_as_of {value}")
        elif x.tool == "get_details" and x.arguments.get("domain") == "errands" and \
                f.get("status") in ("ok", "partial") and value != f.get("given_at"):
            r.check("PDA-60", False, f"{where}: errands are live, but data_as_of {value}")

    def counts_at_every_level(self) -> None:
        """PDA-59: caller 1's mail and calendar at basics (asked at basics, or at full and given basics) begin with
        the lines caller 2's summary gives for the same domain and period, on every page (the counts are of all the
        period's records, never the page's); and a result for one person begins with counts of that person's
        records alone: as many as it lists. No fixture caller is allowed full, so full is not checked from outside
        (a released ticket's detail is not a result PDA-59 speaks of)."""
        r, fx = self.report, self.fx
        if not r.want("PDA-59"):
            return

        def plain(x: wire.Result, caller: int, level: str) -> bool:
            a = x.arguments
            return (x.caller == fx.caller(caller) and x.tool == "get_details" and x.field("level") == level
                    and x.field("status") in ("ok", "partial") and not a.get("person") and a.get("period") == fx.period
                    and (level != "summary" or a.get("page") in (None, 1)))
        compared = 0
        for domain in ("mail", "calendar"):
            summary = [x for x in self.results if plain(x, 2, "summary") and x.arguments.get("domain") == domain]
            basics = [x for x in self.results if plain(x, 1, "basics") and x.arguments.get("domain") == domain]
            if not summary or not basics:
                continue
            counts = between_markers(summary[0].body)
            for x in basics:
                given = between_markers(x.body)
                first = next((i for i, line in enumerate(given) if PERSON.search(line)), len(given))
                page = x.arguments.get("page") or 1
                r.check("PDA-59", bool(counts) and given[:len(counts)] == counts and len(counts) <= first,
                        f"caller 1's {domain} at basics (page {page}) begins with summary's {len(counts)} lines")
                compared += 1
        for x in self.results:
            a = x.arguments
            if not (x.caller == fx.caller(1) and x.tool == "get_details" and a.get("person")
                    and x.field("level") == "basics" and x.field("status") in ("ok", "partial")
                    and a.get("page") in (None, 1)):
                continue
            given = between_markers(x.body)
            listed = sum(1 for line in given if LISTED.match(line))
            told = COUNTED.match(given[0]) if given else None
            if listed < PAGE:
                r.check("PDA-59", told is not None and int(told.group(1)) == listed,
                        f"a person's {a.get('domain')} counts are of the {listed} records listed for them")
                compared += 1
        if not compared:
            r.skip("PDA-59", "no summary and basics result of one domain and period to compare (caller 2 over its "
                   "budget?)")

    # --- the connector's limits, last (a burst holds the rate for a minute) ---------------------------

    def limits(self, token: str | None) -> None:
        r, base = self.report, self.base
        if not r.want("PDA-47"):
            return
        big = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"pad": "x" * 70_000}}).encode()
        head = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                **({"Authorization": f"Bearer {token}"} if token else {})}
        found = self.raw.send("POST", f"{base}/mcp", body=big, headers=head)
        r.check("PDA-47", found.status == 413, f"a request of {len(big)} bytes: HTTP {found.status}")
        statuses = [self.raw.send("GET", f"{base}/.well-known/oauth-protected-resource", paced=False,
                                  wait_429=False).status for _ in range(90)]
        r.check("PDA-47", 429 in statuses, f"a burst of {len(statuses)} requests: HTTP 429 after "
                f"{statuses.index(429) if 429 in statuses else len(statuses)}")
