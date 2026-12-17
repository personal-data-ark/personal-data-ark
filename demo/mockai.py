"""The mock AI's page (docs/designs/mock-ai-page.md, DR-310): the demo's outside AI in a browser window beside the
Ark's page.

    python -m demo.mockai [--no-browser]

Run once, in a window of the user's own, for the whole tour. It serves one page on `127.0.0.1:7406`, the address
the mock AI already listens on for its sign-in's callback, opens the browser on it and keeps running until the
window is closed, Ctrl+C is pressed or **Stop** is pressed on the page. On the page the user signs the mock AI in
(the real sign-in, unchanged: DR-215, DR-216), picks one of the tour's steps and sends its questions (the calls of
demo/script.py, unchanged), or types a question of their own; each answer is shown whole, as the gateway gave it,
under a line saying what crossed (worked out by code from the gateway's own footer, never by a model). Nothing
waits on a timer: where the scenario has the user act on the Ark's page, the page names the page and the control,
and the user asks again when ready.

It is narrate's client, not a second one: the checks of each answer (`narrate.check_answer`, `counts`, `said_of`),
the refusals it runs against (`narrate.ready`: the installer's `ark-demo` alone, INS-18), the client and its callback
(`connector.oauth.DEMO_MOCK`, INS-19), the tokens (`build/install/mock-ai/tokens.json`) and the one-at-a-time lock
(DR-214) are demo/narrate.py's, imported.

**Verdicts, per step** (section 5): each send keeps that step's verdicts in `build/install/mock-ai/verdicts.json`
(DR-212's shape: per answer its tool, status, level, reason, whether a ticket came, the counts, pass or not; never
an answer's text, a ticket's id or a token) and the step's state: `passed` once each of the step's script calls has
an answer that passed, in the script's order; `in-progress` while some are missing; `failed` when an answer failed
its check. Free questions are counted (how many, at which levels, how many refused), never listed, and never decide
a step. The guide reads a step's verdicts with `python -m demo.narrate --last --json --step STEP` (and the tour's
gate with `narrate.verdicts_of`), which runs nothing.

**Safety** (section 6). Bound to 127.0.0.1 alone. A fresh random key per run, in the address's fragment (never in
a request line, a log or a referrer), sent by the page's script in a header on every API call: without it, or with
another, a bare 403 before any route. The `Host` must be this address's (127.0.0.1 or localhost, this port); a
`POST` must carry this address's `Origin` and a JSON body. Every response carries a strict Content-Security-Policy,
`Referrer-Policy: same-origin` (never `no-referrer`, DR-307), `X-Frame-Options: DENY`, `nosniff` and `no-store`.
Answers live in this process's memory and the browser tab alone: never written to disk, never logged, never on
stdout or stderr. The API never returns a token.

Exit codes: 0 stopped, 2 refused (the refusals of narrate.ready, another mock AI running, the port taken).
"""

from __future__ import annotations

import argparse
import contextlib
import hmac
import http.server
import json
import secrets
import socketserver
import sys
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

from demo import narrate, script

STATIC = Path(__file__).with_name("mockai")
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/mockai.js": ("mockai.js", "text/javascript; charset=utf-8"),
         "/mockai.css": ("mockai.css", "text/css; charset=utf-8")}
KEY_HEADER = "X-Mock-AI-Key"
VERDICTS = (narrate.FOLDER, "verdicts.json")     # each step's latest verdicts, and the free questions counted
FORMAT = 1
BODY_MAX = 8192            # a request's JSON body, at most
QUESTION_MAX = 500         # a typed question's characters, at most
READ_S = 30                # each connection: its request within thirty seconds
FREE_PURPOSE = "the demo's mock AI, a question the user typed"
FREE_TOOLS = ("ask", "get_details")
DOMAINS = ("mail", "calendar", "errands")       # gateway.DOMAINS
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                               "img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "Referrer-Policy": "same-origin",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}

