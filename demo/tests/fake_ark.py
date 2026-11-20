"""A stand-in for the demo's gateway, as an outside caller and the owner's page meet it (no Docker, no model): the
gateway's answers in its own shape (the footer written by `gateway.words.footer`, the levels, a ticket and its
card, the switch), the page's API the walk-through drives, and the user's side the narrated mock AI waits for.
Every value is made up; the released detail is a contact of the demo's made-up life, so a test can see where it
shows. Used by demo/tests/test_narrate.py (INS-17, INS-18)."""

from __future__ import annotations

import contextlib
import datetime as dt

from gateway import words

NOW = dt.datetime(2026, 10, 5, 16, 0, tzinfo=dt.timezone.utc)
ORDER = ("summary", "basics", "full")
# A headline at basics: record text, which may be narrated and must never reach --json.
HEADLINE = "Quarterly figures for the lighthouse fund"
SUMMARY = {
    "mail": "Mail, this week (Mon 2026-10-05 to Sun 2026-10-11): 41 messages; 6 waiting on a reply.",
    "calendar": "Calendar, this week: 9 events; Thursday 3.",
    "errands": "12 errands: 9 open, 2 done, 1 dropped. 2 overdue, 1 due today.",
}
BASICS = {
    "mail": f'Mail, this week:\n- Mon 2026-10-05 09:12 - from Person A - "{HEADLINE}"\n'
            '- Mon 2026-10-05 11:40 - from Person B - "Saturday plans?"',
    "calendar": "Calendar, this week:\n- Thu 2026-10-08 10:00 - \"Dentist\" - with Person C",
    "errands": 'Errands:\n- "Return the library books" - due Mon 2026-10-05 (today) - open',
}
ASKED = "Six people wait on a reply this week, among them Person A; Thursday holds three events."


def footer(**fields) -> str:
    return words.footer(now=NOW, **fields)


class Answer:
    """One tool result, as conformance.wire.Result keeps it."""

    def __init__(self, caller: str, tool: str, arguments: dict, text: str):
        self.caller, self.tool, self.arguments, self.text = caller, tool, arguments, text

    @property
    def body(self) -> str:
        head, sep, _ = self.text.rpartition("\n" + words.FOOTER_LINE + "\n")
        return head if sep else ""

    def field(self, key: str):
        _, sep, tail = self.text.rpartition("\n" + words.FOOTER_LINE + "\n")
        return dict(line.split(": ", 1) for line in tail.splitlines() if ": " in line).get(key) if sep else None


