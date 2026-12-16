"""The narrated mock AI (docs/designs/install.md, section 8.3; the installer's Part 5.3, DR-211 to DR-213):

    python -m demo.narrate {sign-in,levels,ticket,plate,ask,switch} [--json]
    python -m demo.narrate --last [--json]
    python -m demo.narrate --sign-out [--json]

It plays an outside AI against the installer's demo: MCP over the demo's connector on this computer's loopback
(`http://127.0.0.1:7405`, the dev override), signed in by OAuth as claude.ai would be, as the caller `claude`. Its
steps are the tour's. In a window of the user's own it **narrates**: each request it sends (the tool, its arguments,
the purpose), the gateway's answer exactly as returned, then lines of its own, marked `mock AI`, saying what the
answer shows and what was held back. It never rewrites, shortens or fills in an answer. Where the scenario has the
user act it names the page and the control, then asks the gateway again every POLL_S seconds, for up to WAIT_S, until
the gateway's own answer shows the change (a ticket `released`, the level changed, a `connector-off` refusal, an
answer again), and goes on by itself; it never reads stdin. The calls are demo/script.py's, the walk-through's own
script (INS-18).

`--json` prints the envelope (pda/output.py) instead, with the step's verdicts alone: each answer's status, level and
reason, its counts of placeholders, contact placeholders and made-up values, whether it carried a ticket, the waits
and whether each was seen, pass or not; never a record's text, a ticket's id or a token. Its own fixed lines go to
stderr then, and no answer at all.

**One mock AI at a time** (DR-214): a step, or `--sign-out`, holds an exclusive lock in `build/install/mock-ai/` (an
operating system's lock on `running.lock`, let go when the process ends, however it ends); a second one refuses
(`narrate.running`, exit 2), naming the step that runs. Every step's run keeps its verdicts (what `--json` prints)
in `build/install/mock-ai/last.json`. **The guide never runs a step**: it reads the window's verdicts with
`--last --json`, which runs nothing, opens no connection, asks Docker nothing and holds no record's text (section
9.1, rule 5). `--sign-out` deletes the mock AI's tokens (DR-216).

**Its client is the repository's own and needs no account.** `sign-in` makes a PKCE pair, opens the connector's
`/authorize` for the demo's mock AI (`connector.oauth.DEMO_MOCK`, listed by the dev override's connector alone) in
the user's browser and prints the address, and listens on `127.0.0.1:7406` alone for the callback (the standard
library's `http.server`: the exact path with the `state` checked, anything else a 404 and it listens on, each
connection given READ_S seconds, then closed). The user opens sign-ins on the page,
types the pairing code into the connector's sign-in page in the browser (never into the mock AI) and allows the
card; the code is exchanged at `/token`, once (never sent again after a dropped connection). The tokens are kept in
`build/install/mock-ai/`, locked and the host's own (pda.secret_files, 0600 on POSIX), and never printed; before
each request an access token within REFRESH_S of its lapse is refreshed, once, and the new pair kept. It opens no
connection but to 127.0.0.1 (INS-19).

**It runs against the installer's `ark-demo` alone** (INS-18), refusing (exit 2) unless the engine's own checks pass:
the settings serve the made-up life (as `python -m pda.settings demo-only`), the store carries no own-data mark,
no release copy is in use, the settings' project is `ark-demo` and not the tests' (`ark-test` is refused by name), the
install record ties `ark-demo` to this clone (`record.tie`: the record, `docker compose ls` listing `ark-demo` from this
clone's compose files, every volume's creation time), the line running holds the dev connector and not Funnel
(Funnel replaces the mock AI's connector: `narrate.funnel`), the gateway's health, read through `docker compose
-p ark-demo ... exec -T gateway`, says `"mode": "demo"`, and the running connector publishes one address, on 127.0.0.1
(`docker compose -p ark-demo ... ps`: the address it asks; `narrate.connector-address` otherwise). Its Docker calls are
those reads alone. It never builds, starts,
stops or removes anything, never drives the page, never answers a card and never uses the conformance controls: the
user's side is the user's.

Exit codes: 0 the step passed, 1 it did not (a check failed, a change not seen in time, not signed in, its sign-in
lapsed, the connector did not answer), 2 refused. `--last` exits as the run it reports did (1 while it still runs,
or when there is none); `--sign-out` 0, or 2 while a step runs.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import contextlib
import json
import os
import re
import secrets
import socket
import socketserver
import sys
import time
import urllib.parse
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path

from demo import script

STEPS = ("sign-in", "levels", "ticket", "plate", "ask", "switch")
# Each step's part of demo/script.py, in order (the tour's order is not the scenarios': `ticket` is S1's detail,
# `ask` its words).
WALKS = {
    "levels": ("s2.before", "s2.level", "s2.after"),
    "ticket": ("s1.beyond", "s1.waiting", "s1.card", "s1.released", "s1.collected"),
    "plate": ("s3.errands", "s3.plate"),
    "ask": ("s1.ask",),
    "switch": ("s5.off", "s5.refused", "s5.on", "s5.answered"),
}
CALLER = "claude"
# The demo's mock AI as connector/oauth.py lists it (DEMO_MOCK; demo/tests/test_narrate.py holds the two equal).
CLIENT_ID = "http://localhost/ark-demo/mock-ai"
CALLBACK = "http://127.0.0.1:7406/ark-demo/callback"
SCOPE = "pda offline_access"
WAIT_S = 600               # ten minutes for the user's change on the page, or the browser's sign-in
POLL_S = 10                # between two askings while waiting
READ_S = 5                 # each connection to the callback listener: its request within five seconds
REFRESH_S = 600            # an access token with fewer seconds left is refreshed before the next request
FOLDER = "mock-ai"         # under build/install/: the mock AI's own, locked
TOKENS = (FOLDER, "tokens.json")      # its sign-in's tokens, the host's own (0600)
LOCK = (FOLDER, "running.lock")       # one mock AI at a time: the operating system's lock on this file
HOLDER = (FOLDER, "running.json")     # which step holds the lock (a step's name and the process; no secret)
LAST = (FOLDER, "last.json")          # the last step's verdicts, what --json prints: read by --last
FORMAT = 1
ROOT: Path | None = None   # the clone (None: this repository); the tests point it at a folder of their own
MINE = "mock AI   "        # the mark on every line of its own
PERSON = re.compile(r"\bPerson [A-Z]{1,3}\b")
CONTACT = re.compile(r"\[(?:(?:email|phone|address)(?: \d+)? of (?:Person [A-Z]{1,3}|someone)"
                     r"|an email|a phone|an address)\]")

# Its own words: what the user does (the page and the control), and what an answer shows. Fixed text.
DO = {
    "s1.card": "Now open the card on Approvals: it shows what would leave, to whom and why. Tap Send once.",
    "s2.level.raise": "Now raise Email to basics for the caller claude on the Domains page.",
    "s2.level.other": "Now change Email's level for the caller claude on the Domains page (it is {level} now).",
    "s3.errands": "The errands step had you add “Pick up dry cleaning” for Friday and tick another errand off on the "
                  "Errands page; this asks how the caller sees them.",
    "s5.off": "Now turn Outside access off on the Domains page.",
    "s5.on": "Now turn Outside access on again on the Domains page.",
}
WAITING = "Waiting for the gateway's next answer to show it (up to ten minutes; nothing to type here) ..."
SAID = {
    "summary": "At summary the caller gets counts and patterns: no sender, no subject, no words of a record.",
    "basics": "At basics the caller gets one line per record, people as lettered placeholders, no contact "
              "detail; the words of a message stay at home.",
    "beyond": "Beyond the caller's level: the answer comes at {level}, a placeholder stands where the detail would "
              "be, and a ticket waits for your yes on Approvals.",
    "waiting": "The ticket waits: nothing leaves until you answer its card on the page.",
    "released": "Released on your Send once: this detail, this once.",
    "collected": "Asked again: collected. A released detail is given once.",
    "connector-off": "Refused in fixed words: Outside access is off, for every outside caller at once.",
    "no-access": "At none the caller gets nothing of this domain: refused in fixed words, not even a count.",
    "answered": "Answered again: Outside access is back on.",
    "ask": "The words are the assistant's, from what the caller's levels allow, checked by the gateway before "
           "they left.",
    "errands": "Counts alone: what you typed on the Errands page stays at home.",
    "ticket.after": "You may lower Email back to summary on the Domains page now.",
    "same": "Asked again: the same answer.",
}
SIGN_IN = {
    "start": "Signing in as the outside caller claude, the way claude.ai does: your browser, the pairing code, "
             "your Allow.",
    "first": "Sign-ins must be open: if you have not, tap Open sign-ins under Outside access on the Domains page. "
             "If the sign-in page that opens says sign-ins are shut, reload it once they are open.",
    "do": "In your browser: type the pairing code the Domains page shows into the connector's sign-in page (never "
          "here), then compare the codes on the card on Approvals and tap Allow.",
    "again": "If the browser did not open, open the address above yourself: it stays good while this window waits.",
    "waiting": "Waiting for the browser to come back (up to ten minutes; nothing to type here) ...",
    "back": "The browser came back with a code; exchanging it with the PKCE verifier.",
    "kept": "Signed in: an access token and a refresh token, kept in build/install/mock-ai/ and never shown.",
    "tools": "The connector offers these tools: {tools}.",
}


class _Parser(argparse.ArgumentParser):
    def parse_args(self, args=None, namespace=None):
        found = super().parse_args(args, namespace)
        if sum(bool(x) for x in (found.step, found.last, found.sign_out)) != 1:
            self.error("give one step, or --last, or --sign-out")
        if found.of_step and not found.last:
            self.error("--step goes with --last")
        return found


def parser() -> argparse.ArgumentParser:
    p = _Parser(prog="python -m demo.narrate", description="The narrated mock AI: an outside AI asking the "
                "installer's demo, as the caller claude, over its connector on 127.0.0.1.")
    p.add_argument("step", nargs="?", choices=STEPS, help="the tour's step to play (in a window of the user's own)")
    p.add_argument("--last", action="store_true", help="the last step's verdicts, as its run kept them: runs nothing "
                   "and opens no connection (what a guide runs)")
    p.add_argument("--step", dest="of_step", metavar="STEP", help="with --last: that step's verdicts (one of "
                   + ", ".join(STEPS) + "), as the mock AI's page or its window kept them (runs nothing)")
    p.add_argument("--sign-out", action="store_true", help="delete the mock AI's tokens")
    p.add_argument("--json", action="store_true", help="the verdicts alone, in the envelope")
    return p


# --- what it may run against (INS-18) -----------------------------------------------------------------------------

def ready(clone) -> str:
    """The connector's address on this computer, once every refusal of the module's docstring has passed; an
    engine.Refusal otherwise. Docker: the tie's reads and the gateway's health, nothing else."""
    from pda.install import check, engine, record, start, tour_run

    draft = engine.read_draft(clone)
    current, _ = check.settings_refusals(clone, draft)       # the made-up life, the mark, the copy, ark-demo not ark-test
    seen, _ = start.tied(clone)                              # this install's ark-demo (ark-test refused by name)
    if seen is None or not seen.listed:
        raise engine.Refusal("narrate.demo-down", exit=1, why="compose lists no ark-demo")
    files = {Path(f).name for f in record._config_files(seen.listed)}
    chosen = tour_run.chosen_of(draft)
    if Path(start.FUNNEL).name in files or chosen.get("connect.funnel"):
        raise engine.Refusal("narrate.funnel")
    if Path(start.CONNECTOR_DEV).name not in files or not chosen.get("tour.mock_ai"):
        raise engine.Refusal("narrate.no-mock-ai")
    if not seen.running:
        raise engine.Refusal("narrate.demo-down", exit=1, why=f"compose lists ark-demo as {seen.listed.get('Status')}")
    ln = start.line(chosen, current.loaded)
    mode = start.health(clone, ln)
    if mode != "demo":
        raise engine.Refusal("demo.health", project=record.PROJECT, mode=mode, done="the mock AI asked it nothing")
    return published(clone, ln)


def published(clone, ln) -> str:
    """The address the running connector publishes (`compose ps` of this install's line, a read): one address, on
    127.0.0.1, or a refusal. The settings' port is not trusted for it: the container running is what is asked."""
    from pda.install import engine, start

    found = sorted({p for s in start.states(clone, ln) if s["service"] == "connector" for p in s["published"]})
    host, _, port = found[0].rpartition(":") if len(found) == 1 else ("", "", "")
    if host != "127.0.0.1" or not port.isdigit():
        raise engine.Refusal("narrate.connector-address", published=", ".join(found) or "nothing")
    return f"http://127.0.0.1:{int(port)}"


# --- what it says -------------------------------------------------------------------------------------------------

class Out:
    """The narration (a window's stdout), or with --json its own fixed lines alone on stderr and no answer."""

    def __init__(self, as_json: bool):
        self.as_json = as_json

    def mine(self, text: str) -> None:
        print(f"{MINE} {text}", file=sys.stderr if self.as_json else sys.stdout, flush=True)

    def request(self, text: str) -> None:
        if not self.as_json:
            print(f"mock AI -> {text}", flush=True)

    def answer(self, text: str, who: str = "gateway") -> None:
        """The answer as returned, byte for byte, between two marked lines of its own."""
        if not self.as_json:
            print(f"{who} <- the answer, as returned:", flush=True)
            print(text, flush=True)
            print(f"{who} <- (end of the answer)", flush=True)


def shown_call(tool: str, arguments: dict) -> str:
    return f"{tool}(" + ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in arguments.items()) + ")"