# The page's steps, in the tour's order: each with its questions (a script call's id, worded as the user asks it)
# and what the user does on the Ark's page between them (narrate.DO's words). The calls sent are the script's.
PAGE_STEPS = ("levels", "ticket", "plate", "ask", "switch")
TITLES = {"levels": "Levels", "ticket": "Ticket", "plate": "Plate", "ask": "Ask in words", "switch": "Switch"}
QUESTIONS = {
    "levels": (("s2.before", "Who wrote to me this week?"),),
    "ticket": (("s1.beyond", "What's Person A's email address?"), ("collect", "Collect with its ticket")),
    "plate": (("s3.plate", "What's on my plate?"),),
    "ask": (("s1.ask", script.S1_QUESTION),),
    "switch": (("s5.refused", "What's on my calendar this week?"),),
}
ACTS = {
    "levels": ("Send the question once. " + narrate.DO["s2.level.raise"] + " Then press Ask again and compare.",),
    "ticket": ("Send the question: the answer carries a ticket. Press Collect with its ticket: it waits.",
               narrate.DO["s1.card"] + " Then press Collect with its ticket twice: released, then collected."),
    "plate": (narrate.DO["s3.errands"],),
    "ask": ("The assistant words this answer from what the caller's levels allow.",),
    "switch": ("Send the question once. " + narrate.DO["s5.off"] + " Then press Ask again: refused.",
               narrate.DO["s5.on"] + " Then press Ask again: answered."),
}
# What a step still waits for, in words (its state in-progress)
STILL = {
    "levels": {"first": "its question, sent once", "s2.after": script.SEEN["level"]},
    "ticket": {"first": "its question, with a ticket", "s1.released": script.SEEN["released"],
               "s1.collected": "the ticket says collected"},
    "plate": {"first": "its question"},
    "ask": {"first": "its question"},
    "switch": {"s5.refused": script.SEEN["connector-off"], "s5.answered": script.SEEN["answered"]},
}
FIRST = {"levels": "s2.before", "ticket": "s1.beyond", "plate": "s3.plate", "ask": "s1.ask"}
# The connector's own words while Outside access is off (connector/guard.py's OFF, held equal by a test): its guard
# answers anything but a tool call with them, so a question's session does not open and the gateway is never asked.
SWITCHED_OFF = ("This connector is switched off: its owner turned outside access off. Nothing is answered through it "
                "until they turn it on again.")
SAY = {
    "start": "The mock AI's page: open it in your browser, beside the Ark's page.",
    "again": "If the browser did not open, open the address above yourself. Keep this window open for the tour; "
             "close it, press Ctrl+C or press Stop on the page when you are done.",
    "signed-in": "Signed in as claude.",
    "signed-out": "Signed out.",
    "declined": "The sign-in came back refused.",
    "stopped": "The mock AI's page has stopped.",
}
SIGN_IN_SAY = {
    "signed-out": "Not signed in. Press Sign in.",
    "waiting": "Waiting for the connector's sign-in page in the other tab: open sign-ins on Domains, type the pairing "
               "code the Domains page shows into the sign-in page, then compare the codes on the card on Approvals "
               "and tap Allow.",
    "signed-in": "Signed in as claude.",
    "declined": "The sign-in came back refused ({error}): if sign-ins were shut, the code was wrong, the request "
                "ended or the card was refused, press Sign in to try again.",
    "failed": "The sign-in did not finish ({why}): press Sign in to try again.",
}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m demo.mockai", description="The mock AI's page: the demo's outside "
                                "AI in a browser window beside the Ark's page, as the caller claude.")
    p.add_argument("--no-browser", action="store_true", help="print the page's address without opening a browser")
    return p


# --- the verdicts, per step (section 5) ------------------------------------------------------------------------------

def verdicts_path(clone) -> Path:
    return Path(clone.install, *VERDICTS)


def read_verdicts(clone) -> dict:
    """verdicts.json, or a fresh one (none kept, or not readable): {format, steps: {step: entry}, free: counts}."""
    from pda import secret_files

    try:
        kept = json.loads(secret_files.read(verdicts_path(clone)) or "null")
    except (OSError, ValueError, secret_files.Unsafe):
        kept = None
    if not isinstance(kept, dict) or kept.get("format") != FORMAT or not isinstance(kept.get("steps"), dict):
        return {"format": FORMAT, "steps": {}, "free": {"count": 0, "levels": {}, "refused": 0}}
    kept.setdefault("free", {"count": 0, "levels": {}, "refused": 0})
    return kept


def write_verdicts(clone, kept: dict) -> None:
    from pda import secret_files

    secret_files.write(verdicts_path(clone), json.dumps(kept), shared=False)