class FakeArk:
    """The gateway's state for one caller or several: levels, the switch, tickets and their cards, the errands, the
    log; `calls` is every tool call in order, (caller, tool, arguments)."""

    def __init__(self, levels: dict | None = None, released: str = "made-up@example.org"):
        self.levels = {"mail": "summary", "calendar": "summary", "errands": "summary", **(levels or {})}
        self.on = True
        self.released = released
        self.tickets: dict[str, str] = {}          # ticket -> waiting | released | collected
        self.calls: list[tuple[str, str, dict]] = []
        self.log: list[dict] = []                  # oldest first; the page's API gives the newest first
        self.errands = [{"errand_id": "e-1", "title": "Return the library books", "state": "open"},
                        {"errand_id": "e-2", "title": "Book the boiler service", "state": "open"}]
        self.page_calls: list[tuple[str, str]] = []
        self.on_call = None                        # a hook (the user acting on the page while the mock AI waits)

    # -- the caller's side --------------------------------------------------------------------------------------

    def answer(self, caller: str, tool: str, arguments: dict) -> str:
        self.calls.append((caller, tool, dict(arguments)))
        if self.on_call:
            self.on_call(self, tool, arguments)
        if not self.on:
            self.log.append({"caller_id": caller, "tool": tool, "status": "refused", "rule": "connector"})
            return words.REFUSED["connector-off"] + "\n" + footer(status="refused", reason="connector-off")
        if tool == "ask":
            return ASKED + "\n" + footer(status="ok", contract=f"{caller}@1", level="summary")
        if tool == "get_answer":
            ticket = arguments.get("ticket")
            state = self.tickets.get(ticket, "unknown")
            if state == "released":
                self.tickets[ticket] = "collected"
                return f"Person A's email: {self.released}\n" + footer(status="released", contract=f"{caller}@1")
            return f"The ticket is {state}.\n" + footer(status=state, contract=f"{caller}@1")
        domain = arguments.get("domain")
        allowed = self.levels[domain]
        asked = arguments.get("level") or allowed
        level = asked if ORDER.index(asked) <= ORDER.index(allowed) else allowed
        self.log.append({"caller_id": caller, "tool": tool, "domain": domain, "level": level, "rule": f"r-{domain}"})
        text = SUMMARY[domain] if level == "summary" else BASICS[domain]
        if ORDER.index(asked) > ORDER.index(allowed):
            ticket = f"t-{len(self.tickets) + 1}"
            self.tickets[ticket] = "waiting"
            text += "\n[email of Person A]"
            return text + "\n" + footer(status="partial", reason="beyond-ask", contract=f"{caller}@1", level=level,
                                        ticket=ticket)
        return text + "\n" + footer(status="ok", contract=f"{caller}@1", level=level)

    def session(self, base, token, caller, name, pace, kept):
        return FakeSession(self, caller, kept)

    # -- the user's side, as the page would change it -----------------------------------------------------------

    def approve(self) -> None:
        for ticket, state in self.tickets.items():
            if state == "waiting":
                self.tickets[ticket] = "released"

    def switch(self, on: bool) -> None:
        self.on = on
        self.log.append({"tool": "connector", "status": "on" if on else "off"})

    def page(self, method: str, path: str, body: dict | None = None) -> tuple[int, object]:
        """The page's API, as demo/walkthrough.py's Stack.page asks it."""
        self.page_calls.append((method, path))
        if method == "GET" and path == "/api/cards?state=waiting":
            caller = next((c for c, t, _ in reversed(self.calls) if t == "get_details"), None)
            return 200, {"cards": [{"card": f"card-{t}", "ticket": t, "caller": caller, "kind": "ticket"}
                                   for t, s in self.tickets.items() if s == "waiting"]}
        if method == "POST" and path.startswith("/api/cards/") and path.endswith("/answer"):
            ticket = path.split("/")[3].removeprefix("card-")
            if self.tickets.get(ticket) != "waiting":
                return 409, None
            self.tickets[ticket] = "released"
            return 200, {}
        if method == "PATCH" and path.startswith("/api/callers/"):
            for domain, value in (body or {}).get("levels", {}).items():
                self.levels[domain] = value["level"]
            return 200, {}
        if method == "GET" and path == "/api/log":
            return 200, {"entries": list(reversed(self.log))}
        if method == "POST" and path == "/api/errands":
            self.errands.append({"errand_id": f"e-{len(self.errands) + 1}", "title": body["title"], "state": "open"})
            return 201, {}
        if method == "GET" and path.startswith("/api/errands"):
            wanted = "open" if path.endswith("state=open") else None
            return 200, {"errands": [dict(e) for e in self.errands if wanted in (None, e["state"])]}
        if method == "PATCH" and path.startswith("/api/errands/"):
            for e in self.errands:
                if e["errand_id"] == path.rsplit("/", 1)[1]:
                    e["state"] = body["state"]
            return 200, {}
        if method == "PATCH" and path == "/api/connector":
            self.switch(bool(body["on"]))
            return 200, {}
        return 404, None


class FakeSession:
    def __init__(self, ark: FakeArk, caller: str, kept: list):
        self.ark, self.caller, self.kept = ark, caller, kept

    @contextlib.asynccontextmanager
    async def open(self):
        yield self

    async def tools(self) -> list[str]:
        return ["ask", "get_answer", "get_details"]

    async def call(self, tool: str, **arguments) -> Answer:
        found = Answer(self.caller, tool, arguments, self.ark.answer(self.caller, tool, arguments))
        self.kept.append(found)
        return found


class FakeStack:
    """demo/walkthrough.py's Stack, as caller_side uses it: the page alone."""

    def __init__(self, ark: FakeArk):
        self.ark = ark

    def page(self, method: str, path: str, body: dict | None = None):
        return self.ark.page(method, path, body)