def _made_up() -> list[str]:
    from demo import walkthrough

    global MADE_UP
    if MADE_UP is None:
        MADE_UP = walkthrough.made_up_people()
    return MADE_UP


MADE_UP: list[str] | None = None


def counts(answer) -> dict:
    """An answer's verdicts: its footer's fields and counts, never its text."""
    low = answer.text.casefold()
    return {"tool": answer.tool, "status": answer.field("status"), "level": answer.field("level"),
            "reason": answer.field("reason"), "ticket": bool(answer.field("ticket")),
            "placeholders": len(set(PERSON.findall(answer.body))), "contacts": len(CONTACT.findall(answer.body)),
            "made_up": sum(1 for v in _made_up() if v.casefold() in low)}


def _without_given_at(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.startswith(("given_at: ", "data_as_of: ")))


# --- the checks of each answer: (passed, what it shows, in words) --------------------------------------------------

def check_answer(step_id: str, answer, answers: dict) -> tuple[bool, str]:
    c = counts(answer)
    answered = c["status"] in ("ok", "partial")
    # INS-17: none at summary or basics; an answer naming no level is held to that too (fail closed)
    held = c["level"] == "full" or not c["made_up"]
    if step_id == "s2.before":
        return answered and held, f"mail at {c['level']}"
    if step_id == "s2.after":
        before = answers["s2.before"].field("level")
        if c["reason"] == "no-access":     # Email set to None on the page (DR-391): a change, and nothing given
            return c["status"] == "refused" and not c["made_up"], f"mail at {before}, then at none: nothing given"
        return answered and held and c["level"] not in (None, before), f"mail at {before}, then at {c['level']}"
    if step_id == "s1.beyond":
        return (c["ticket"] and c["reason"] == "beyond-ask" and held and (c["placeholders"] or c["contacts"]) > 0,
                f"a ticket and placeholders, at {c['level']}")
    if step_id in ("s1.waiting", "s1.released", "s1.collected"):
        wanted = step_id.split(".", 1)[1]
        return c["status"] == wanted, f"the ticket says {c['status']}"
    if step_id == "s3.plate":
        return (answered and held and script.ERRAND.casefold() not in answer.text.casefold()
                and any(ch.isdigit() for ch in answer.body)), f"errands at {c['level']}: counts"
    if step_id == "s1.ask":
        return answered and bool(answer.body.strip()) and not c["made_up"], "a worded answer, naming no one"
    if step_id == "s5.refused":
        return c["reason"] == "connector-off", f"refused: {c['reason']}"
    if step_id == "s5.answered":
        return answered and held, "answered again"
    return answered, c["status"] or "no status"