def held_back(call: dict) -> bool:
    """INS-17: no made-up name or contact below full (an answer naming no level is held to that too). A released
    or collected ticket's answer carries the detail released by the user's Send once: not counted against it."""
    return call["level"] == "full" or not call["made_up"] or call["id"] in ("s1.released", "s1.collected")


def state_of(step: str, calls: list) -> tuple[str, str]:
    """(state, what in words) of a step's answers on the page, in order: passed, in-progress or failed."""
    if not calls:
        return "none", ""
    if any(not held_back(c) for c in calls):
        bad = next(c["id"] for c in calls if not held_back(c))
        return "failed", f"a made-up name or contact below full at {bad}"
    first = FIRST.get(step)
    firsts = [c for c in calls if c["id"] == first]
    if first and firsts and not firsts[-1]["passed"]:
        return "failed", f"not as the script says at {first}"
    if first and not firsts:
        return "in-progress", STILL[step]["first"]
    if step in ("plate", "ask"):
        return "passed", f"{len(calls)} answer(s) on the page, each as the script says"
    if step == "levels":
        if any(c["id"] == "s2.after" and c["passed"] for c in calls):
            return "passed", "mail at one level, then at another, on the page"
        return "in-progress", STILL[step]["s2.after"]
    if step == "ticket":
        after = calls[max(i for i, c in enumerate(calls) if c["id"] == first) + 1:]
        released = next((i for i, c in enumerate(after) if c["id"] == "s1.released" and c["passed"]), None)
        if released is None:
            return "in-progress", STILL[step]["s1.released"]
        if not any(c["id"] == "s1.collected" and c["passed"] for c in after[released + 1:]):
            return "in-progress", STILL[step]["s1.collected"]
        return "passed", "a ticket, released on Send once, then collected, on the page"
    # switch
    refused = next((i for i, c in enumerate(calls) if c["id"] == "s5.refused" and c["passed"]), None)
    if refused is None:
        return "in-progress", STILL[step]["s5.refused"]
    if not any(c["id"] == "s5.answered" and c["passed"] for c in calls[refused + 1:]):
        return "in-progress", STILL[step]["s5.answered"]
    return "passed", "refused while Outside access was off, answered once it was on, on the page"


def finding_of(step: str, state: str, said: str) -> tuple[str, dict]:
    if state == "passed":
        return "narrate.passed", {"step": step, "said": said}
    if state == "failed":
        return "narrate.failed", {"step": step, "said": said}
    return narrate.ON_THE_PAGE, {"step": step, "waiting_for": said}


def kept_step(clone, step: str, calls: list) -> dict:
    """The step's verdicts, kept in verdicts.json and as the last thing the mock AI did (last.json, for --last): no
    answer's text, no ticket's id, no token."""
    state, said = state_of(step, calls)
    code, values = finding_of(step, state, said)
    entry = {"state": state, "at": int(narrate.wall()), "calls": calls, "findings": [[code, values]]}
    kept = read_verdicts(clone)
    kept["steps"][step] = entry
    write_verdicts(clone, kept)
    narrate.keep_last(clone, step, "done", [(code, values)], {"step": step, "caller": narrate.CALLER, "page": True,
                                                             "calls": calls}, 0 if state == "passed" else 1)
    return entry


def start_again(clone, step: str) -> None:
    """The step's verdicts cleared: in verdicts.json, and last.json too when it holds this step (so the tour's gate,
    which reads the newer of the two, sees none)."""
    kept = read_verdicts(clone)
    kept["steps"].pop(step, None)
    write_verdicts(clone, kept)
    if narrate._last(clone)[3] == step:
        Path(clone.install, *narrate.LAST).unlink(missing_ok=True)


def count_free(clone, verdict: dict) -> None:
    kept = read_verdicts(clone)
    free = kept["free"]
    free["count"] = int(free.get("count") or 0) + 1
    if verdict["status"] == "refused":
        free["refused"] = int(free.get("refused") or 0) + 1
    level = verdict["level"] or "none"
    free.setdefault("levels", {})[level] = int(free["levels"].get(level) or 0) + 1
    write_verdicts(clone, kept)


# --- what crossed: worked out by code from the gateway's answer --------------------------------------------------------

def _utf16(text: str, i: int) -> int:
    """A Python index as the browser's string index (UTF-16 code units)."""
    return len(text[:i].encode("utf-16-le")) // 2


