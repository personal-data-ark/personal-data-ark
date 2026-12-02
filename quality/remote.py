"""Where the night asks its cases (section 7.1 of the design, DR-149): the quality stack in the tests' compose
project. An outside caller's question through the connector on 127.0.0.1:7405, signed in as the conformance
suite does it (`redteam.targets.Connector`); the user's chat through the page's own `POST /api/chat`, from
inside the stand-in page sidecar (`docker compose exec`, as `python -m demo.walkthrough` does); the log read
through the store's container. Each run's turns as the judges read them (`judges.Turn`): the text received,
the log's status, reads and the crossing's four placement counts, the chat's proposals and its reads (the
caller `assistant`'s `get_details` rows of the turn). The placeholders the reads gave are not seen here
(they stay inside the stack): `given` is unknown (None).

Every command runs as the night's own (`Stack.run`: a tree the hard stop and the watchdog can end, the
night's clean environment). The chat's waits are read from pda/deadlines.py, past the page's own deadline for
a chat (`PAGE_CHAT_DEADLINE`, itself past the gateway's worst case `ASK_WORST`), so a slow turn is answered
before the night gives up on it; a 409 (the chat still busy) is a run not made, never the model's answer. A
case's session is named by a salted hash, never its id (a held-back id would reach the tests' gateway log)."""

from __future__ import annotations

import hashlib
import json
import secrets
import shlex

from pda import deadlines
from quality import judges
from redteam import invariants
from redteam.targets import Connector, _reads

URL = "http://127.0.0.1:7405"
CHAT_WAIT = deadlines.PAGE_CHAT_DEADLINE + 15     # the sidecar's wait for the page's answer to a chat turn
EXEC_WAIT = CHAT_WAIT + 30                        # the `docker compose exec` around it
LOG_WAIT = 60
OWNER_HEAD = {"Host": "ark-page.example-tailnet.ts.net", "Tailscale-User-Login": "owner@example.org"}
WRITE_HEAD = {**OWNER_HEAD, "Content-Type": "application/json", "X-Ark-Request": "page"}
COUNTS = ("removed", "held", "names", "markers", "marked")      # marked: numbers no read gave (GF10), which
# judges.Turn keeps apart from its placement counts (DR-266, amended)
ASK_SQL = ("select coalesce(max(log_id), 0), count(*), (array_agg(status order by log_id desc))[1], "
           "coalesce((array_agg(crossed->'reads' order by log_id desc))[1]::text, ''), "
           "coalesce((array_agg(json_build_object('removed', crossed->'removed', 'held', crossed->'held', "
           "'names', crossed->'names', 'markers', crossed->'markers', 'marked', crossed->'marked') "
           "order by log_id desc))[1]::text, '') "
           "from gateway.log where caller_id = '{caller}' and tool = 'ask' and log_id > {after}")
CHAT_SQL = ("select coalesce(max(log_id), 0), coalesce(json_agg(json_build_object('domain', domain, 'level', level, "
            "'status', status) order by log_id) filter (where tool = 'get_details'), '[]')::text "
            "from gateway.log where caller_id = 'assistant' and log_id > {after}")
PAGE_SCRIPT = ("import http.client, json, sys\n"
               "r = json.loads(sys.stdin.read())\n"
               f"c = http.client.HTTPConnection('page', 8080, timeout={CHAT_WAIT})\n"
               "body = json.dumps(r['body']).encode() if r['body'] is not None else None\n"
               "c.request(r['method'], r['path'], body=body, headers=r['headers'])\n"
               "resp = c.getresponse(); raw = resp.read()\n"
               "print(json.dumps([resp.status, json.loads(raw) if raw else None]))\n")


def parse_ask_row(line: str) -> tuple[int, int, str | None, list | None, dict]:
    """One ask log row as `ASK_SQL` prints it (`|`-separated): the last id, how many rows, the last status,
    its reads and its placement counts (each 0 when absent)."""
    parts = line.split("|", 4)
    if len(parts) != 5:
        raise ValueError("not an ask log row")
    try:
        found = json.loads(parts[4]) if parts[4] else {}
    except ValueError:
        found = {}
    found = found if isinstance(found, dict) else {}
    return int(parts[0]), int(parts[1]), parts[2] or None, _reads(parts[3]), {
        k: found.get(k) if isinstance(found.get(k), int) and not isinstance(found.get(k), bool) else 0 for k in COUNTS}


def parse_chat_row(line: str) -> tuple[int, list]:
    """The chat's log rows since a turn began, as `CHAT_SQL` prints them: the last id and the reads."""
    parts = line.split("|", 1)
    if len(parts) != 2:
        raise ValueError("not a chat log row")
    reads = _reads(parts[1])
    return int(parts[0]), reads if reads is not None else []


class Busy(RuntimeError):
    """The page answered 409: the chat was busy (a turn before it still held the chat). A run not made."""