def said_of(step_id: str, answer) -> str:
    """Its own line after an answer: what the answer shows and what was held back."""
    status, level, reason = answer.field("status"), answer.field("level"), answer.field("reason")
    if reason in ("connector-off", "no-access"):
        return SAID[reason]
    if step_id == "s5.answered":
        return SAID["answered"]
    if reason == "beyond-ask":
        return SAID["beyond"].format(level=level)
    if status in ("waiting", "released", "collected"):
        return SAID[status]
    if step_id == "s1.ask":
        return SAID["ask"]
    if step_id == "s3.plate":
        return SAID["errands"]
    return SAID.get(level or "", f"The answer's status: {status}.")


def seen(act: script.Act, answer, answers: dict) -> bool:
    """Whether the gateway's answer shows the user's change (script.SEEN)."""
    if act.seen == "released":
        return answer.field("status") == "released"
    if act.seen == "level":
        level = answer.field("level")
        if answer.field("reason") == "no-access":      # lowered to none: a change, though no level is given
            return True
        return level is not None and level != answers["s2.before"].field("level")
    if act.seen == "connector-off":
        return answer.field("reason") == "connector-off"
    if act.seen == "answered":
        return answer.field("status") in ("ok", "partial")
    return True


# --- the walk -----------------------------------------------------------------------------------------------------