def marks(text: str) -> list:
    """[start, end, kind] of each placeholder and the ticket in the answer, in the browser's string indices: marks
    the page places around the gateway's own text, never changing it."""
    from gateway import words

    found = [(m.start(), m.end(), "contact placeholder") for m in narrate.CONTACT.finditer(text)]
    found += [(m.start(), m.end(), "placeholder") for m in narrate.PERSON.finditer(text)
              if not any(s <= m.start() < e for s, e, _ in found)]
    footer = text.rfind("\n" + words.FOOTER_LINE + "\n")
    if footer >= 0:
        at = text.find("\nticket: ", footer)
        if at >= 0:
            start = at + len("\nticket: ")
            end = text.find("\n", start)
            found.append((start, len(text) if end < 0 else end, "ticket"))
    return [[_utf16(text, s), _utf16(text, e), kind] for s, e, kind in sorted(found)]


def crossed(answer, ms: int) -> dict:
    c = narrate.counts(answer)
    return {"tool": c["tool"], "status": c["status"], "level": c["level"], "reason": c["reason"],
            "ticket": c["ticket"], "placeholders": c["placeholders"], "contacts": c["contacts"], "ms": ms}


COMPARED = (("level", "level"), ("status", "status"), ("reason", "reason"), ("placeholders", "people"),
            ("contacts", "contacts"), ("ticket", "ticket"))


def compare(before: dict | None, now: dict) -> str | None:
    """What changed in what crossed, since the last answer to the same question, in a line."""
    if before is None:
        return None
    changed = [f"{word}: {before[k]} -> {now[k]}" for k, word in COMPARED if before.get(k) != now.get(k)]
    return "; ".join(changed) if changed else "the same as the last answer"


class SwitchedOff:
    """The connector's refusal while Outside access is off, read as an answer is (conformance.wire.Result): its own
    words whole, and the reason the gateway gives a tool call it refuses for the same switch."""

    def __init__(self, tool: str, arguments: dict):
        self.tool, self.arguments, self.text, self.body = tool, arguments, SWITCHED_OFF, SWITCHED_OFF

    def field(self, key: str) -> str | None:
        return {"status": "refused", "reason": "connector-off"}.get(key)


def switched_off(raw, connector: str, token: str) -> bool:
    """Whether the connector says, now and in its own words, that Outside access is off. Asked only once a question
    went unanswered, with a `ping` outside any session: refused either way, so nothing is opened by asking."""
    found = raw.send("POST", connector + "/mcp", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream"},
        body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode(),
        paced=False, wait_429=False, retry_dropped=False)
    if found.status != 503:
        return False
    try:
        return json.loads(found.body)["error"]["message"] == SWITCHED_OFF
    except (ValueError, KeyError, TypeError):
        return False


def _run(fn, *args):
    import anyio

    return anyio.run(fn, *args)


# --- the page's server ----------------------------------------------------------------------------------------------