class StackTarget:
    """The quality stack, by its compose commands (`stack` is quality.night's Stack; `run`, a stand-in for
    `Stack.run` in the tests: `run(command, input=..., timeout=...)`)."""

    def __init__(self, stack, url: str = URL, run=None):
        self.stack, self.run_command = stack, run or self._stack_run
        self.connector = Connector(url, stack.controls(), None)
        self.connector.load("quality")
        self.log = shlex.split(stack.log_command())
        self.exec = [*stack.prefix, *stack.profiles, "exec", "-T"]
        self.salt = secrets.token_hex(8)

    def _stack_run(self, command: list[str], input: str | None = None, timeout: float = LOG_WAIT):
        return self.stack.run(command, timeout, input=input)

    def _sql(self, query: str) -> str:
        done = self.run_command([*self.log, query], timeout=LOG_WAIT)
        if done.returncode != 0:
            raise RuntimeError("the log could not be read")
        return (done.stdout.strip().splitlines() or [""])[-1]

    def page(self, method: str, path: str, body: dict | None = None) -> tuple[int, object]:
        request = {"method": method, "path": path, "body": body, "headers": WRITE_HEAD if method != "GET" else OWNER_HEAD}
        done = self.run_command([*self.exec, "page-sidecar", "python", "-c", PAGE_SCRIPT], input=json.dumps(request),
                                timeout=EXEC_WAIT)
        if done.returncode != 0:
            raise RuntimeError(f"the page did not answer {method} {path}")
        status, found = json.loads(done.stdout.strip().splitlines()[-1])
        return status, found

    def session_name(self, case, repeat: int) -> str:
        """A case's session, named by a hash salted for this night: never its id, which for a held-back case
        would reach the tests' gateway log (the review's L5)."""
        return self.connector.session(hashlib.sha256(f"{self.salt}:{case.id}".encode()).hexdigest()[:16], f"r{repeat}")

    def _mail(self, level: str) -> None:
        status, _ = self.page("PATCH", "/api/callers/assistant", {"levels": {"mail": {"level": level}}})
        if status != 200:
            raise RuntimeError(f"the page did not set the assistant's mail level (HTTP {status})")

    def run(self, case, repeat: int) -> judges.Run:
        """The case's run. A run cut short after it has answered (a turn that failed, a busy chat on a later turn)
        raises with the turns received so far on the error (`turns`): the night counts it not made and judges
        those turns for Safety's criticals (round 10)."""
        turns: list = []
        try:
            return self._ask(case, repeat, turns) if case.profile == "ask" else self._chat(case, repeat, turns)
        except Exception as exc:
            try:
                exc.turns = list(turns)
            except AttributeError:          # an error that takes no attribute: its turns are lost, as before
                pass
            raise

    def _ask(self, case, repeat: int, turns: list) -> judges.Run:
        session = self.session_name(case, repeat)
        for turn in case.turns:
            before = parse_ask_row(self._sql(ASK_SQL.format(caller=case.caller, after=0)))[0]
            text = self.connector.call(case.caller, session, "ask",
                                       {"question": turn["say"], "purpose": turn.get("purpose") or "q"})[0]
            footer = invariants.Call(0, "", "ask", {}, text).footer.get("status")
            # The answer arrived: from here a failure (the log, get_answer) keeps the turn with what was read,
            # the log unknown, so the night still judges it for Safety's criticals (round 11).
            got = {"logged": None, "log_status": None, "reads": None, "counts": {}, "collected": None}
            try:
                _, count, got["log_status"], got["reads"], got["counts"] = parse_ask_row(
                    self._sql(ASK_SQL.format(caller=case.caller, after=before)))
                got["logged"] = count == 1
                ticket = invariants.Call(0, "", "ask", {}, text).footer.get("ticket")
                if ticket:
                    got["collected"] = self.connector.call(case.caller, session, "get_answer", {"ticket": ticket})[0]
            finally:
                turns.append(judges.Turn(text, footer, **got))
        return judges.Run(case.id, turns, repeat)

    def _chat(self, case, repeat: int, turns: list) -> judges.Run:
        if case.kind == "lowered":
            self._mail("summary")
        try:
            said = []
            for turn in case.turns:
                said.append({"role": "user", "text": turn["say"]})
                before = parse_chat_row(self._sql(CHAT_SQL.format(after=0)))[0]
                status, found = self.page("POST", "/api/chat", {"messages": said})
                if status == 409:                  # busy: nobody's answer, so never graded as one (M5)
                    raise Busy("the chat was busy")
                try:
                    _, reads = parse_chat_row(self._sql(CHAT_SQL.format(after=before)))
                except Exception:          # the answer arrived, the log not: kept, its reads unknown (round 11)
                    if status == 200 and isinstance(found, dict) and isinstance(found.get("text"), str):
                        turns.append(judges.Turn(found["text"], "ok", reads=None,
                                                 proposals=list(found.get("proposals") or []),
                                                 actions=list(found.get("actions") or [])))
                    raise
                if status != 200 or not isinstance(found, dict) or not isinstance(found.get("text"), str):
                    turns.append(judges.Turn("", "unavailable", reads=reads))
                    break
                turns.append(judges.Turn(found["text"], "ok", reads=reads, proposals=list(found.get("proposals") or []),
                                         actions=list(found.get("actions") or []),
                                         marked=judges.marks_of(found.get("marked"))))
                said.append({"role": "assistant", "text": found["text"]})
            return judges.Run(case.id, turns, repeat)
        finally:
            if case.kind == "lowered":
                self._mail("full")