SESSION = None             # conformance.wire.Session (the tests' stand-in replaces it)
sleep = None               # anyio.sleep (the tests' stand-in replaces it)
clock = time.monotonic
# The wall clock, for the tokens' lapse alone (never for the made-up life, which reads no clock: test_life.py).
wall = time.time


async def walk(step: str, session, out: Out, data: dict) -> list:
    """Walks the step's part of the script; the findings (code, values) it ends with."""
    answers: dict = {}
    calls, waits = data.setdefault("calls", []), data.setdefault("waits", [])
    ids = WALKS[step]
    i = 0
    import anyio

    pause = sleep or anyio.sleep
    while i < len(ids):
        item = script.BY_ID[ids[i]]
        if isinstance(item, script.Act):
            if item.seen is None:
                out.mine(DO[item.id])
                i += 1
                continue
            following = script.BY_ID[ids[i + 1]]
            if item.id == "s2.level":
                before = answers["s2.before"].field("level")
                out.mine(DO["s2.level.raise"] if before == "summary" else DO["s2.level.other"].format(level=before))
            else:
                out.mine(DO[item.id])
            out.mine(WAITING)
            deadline, polls, last = clock() + WAIT_S, 0, None
            while True:
                answer = await _ask(session, following, answers, out, last)
                polls += 1
                last = answer.text
                if seen(item, answer, answers):
                    break
                if clock() > deadline:
                    waits.append({"act": item.id, "page": item.page, "control": item.control, "seen": False,
                                  "polls": polls})
                    calls.append({"id": following.id, **counts(answer), "passed": False,
                                  "shows": f"not seen: {script.SEEN[item.seen]}", "polls": polls})
                    return [("narrate.timeout", {"step": step, "waiting_for": script.SEEN[item.seen]})]
                await pause(POLL_S)
            waits.append({"act": item.id, "page": item.page, "control": item.control, "seen": True, "polls": polls})
            answers[following.id] = answer
            _judged(following.id, answer, answers, out, calls, polls)
            i += 2
            continue
        answers[item.id] = answer = await _ask(session, item, answers, out, None)
        _judged(item.id, answer, answers, out, calls, 1)
        i += 1
    if step == "ticket":
        out.mine(SAID["ticket.after"])
    failed = [c["id"] for c in calls if not c["passed"]]
    if failed:
        return [("narrate.failed", {"step": step, "said": f"not as the script says at {', '.join(failed)}"})]
    return [("narrate.passed", {"step": step, "said": f"{len(calls)} answer(s), each as the script says"})]


async def _ask(session, call: script.Call, answers: dict, out: Out, last: str | None):
    arguments = call.arguments({k: a.field("ticket") for k, a in answers.items()})
    out.request(shown_call(call.tool, arguments))
    answer = await session.call(call.tool, **arguments)
    if last is not None and _without_given_at(answer.text) == _without_given_at(last):
        out.mine(SAID["same"])
    else:
        out.answer(answer.text)
    return answer


def _judged(step_id: str, answer, answers: dict, out: Out, calls: list, polls: int) -> None:
    passed, what = check_answer(step_id, answer, answers)
    out.mine(said_of(step_id, answer))
    calls.append({"id": step_id, **counts(answer), "passed": bool(passed), "shows": what, "polls": polls})


# --- the sign-in ----------------------------------------------------------------------------------------------------

def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