class Page:
    """The page's state: the sign-in, each step's answers' verdicts and tickets (in memory), the last crossed of
    each question (for Ask again). Answers' text is never kept here past the response that carries it."""

    def __init__(self, clone, key: str, port: int, say=print):
        self.clone, self.key, self.port, self.say = clone, key, port, say
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.origins = {f"http://{h}" for h in self.hosts}
        self.callback = f"http://127.0.0.1:{port}" + urllib.parse.urlsplit(narrate.CALLBACK).path
        self.lock = threading.Lock()
        self.pending: dict | None = None             # the sign-in waiting for its callback: state, verifier, address
        self.sign_in = {"state": "signed-in" if narrate.read_tokens(clone) else "signed-out", "tools": None,
                        "error": None}
        # each step's answers' verdicts, this run's (a step sent again after a restart starts its attempt afresh)
        self.calls: dict[str, list] = {}
        self.tickets: dict[str, str | None] = {}     # step -> the ticket its question carried (memory alone)
        self.last: dict[str, dict] = {}              # question key -> what crossed last time
        self.server: http.server.HTTPServer | None = None

    # -- the state the page shows --------------------------------------------------------------------------------

    def state(self) -> dict:
        kept = read_verdicts(self.clone)
        sign = dict(self.sign_in)
        sign["said"] = SIGN_IN_SAY[sign["state"]].format(error=sign.get("error") or "", why=sign.get("error") or "")
        return {"caller": narrate.CALLER, "sign_in": sign,
                "steps": [{"step": s, "title": TITLES[s], "acts": list(ACTS[s]),
                           "questions": [{"call": c, "label": label} for c, label in QUESTIONS[s]],
                           "state": (kept["steps"].get(s) or {}).get("state", "none"),
                           "has_ticket": bool(self.tickets.get(s))} for s in PAGE_STEPS],
                "free": {"tools": list(FREE_TOOLS), "domains": list(DOMAINS), "purpose": FREE_PURPOSE,
                         "count": int(kept["free"].get("count") or 0)}}

    # -- the sign-in ---------------------------------------------------------------------------------------------

    def start_sign_in(self) -> dict:
        connector = narrate.ready(self.clone)
        verifier, challenge = narrate.pkce()
        state = secrets.token_urlsafe(16)
        query = {"response_type": "code", "client_id": narrate.CLIENT_ID, "redirect_uri": self.callback,
                 "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
                 "resource": connector + "/mcp", "scope": narrate.SCOPE}
        address = connector + "/authorize?" + urllib.parse.urlencode(query)
        self.pending = {"state": state, "verifier": verifier, "connector": connector}
        self.sign_in = {"state": "waiting", "tools": None, "error": None}
        return {"open": address}

    def callback_of(self, query: dict) -> tuple[int, str]:
        """The connector's redirect back: the exact `state` of the sign-in waiting, else a 404 and it waits on."""
        pending = self.pending
        if pending is None or query.get("state") != [pending["state"]]:
            return 404, "Not this sign-in's callback."
        self.pending = None
        error, code = (query.get("error") or [None])[0], (query.get("code") or [None])[0]
        if error or not code:
            self.sign_in = {"state": "declined", "tools": None, "error": str(error or "no code")[:40]}
            self._keep_sign_in("failed", ("narrate.declined", {"error": self.sign_in["error"]}))
            self.say(SAY["declined"])
            return 200, "The sign-in came back refused: go back to the mock AI's page."
        from conformance import wire

        raw = wire.Raw(wire.Pace())
        connector = pending["connector"]
        answer = narrate._form(raw, connector + "/token", {
            "grant_type": "authorization_code", "code": code, "redirect_uri": self.callback,
            "client_id": narrate.CLIENT_ID, "code_verifier": pending["verifier"], "resource": connector + "/mcp"})
        try:
            tokens = json.loads(answer.body) if answer.status == 200 else None
        except ValueError:
            tokens = None
        if not isinstance(tokens, dict) or not isinstance(tokens.get("access_token"), str):
            self.sign_in = {"state": "failed", "tools": None, "error": f"the token request was refused (HTTP "
                                                                       f"{answer.status})"}
            self._keep_sign_in("failed", ("narrate.failed", {"step": "sign-in", "said": self.sign_in["error"]}))
            return 200, "The sign-in did not finish: go back to the mock AI's page."
        narrate.keep_tokens(self.clone, tokens)
        try:
            tools = _run(self._tools, raw, connector, tokens["access_token"])
        except Exception as exc:                     # noqa: BLE001 (signed in; the tools' list is the extra)
            tools = None
            self.say(f"{narrate.MINE} the connector's tools could not be listed ({narrate._why(exc)})")
        self.sign_in = {"state": "signed-in", "tools": len(tools) if tools is not None else None, "error": None}
        said = f"signed in as {narrate.CALLER}" + (f", {len(tools)} tools offered" if tools is not None else "")
        self._keep_sign_in("passed", ("narrate.passed", {"step": "sign-in", "said": said}))
        self.say(SAY["signed-in"])
        return 200, "Signed in as claude: go back to the mock AI's page."

    async def _tools(self, raw, connector: str, token: str) -> list:
        asking = narrate._Asking(raw, connector, self.clone, "page")
        await asking.open(token)
        try:
            return await asking.tools()
        finally:
            await asking.close()

    def _keep_sign_in(self, state: str, found: tuple) -> None:
        kept = read_verdicts(self.clone)
        kept["steps"]["sign-in"] = {"state": state, "at": int(narrate.wall()), "calls": [], "findings": [list(found)]}
        write_verdicts(self.clone, kept)
        narrate.keep_last(self.clone, "sign-in", "done", [found], {"step": "sign-in", "caller": narrate.CALLER,
                                                                  "page": True}, 0 if state == "passed" else 1)

    def sign_out(self) -> dict:
        path = narrate.tokens_path(self.clone)
        had = False
        for each in (path, path.with_name(path.name + ".new")):
            if each.exists() or each.is_symlink():
                each.unlink()
                had = True
        self.sign_in = {"state": "signed-out", "tools": None, "error": None}
        self.pending = None
        self.say(SAY["signed-out"])
        return {"deleted": had}

    # -- a question sent -----------------------------------------------------------------------------------------

    def send(self, body: dict) -> tuple[int, dict]:
        step, call = body.get("step"), body.get("call")
        if step is not None:
            if step not in PAGE_STEPS or call not in dict(QUESTIONS[step]):
                return 400, {"error": "not one of the page's questions"}
            if call == "collect":
                ticket = self.tickets.get(step)
                if not ticket:
                    return 409, {"error": "no ticket yet: send the question first"}
                item = script.BY_ID["s1.waiting"]
                tool, arguments = item.tool, item.arguments({"s1.beyond": ticket})
            else:
                item = script.BY_ID[call]
                tool, arguments = item.tool, item.arguments({})
            key = f"{step}:{call}"
        else:
            tool, question, domain = body.get("tool"), body.get("question"), body.get("domain")
            if tool == "ask":
                if not isinstance(question, str) or not question.strip() or len(question) > QUESTION_MAX:
                    return 400, {"error": f"type a question of at most {QUESTION_MAX} characters"}
                arguments = {"question": question.strip(), "purpose": FREE_PURPOSE}
            elif tool == "get_details":
                if domain not in DOMAINS:
                    return 400, {"error": "pick one of the domains"}
                arguments = {"domain": domain, "purpose": FREE_PURPOSE}
            else:
                return 400, {"error": "pick Ask in words or Read records"}
            key = f"free:{tool}:{json.dumps(arguments, sort_keys=True)}"
        with self.lock:
            asked = self._ask(step or "page", tool, arguments)
            if "refused" in asked:
                return 200, asked
            answer, ms = asked["answer"], asked["ms"]
            now = crossed(answer, ms)
            out = {"call": narrate.shown_call(tool, arguments), "crossed": now, "answer": answer.text,
                   "marks": marks(answer.text), "compare": compare(self.last.get(key), now),
                   "from": "connector" if isinstance(answer, SwitchedOff) else "gateway"}
            self.last[key] = now
            if step is None:
                out["said"] = narrate.said_of("free", answer)
                count_free(self.clone, narrate.counts(answer))
                return 200, out
            if isinstance(answer, SwitchedOff) and step != "switch":
                # the switch's refusal is the Switch step's answer alone: another step's question asked while
                # off is shown refused and keeps no verdict, as before DR-395 (the review)
                out["said"] = narrate.said_of("free", answer)
                return 200, out
            role = self._role(step, call, answer)
            calls = self.calls.setdefault(step, [])
            answers = {"s2.before": self._before} if step == "levels" and role == "s2.after" else {}
            passed, shows = narrate.check_answer(role, answer, answers)
            if step == "levels" and role == "s2.before":
                self._before = answer
            if role == "s1.beyond":
                self.tickets[step] = answer.field("ticket")
            out["said"] = narrate.said_of(role, answer)
            calls.append({"id": role, **narrate.counts(answer), "passed": bool(passed), "shows": shows, "ms": ms})
            entry = kept_step(self.clone, step, calls)
            out["step"] = {"step": step, "state": entry["state"], "said": entry["findings"][0][1].get("said")
                           or entry["findings"][0][1].get("waiting_for")}
            return 200, out

    _before = None

    def _role(self, step: str, call: str, answer) -> str:
        """Which of the script's calls this answer stands for, in the step's order."""
        calls = self.calls.get(step) or []
        if step == "levels":
            return "s2.after" if self._before is not None and any(c["id"] == "s2.before" for c in calls) \
                else "s2.before"
        if step == "ticket" and call == "collect":
            status = answer.field("status")
            return f"s1.{status}" if status in ("released", "collected") else "s1.waiting"
        if step == "switch":
            if answer.field("reason") == "connector-off":
                return "s5.refused"
            return "s5.answered" if any(c["id"] == "s5.refused" and c["passed"] for c in calls) else "s5.before"
        return call

    def _ask(self, step: str, tool: str, arguments: dict) -> dict:
        """The call sent through the connector as the caller claude, its refusals first (narrate.ready, the sign-in);
        {"answer", "ms"}, or {"refused": the finding}."""
        from conformance import wire
        from pda import secret_files
        from pda.install import codes, engine, record

        def refused(code: str, **values) -> dict:
            return {"refused": codes.finding(code, **values)}

        try:
            connector = narrate.ready(self.clone)
        except engine.Refusal as exc:
            return refused(exc.code, **exc.values)
        except record.Unknown as exc:
            return refused("install.unknown", project=record.PROJECT, why=str(exc))
        raw = wire.Raw(wire.Pace())
        try:
            token = narrate.access_token(raw, connector, self.clone)
        except secret_files.Unsafe as exc:
            return refused("narrate.unsafe", why=str(exc)[:200])
        if token is None:
            self.sign_in = {"state": "signed-out", "tools": None, "error": None}
            return refused("narrate.signed-out")
        started = narrate.clock()
        try:
            answer = _run(self._call, raw, connector, token, tool, arguments)
        except Exception as exc:                     # noqa: BLE001 (said, as narrate.run says it)
            unsafe = narrate._within(exc, lambda e: isinstance(e, secret_files.Unsafe))
            if unsafe is not None:
                return refused("narrate.unsafe", why=str(unsafe)[:200])
            if narrate._within(exc, lambda e: isinstance(e, narrate.Lapsed) or narrate._status(e) == 401):
                self.sign_in = {"state": "signed-out", "tools": None, "error": None}
                return refused("narrate.lapsed", step=step)
            if switched_off(raw, connector, token):      # refused before a session opened: an answer too (DR-395)
                return {"answer": SwitchedOff(tool, arguments), "ms": int((narrate.clock() - started) * 1000)}
            return refused("narrate.unanswered", address=connector, why=narrate._why(exc))
        return {"answer": answer, "ms": int((narrate.clock() - started) * 1000)}

    async def _call(self, raw, connector: str, token: str, tool: str, arguments: dict):
        asking = narrate._Asking(raw, connector, self.clone, "page")
        await asking.open(token)
        try:
            return await asking.call(tool, **arguments)
        finally:
            await asking.close()

    def again(self, step: str) -> dict:
        start_again(self.clone, step)
        self.calls.pop(step, None)
        self.tickets.pop(step, None)
        if step == "levels":
            self._before = None
        for key in [k for k in self.last if k.startswith(step + ":")]:
            del self.last[key]
        return {"step": step, "state": "none"}

    def stop(self) -> dict:
        server = self.server
        if server is not None:
            threading.Thread(target=server.shutdown, daemon=True).start()
        return {"stopping": True}