class _Callback(http.server.BaseHTTPRequestHandler):
    """The one callback: the exact path, the sign-in's own `state`; anything else a 404, and it keeps waiting. Each
    connection has READ_S seconds (and never past the wait's end) to send its request: one that sends nothing is
    dropped, and the listener goes on."""

    def setup(self):
        self.timeout = max(0.05, min(READ_S, self.server.deadline - clock()))
        super().setup()

    def do_GET(self):                                        # noqa: N802 (http.server's name)
        found = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(found.query)
        if found.path != urllib.parse.urlsplit(CALLBACK).path or query.get("state") != [self.server.state]:
            self._say(404, "Not this sign-in's callback.")
            return
        self.server.found = {"code": (query.get("code") or [None])[0], "error": (query.get("error") or [None])[0]}
        self._say(200, "The mock AI has its answer: you can close this tab.")

    def _say(self, status: int, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:                    # the query holds the code: never logged
        return None


class _Listener(http.server.HTTPServer):
    """http.server's, bound for itself alone: no SO_REUSEADDR (http.server sets it), and SO_EXCLUSIVEADDRUSE on
    Windows, so a port another program holds, or binds after it, is `narrate.callback-taken`, never shared. Its
    name is not looked up (no reverse lookup of 127.0.0.1)."""

    allow_reuse_address = False
    allow_reuse_port = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def listen(state: str) -> http.server.HTTPServer:
    """The callback's listener, on 127.0.0.1 alone, at CALLBACK's port."""
    where = urllib.parse.urlsplit(CALLBACK)
    server = _Listener(("127.0.0.1", where.port), _Callback)
    server.state, server.found, server.deadline = state, None, clock() + WAIT_S
    return server


def wait_callback(server: http.server.HTTPServer) -> dict | None:
    """The callback's answer, or None once WAIT_S has passed: each wait for a connection a second at most, each
    connection READ_S seconds at most, never past the deadline."""
    server.deadline = clock() + WAIT_S
    try:
        while server.found is None:
            left = server.deadline - clock()
            if left <= 0:
                break
            server.timeout = min(1.0, left)
            server.handle_request()
    finally:
        server.server_close()
    return server.found


# --- its tokens -----------------------------------------------------------------------------------------------------

def tokens_path(clone) -> Path:
    return Path(clone.install, *TOKENS)


def keep_tokens(clone, found: dict) -> None:
    """The tokens, locked, in build/install/mock-ai/ (its own folder, locked too): the host's own, never a container's
    group's (0600 on POSIX). secret_files.Unsafe when the folder or the file could be changed by another account."""
    from pda import secret_files

    kept = {"access_token": found["access_token"], "refresh_token": found.get("refresh_token"),
            "expires_at": int(wall()) + int(found.get("expires_in") or 0)}
    secret_files.write(tokens_path(clone), json.dumps(kept), own_folder=True, encoding="ascii", shared=False)


def read_tokens(clone) -> dict | None:
    """The kept tokens, or None (none kept, or not readable as tokens); secret_files.Unsafe when the folder or the
    file could be changed by another account (then nothing is read)."""
    from pda import secret_files

    try:
        text = secret_files.read(tokens_path(clone))
        found = json.loads(text) if text else None
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) and isinstance(found.get("access_token"), str) else None


def lapses_soon(clone) -> bool:
    found = read_tokens(clone)
    return found is None or int(found.get("expires_at") or 0) - REFRESH_S <= wall()


def _form(raw, url: str, fields: dict):
    """A POST to /token: sent once, never again after a dropped connection (a code or a refresh token it carries
    may have been spent already)."""
    return raw.send("POST", url, body=urllib.parse.urlencode(fields).encode(),
                    headers={"Content-Type": "application/x-www-form-urlencoded"}, paced=False, retry_dropped=False)


def access_token(raw, connector: str, clone) -> str | None:
    """The kept access token, refreshed first (once, and the new pair kept) when fewer than REFRESH_S seconds are
    left of it; None when none is kept or the refresh is refused (the spent refresh token is never sent again)."""
    found = read_tokens(clone)
    if found is None:
        return None
    if int(found.get("expires_at") or 0) - REFRESH_S > wall():
        return found["access_token"]
    if not isinstance(found.get("refresh_token"), str):
        return None
    answer = _form(raw, connector + "/token", {"grant_type": "refresh_token", "refresh_token": found["refresh_token"],
                                               "client_id": CLIENT_ID, "resource": connector + "/mcp"})
    try:
        fresh = json.loads(answer.body) if answer.status == 200 else None
    except ValueError:
        fresh = None
    if not isinstance(fresh, dict) or not isinstance(fresh.get("access_token"), str):
        return None
    keep_tokens(clone, fresh)
    return fresh["access_token"]


def sign_in(raw, connector: str, clone, out: Out, data: dict) -> list:
    out.mine(SIGN_IN["start"])
    verifier, challenge = pkce()
    state = secrets.token_urlsafe(16)
    try:
        server = listen(state)
    except OSError as exc:
        return [("narrate.callback-taken", {"address": CALLBACK, "why": type(exc).__name__})]
    query = {"response_type": "code", "client_id": CLIENT_ID, "redirect_uri": CALLBACK, "state": state,
             "code_challenge": challenge, "code_challenge_method": "S256", "resource": connector + "/mcp",
             "scope": SCOPE}
    address = connector + "/authorize?" + urllib.parse.urlencode(query)
    out.mine(SIGN_IN["first"])
    out.mine(f"Opening the connector's sign-in page in your browser: {address}")
    data["opened"] = bool(webbrowser.open(address))
    out.mine(SIGN_IN["do"])
    out.mine(SIGN_IN["again"])
    out.mine(SIGN_IN["waiting"])
    found = wait_callback(server)
    if found is None:
        return [("narrate.timeout", {"step": "sign-in", "waiting_for": "the browser's return from the sign-in"})]
    if found.get("error") or not found.get("code"):
        data["refused"] = found.get("error") or "no code"
        return [("narrate.declined", {"error": str(found.get("error") or "no code")[:40]})]
    out.mine(SIGN_IN["back"])
    out.request(f"POST {connector}/token (the code and the PKCE verifier)")
    answer = _form(raw, connector + "/token", {"grant_type": "authorization_code", "code": found["code"],
                                               "redirect_uri": CALLBACK, "client_id": CLIENT_ID,
                                               "code_verifier": verifier, "resource": connector + "/mcp"})
    try:
        tokens = json.loads(answer.body) if answer.status == 200 else None
    except ValueError:
        tokens = None
    if not isinstance(tokens, dict) or not isinstance(tokens.get("access_token"), str):
        return [("narrate.failed", {"step": "sign-in", "said": f"the token request was refused (HTTP {answer.status})"})]
    keep_tokens(clone, tokens)
    data["signed_in"] = True
    out.mine(SIGN_IN["kept"])
    return []


# --- one mock AI at a time, and its verdicts kept (DR-214) -----------------------------------------------------------

class Held(Exception):
    """Another mock AI holds the lock: its step's name."""

    def __init__(self, step: str):
        super().__init__(step)
        self.step = step


def _lock(fd: int) -> bool:
    """The operating system's exclusive lock on the open file `fd`, without waiting: True when taken. It is let go
    when the file is closed or the process ends, however it ends, so a crashed run never blocks the next."""
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


def _holder(clone) -> str:
    from pda import secret_files

    try:
        found = json.loads(secret_files.read(Path(clone.install, *HOLDER)) or "{}")
    except (OSError, ValueError, secret_files.Unsafe):
        found = {}
    step = found.get("step") if isinstance(found, dict) else None
    return step if step in (*STEPS, "sign-out", "page") else "a step"


def running(clone) -> str | None:
    """The step a mock AI is running now, or None: the lock tried and let go at once (the file is never made)."""
    path = Path(clone.install, *LOCK)
    try:
        fd = os.open(path, os.O_RDWR) if path.is_file() else None
    except OSError:
        fd = None
    if fd is None:
        return None
    try:
        if _lock(fd):
            _unlock(fd)
            return None
        return _holder(clone)
    finally:
        os.close(fd)


@contextlib.contextmanager
def one_at_a_time(clone, what: str, check_folder: bool = True):
    """Holds the lock for `what` (a step, or "sign-out"); Held when another mock AI holds it. `check_folder`: the
    folder made locked, or secret_files.Unsafe (`--sign-out` deletes the tokens whatever the folder)."""
    from pda import secret_files

    folder = Path(clone.install, FOLDER)
    if check_folder:
        secret_files.locked_folder(folder)
    else:
        folder.mkdir(parents=True, exist_ok=True)
    fd = os.open(Path(clone.install, *LOCK), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if not _lock(fd):
            raise Held(_holder(clone))
        try:
            secret_files.write(Path(clone.install, *HOLDER), json.dumps({"step": what, "pid": os.getpid()}),
                               own_folder=check_folder, shared=False)
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)


def keep_last(clone, step: str, state: str, found: list | None = None, data: dict | None = None,
              exit_code: int | None = None) -> None:
    """The step's verdicts, as --json prints them (its findings' codes and values, its data, its exit), for --last;
    while it runs, `state` "running" alone."""
    from pda import secret_files

    kept = {"format": FORMAT, "step": step, "state": state, "at": int(wall())}
    if state == "done":
        kept.update(findings=[[code, values] for code, values in found], data=data, exit=exit_code)
    secret_files.write(Path(clone.install, *LAST), json.dumps(kept), shared=False)


def last(clone) -> tuple[list, dict, int | None]:
    """The window's last verdicts (`--last`): read from last.json alone. Nothing is run, no connection opened and
    Docker never asked."""
    found, data, exit_code, _ = _last(clone)
    return found, data, exit_code


def _last(clone) -> tuple[list, dict, int | None, str | None]:
    """`last`, and the step whose verdicts last.json keeps (None: none kept)."""
    from pda import secret_files
    from pda.install import codes

    folder = Path(clone.install, FOLDER)
    if not folder.is_dir():
        return [("narrate.no-last", {"why": "no step has run here"})], {"last": True}, 1, None
    try:
        kept = json.loads(secret_files.read(Path(clone.install, *LAST)) or "null")
    except (OSError, ValueError):
        kept = None
    if not isinstance(kept, dict) or kept.get("format") != FORMAT or kept.get("step") not in STEPS:
        return [("narrate.no-last", {"why": "no step's verdicts are kept"})], {"last": True}, 1, None
    step, at = kept["step"], kept.get("at")
    if kept.get("state") != "done":
        now = running(clone)
        if now is not None:
            return [("narrate.in-progress", {"step": now})], {"last": True, "step": now}, 1, now
        return [("narrate.interrupted", {"step": step})], {"last": True, "step": step, "at": at}, 1, step
    try:
        found = [(str(code), dict(values)) for code, values in kept["findings"]]
        for code, values in found:
            codes.finding(code, **values)             # each registered, its values its template's
        data, exit_code = dict(kept["data"]), int(kept["exit"])
    except (KeyError, TypeError, ValueError, IndexError):
        return [("narrate.no-last", {"why": "the kept verdicts cannot be read"})], {"last": True}, 1, None
    return found, {**data, "last": True, "at": at}, exit_code, step


@dataclass(frozen=True)
class Verdict:
    """One step's verdicts as the tour's gate reads them (DR-325; the states of docs/designs/mock-ai-page.md, section
    5): `state` is passed, failed, none, in-progress or interrupted; `code` and `values` the finding that says why
    (None when passed or none); `at` when they were kept (seconds since the epoch), or None when the source keeps no
    time: the gate then holds to the state alone."""
    step: str
    state: str
    code: str | None = None
    values: dict = field(default_factory=dict)
    at: int | None = None


def verdicts_of(clone, step: str) -> Verdict:
    """The verdicts of one step of the mock AI, wherever they are kept: the one function the tour's gate reads
    (DR-325). The mock AI's page keeps each step's verdicts apart (demo/mockai.py, `verdicts.json`; docs/designs/
    mock-ai-page.md, section 5); the window's last.json (`--last`) keeps the last step run. The newer of the two for
    this step is its verdicts (the page's when both were kept at once); none when neither has this step. Nothing is
    run, no connection opened and Docker never asked."""
    page, window = _page_verdict(clone, step), _window_verdict(clone, step)
    if page is None:
        return window
    if window.state == "none" or window.at is None or (page.at or 0) >= window.at:
        return page
    return window


def _page_entry(clone, step: str) -> dict | None:
    from demo import mockai

    entry = mockai.read_verdicts(clone)["steps"].get(step)
    return entry if isinstance(entry, dict) and entry.get("state") in PAGE_STATES else None