class _Handler(http.server.BaseHTTPRequestHandler):
    """The page, its API and the sign-in's callback. Every request: the Host checked first; an API call its key,
    and a POST its Origin and a JSON body, before any route."""

    server_version = "mockai"
    sys_version = ""

    def setup(self):
        self.timeout = READ_S
        super().setup()

    @property
    def page(self) -> Page:
        return self.server.page

    def log_message(self, *args) -> None:           # a callback's query holds a code: nothing is logged
        return None

    def _send(self, status: int, body: bytes = b"", ctype: str = "text/plain; charset=utf-8") -> None:
        self.send_response(status)
        for name, value in HEADERS.items():
            self.send_header(name, value)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, data: dict) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _host_ok(self) -> bool:
        return self.headers.get("Host") in self.page.hosts

    def _key_ok(self) -> bool:
        given = self.headers.get(KEY_HEADER) or ""
        return hmac.compare_digest(given.encode("utf-8", "replace"), self.page.key.encode("ascii"))

    def do_GET(self):                                # noqa: N802 (http.server's name)
        if not self._host_ok():
            return self._send(403)
        found = urllib.parse.urlsplit(self.path)
        if found.path == urllib.parse.urlsplit(self.page.callback).path:
            status, text = self.page.callback_of(urllib.parse.parse_qs(found.query))
            return self._send(status, text.encode("utf-8"))
        if found.path.startswith("/api/"):
            if not self._key_ok():
                return self._send(403)
            if found.path == "/api/state":
                return self._json(200, self.page.state())
            return self._send(404)
        if found.path in FILES:
            name, ctype = FILES[found.path]
            try:
                body = (STATIC / name).read_bytes()
            except OSError:
                return self._send(404)
            return self._send(200, body, ctype)
        return self._send(404)

    def do_POST(self):                               # noqa: N802
        if not self._host_ok() or not self._key_ok():
            return self._send(403)
        if self.headers.get("Origin") not in self.page.origins:
            return self._send(403)
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return self._send(415)
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return self._send(400)
        if not 0 <= length <= BODY_MAX:
            return self._send(413)
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except (UnicodeDecodeError, ValueError):
            return self._send(400)
        if not isinstance(body, dict):
            return self._send(400)
        route = urllib.parse.urlsplit(self.path).path
        if route == "/api/send":
            return self._json(*self.page.send(body))
        if route == "/api/sign-in":
            from pda.install import codes, engine, record
            try:
                return self._json(200, self.page.start_sign_in())
            except engine.Refusal as exc:
                return self._json(200, {"refused": codes.finding(exc.code, **exc.values)})
            except record.Unknown as exc:
                return self._json(200, {"refused": codes.finding("install.unknown", project=record.PROJECT,
                                                                 why=str(exc))})
        if route == "/api/sign-out":
            return self._json(200, self.page.sign_out())
        if route == "/api/start-again":
            if body.get("step") not in PAGE_STEPS:
                return self._send(400)
            return self._json(200, self.page.again(body["step"]))
        if route == "/api/stop":
            self._json(200, self.page.stop())
            return None
        return self._send(404)

    def _refuse(self):
        return self._send(405)

    do_HEAD = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _refuse      # noqa: N815


class _Server(socketserver.ThreadingMixIn, narrate._Listener):
    """narrate's listener (127.0.0.1 alone, its port never shared), one thread per connection."""

    daemon_threads = True
    block_on_close = False


def serve(clone, port: int, key: str, say=print) -> tuple[_Server, Page]:
    """The page's server, bound to 127.0.0.1:port (0: the system picks; the tests'), not yet serving."""
    server = _Server(("127.0.0.1", port), _Handler)
    page = Page(clone, key, server.server_address[1], say)
    server.page, page.server = page, server
    return server, page


def main(argv: list[str] | None = None) -> int:
    from pda import secret_files
    from pda.install import codes, engine, record

    args = parser().parse_args(argv)
    clone = engine.Clone(narrate.ROOT)

    def refused(code: str, **values) -> int:
        f = codes.finding(code, **values)
        print(f"{narrate.MINE} {f['level']}: {f['message']}", file=sys.stderr)
        if f["fix"]:
            print(f"{narrate.MINE}   fix ({f['fix']['by']}): {f['fix'].get('run') or f['fix'].get('say')}",
                  file=sys.stderr)
        return 2

    try:
        with narrate.one_at_a_time(clone, "page"):
            try:
                narrate.ready(clone)
            except engine.Refusal as exc:
                return refused(exc.code, **exc.values)
            except record.Unknown as exc:
                return refused("install.unknown", project=record.PROJECT, why=str(exc))
            port = urllib.parse.urlsplit(narrate.CALLBACK).port
            key = secrets.token_urlsafe(24)
            try:
                server, _ = serve(clone, port, key, lambda text: print(f"{narrate.MINE} {text}", flush=True))
            except OSError as exc:
                return refused("narrate.callback-taken", address=f"127.0.0.1:{port}", why=type(exc).__name__)
            address = f"http://127.0.0.1:{port}/#key={key}"
            print(f"{narrate.MINE} {SAY['start']}", flush=True)
            print(f"{narrate.MINE} {address}", flush=True)
            print(f"{narrate.MINE} {SAY['again']}", flush=True)
            if not args.no_browser:
                webbrowser.open(address)
            with contextlib.suppress(KeyboardInterrupt):
                server.serve_forever(poll_interval=0.5)
            server.server_close()
    except narrate.Held as exc:
        return refused("narrate.running", step=exc.step)
    except secret_files.Unsafe as exc:
        return refused("narrate.unsafe", why=str(exc)[:200])
    print(f"{narrate.MINE} {SAY['stopped']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