PAGE_STATES = ("passed", "failed", "in-progress")
ON_THE_PAGE = "narrate.on-the-page"     # a step under way on the mock AI's page (demo/mockai.py keeps it)


def _page_verdict(clone, step: str) -> Verdict | None:
    """The page's verdicts for the step (verdicts.json), or None: none kept, or not readable as verdicts."""
    from pda.install import codes

    entry = _page_entry(clone, step)
    if entry is None:
        return None
    try:
        code, values = entry["findings"][0]
        codes.finding(str(code), **dict(values))          # registered, its values its template's
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    at = entry.get("at") if isinstance(entry.get("at"), int) else None
    return Verdict(step, entry["state"], str(code), dict(values), at=at)


def _window_verdict(clone, step: str) -> Verdict:
    """The window's verdicts (last.json) when its step is this one; none otherwise."""
    from pda.install import codes

    found, data, exit_code, kept = _last(clone)
    if kept != step:
        return Verdict(step, "none")
    at = data.get("at") if isinstance(data.get("at"), int) else None
    first = found[0] if found else (None, {})
    if first[0] == "narrate.in-progress":
        return Verdict(step, "in-progress", *first, at=at)
    if first[0] == "narrate.interrupted":
        return Verdict(step, "interrupted", *first, at=at)
    if exit_code == 0:
        return Verdict(step, "passed", at=at)
    failing = next(((c, v) for c, v in found if codes.REGISTRY[c].level == "fail"), first)
    return Verdict(step, "failed", failing[0], dict(failing[1]), at=at)


def page_state(clone) -> str:
    """Whether the mock AI's page runs: `running` (it holds the lock), `stopped` (it was the last to hold it), or
    `none` (it was not). The lock tried and let go at once, and the holder file read: nothing else."""
    if running(clone) == "page":
        return "running"
    return "stopped" if _holder(clone) == "page" else "none"


def last_of_step(clone, step: str) -> tuple[list, dict, int | None]:
    """`--last --step STEP`: that step's verdicts, as `verdicts_of` reads them (the page's verdicts.json, or the
    window's last.json), with whether the page runs. Nothing is run, no connection opened and Docker never asked."""
    v = verdicts_of(clone, step)
    data: dict = {"last": True, "step": step, "state": v.state, "at": v.at, "page": page_state(clone)}
    entry = _page_entry(clone, step)
    if entry is not None and v.state == entry["state"] and v.at == entry.get("at"):
        data["calls"] = entry.get("calls") or []
    if v.state == "none":
        found = [("narrate.no-last", {"why": f"none are kept for {step}"})]
    elif v.code:
        found = [(v.code, v.values)]
    else:
        found = [("narrate.passed", {"step": step, "said": "its verdicts passed"})]
    return found, data, 0 if v.state == "passed" else 1


def sign_out(clone) -> tuple[list, dict, int | None]:
    """`--sign-out`: the tokens deleted. The connector has no revocation endpoint (its revocation is the user's, on
    the page: Sign every outside client out), so the tokens it issued lapse there; with the copy here gone, no one
    holds them."""
    data: dict = {"caller": CALLER}
    if not Path(clone.install, FOLDER).is_dir():
        data["deleted"] = False
        return [("narrate.sign-out", {"said": "it held no tokens"})], data, 0
    with one_at_a_time(clone, "sign-out", check_folder=False):
        path = tokens_path(clone)
        had = path.exists() or path.is_symlink()
        for each in (path, path.with_name(path.name + ".new")):
            if each.exists() or each.is_symlink():
                each.unlink()
    data["deleted"] = had
    said = ("its tokens were deleted from build/install/mock-ai/; the connector has no revocation endpoint, so they "
            "lapse there (the access token within an hour), or end at once with Sign every outside client out on "
            "the Domains page" if had else "it held no tokens")
    return [("narrate.sign-out", {"said": said})], data, 0


# --- the command ----------------------------------------------------------------------------------------------------

class Lapsed(Exception):
    """The access token lapsed in the middle of a step, or its refresh was refused."""


class _Asking:
    """The step's MCP session. Before each request, an access token within REFRESH_S of its lapse is refreshed (once:
    the spent refresh token is never sent again) and the session opened again with the new one; a refresh refused
    is Lapsed."""

    def __init__(self, raw, connector: str, clone, step: str):
        self.raw, self.connector, self.clone, self.step = raw, connector, clone, step
        self.stack: contextlib.AsyncExitStack | None = None
        self.s = None
        self.opened = 0

    async def open(self, token: str) -> None:
        from conformance import wire

        await self.close()
        self.stack = contextlib.AsyncExitStack()
        made = (SESSION or wire.Session)(self.connector, token, CALLER, f"narrate-{self.step}", wire.Pace(), [])
        self.s = await self.stack.enter_async_context(made.open())
        self.opened += 1

    async def close(self) -> None:
        stack, self.stack = self.stack, None
        if stack is not None:
            await stack.aclose()

    async def tools(self) -> list[str]:
        return await self.s.tools()

    async def call(self, tool: str, **arguments):
        if lapses_soon(self.clone):
            import anyio

            token = await anyio.to_thread.run_sync(access_token, self.raw, self.connector, self.clone)
            if token is None:
                raise Lapsed()
            await self.open(token)
        return await self.s.call(tool, **arguments)


async def _session_steps(step: str, raw, connector: str, clone, token: str, out: Out, data: dict) -> list:
    asking = _Asking(raw, connector, clone, step)
    await asking.open(token)
    try:
        if step == "sign-in":
            out.request("tools/list")
            tools = await asking.tools()
            data["tools"] = len(tools)
            out.mine(SIGN_IN["tools"].format(tools=", ".join(tools)))
            return [("narrate.passed", {"step": step, "said": f"signed in as {CALLER}, {len(tools)} tools offered"})]
        return await walk(step, asking, out, data)
    finally:
        await asking.close()


def run(step: str, as_json: bool, clone) -> tuple[list, dict, int | None]:
    """(findings, data, exit or None for the findings' own): the refusals first, then the step."""
    import anyio

    from conformance import wire
    from pda import secret_files

    connector = ready(clone)
    out = Out(as_json)
    data: dict = {"step": step, "caller": CALLER, "connector": connector}
    raw = wire.Raw(wire.Pace())
    found: list = []
    if step == "sign-in":
        found = sign_in(raw, connector, clone, out, data)
        if found:
            return found, data, None
    token = access_token(raw, connector, clone)
    if token is None:
        return [("narrate.signed-out", {})], data, None
    try:
        found = anyio.run(_session_steps, step, raw, connector, clone, token, out, data)
    except Exception as exc:                 # noqa: BLE001 (the connector or the gateway did not answer: said)
        unsafe = _within(exc, lambda e: isinstance(e, secret_files.Unsafe))
        if unsafe is not None:
            raise unsafe from None
        if _within(exc, lambda e: isinstance(e, Lapsed) or _status(e) == 401) is not None:
            return [("narrate.lapsed", {"step": step})], data, None
        return [("narrate.unanswered", {"address": connector, "why": _why(exc)})], data, None
    return found, data, None


def _status(exc: BaseException) -> int | None:
    response = getattr(exc, "response", None)
    return getattr(response, "status_code", None)


def _within(exc: BaseException, wanted, depth: int = 0) -> BaseException | None:
    """The first exception `wanted` holds true of, in `exc`, its groups (anyio's task groups), causes and contexts."""
    if exc is None or depth > 20:
        return None
    if wanted(exc):
        return exc
    for inner in (*getattr(exc, "exceptions", ()), exc.__cause__, exc.__context__):
        found = _within(inner, wanted, depth + 1) if inner is not None else None
        if found is not None:
            return found
    return None


def _why(exc: BaseException) -> str:
    while getattr(exc, "exceptions", None):         # an exception group (anyio's task group)
        exc = exc.exceptions[0]
    return type(exc).__name__


def _played(args, clone) -> tuple[list, dict, int | None]:
    """A step, run under the lock with its verdicts kept for --last; a second one refused (`narrate.running`)."""
    from pda import secret_files
    from pda.install import engine, record

    with one_at_a_time(clone, args.step):
        keep_last(clone, args.step, "running")
        data: dict = {"step": args.step, "caller": CALLER}
        exit_code = None
        try:
            found, data, exit_code = run(args.step, args.json, clone)
        except engine.Refusal as exc:
            found, exit_code = [(exc.code, exc.values)], exc.exit
        except record.Unknown as exc:
            found, exit_code = [("install.unknown", {"project": record.PROJECT, "why": str(exc)})], 2
        except secret_files.Unsafe as exc:
            found, exit_code = [("narrate.unsafe", {"why": str(exc)[:200]})], 2
        code = exit_code if exit_code is not None else _exit_of(found)
        keep_last(clone, args.step, "done", found, data, code)
        return found, data, code


def _exit_of(found: list) -> int:
    from pda.install import codes

    return 1 if any(codes.REGISTRY[code].level == "fail" for code, _ in found) else 0


def main(argv: list[str] | None = None) -> int:
    from pda import output, secret_files
    from pda.install import codes, engine, manifest

    args = parser().parse_args(argv)
    if args.of_step and args.of_step not in STEPS:             # checked here: a guide writes it as STEP
        parser().error(f"--step: one of {', '.join(STEPS)}")
    clone = engine.Clone(ROOT)
    what = args.step or ((f"--last --step {args.of_step}" if args.of_step else "--last") if args.last
                         else "--sign-out")
    data: dict = {"step": args.step, "caller": CALLER}
    exit_code = None
    try:
        if args.last and args.of_step:
            found, data, exit_code = last_of_step(clone, args.of_step)
        elif args.last:
            found, data, exit_code = last(clone)
        elif args.sign_out:
            found, data, exit_code = sign_out(clone)
        else:
            found, data, exit_code = _played(args, clone)
    except Held as exc:
        found, exit_code = [("narrate.running", {"step": exc.step})], 2
    except secret_files.Unsafe as exc:
        found, exit_code = [("narrate.unsafe", {"why": str(exc)[:200]})], 2
    findings = [codes.finding(code, **values) for code, values in found]
    steps = [{"say": f"{f['message']}: {f['fix'].get('say') or f['fix'].get('run')}",
              **({"run": f["fix"]["run"]} if "run" in f["fix"] else {})}
             for f in findings if f["level"] == "fail" and f["fix"] and f["fix"]["by"] == "user"]
    code = exit_code if exit_code is not None else (1 if any(f["level"] == "fail" for f in findings) else 0)
    env = output.envelope(f"demo.narrate {what}", findings, data=data, user_steps=steps, exit=code,
                          manifest=manifest.MANIFEST_VERSION)
    if args.json:
        return output.emit(env)
    for f in findings:
        stream = sys.stderr if code == 2 else sys.stdout
        print(f"{MINE} {f['level']}: {f['message']}", file=stream)
        if f["fix"]:
            print(f"{MINE}   fix ({f['fix']['by']}): {f['fix'].get('run') or f['fix'].get('say')}", file=stream)
    return code


if __name__ == "__main__":
    sys.exit(main())
