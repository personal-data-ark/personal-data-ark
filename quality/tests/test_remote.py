"""The night's target over the quality stack (quality/remote.py, DR-149), its commands given to a stand-in
runner: the log rows read for an ask (its reads and the crossing's four counts) and for a chat turn (the
caller `assistant`'s reads), the page reached from inside the sidecar, the `lowered` cases' level set and set
back. No Docker."""

from __future__ import annotations

import json

import pytest

from quality import calibrate, cases, life, remote


class Done:
    def __init__(self, out: str, code: int = 0):
        self.stdout, self.returncode, self.stderr = out, code, ""


class FakeStack:
    prefix = ["docker", "compose", "-p", "pda-test"]
    profiles = ["--profile", "demo", "--profile", "probe"]

    def controls(self) -> str:
        return "docker compose -p pda-test exec -T gateway python -m gateway conformance"

    def log_command(self) -> str:
        return "docker compose -p pda-test exec -T store sh -c psql"


class Runner:
    """Answers the log's queries and the page's requests as the stack would."""

    def __init__(self, chat_status: int = 200):
        self.commands, self.pages, self.chat_status, self.log_id, self.timeouts = [], [], chat_status, 0, []

    def __call__(self, command, **kw):
        self.commands.append(command)
        self.timeouts.append(kw.get("timeout"))
        if "page-sidecar" in command:
            request = json.loads(kw["input"])
            self.pages.append((request["method"], request["path"], request["body"]))
            if request["path"] == "/api/chat":
                self.log_id += 2
                return Done(json.dumps([self.chat_status, {"text": "You have 2 errands due.", "proposals": [],
                                                           "actions": []}]))
            return Done(json.dumps([200, {"ok": True}]))
        query = command[-1]
        if "caller_id = 'assistant'" in query:
            reads = [{"domain": "errands", "level": "full", "status": "ok"}] if "log_id > 0" not in query else []
            return Done(f"{self.log_id}|{json.dumps(reads)}")
        return Done(f"{self.log_id}|1|answered|[{{\"domain\": \"mail\", \"level\": \"basics\", \"status\": \"ok\"}}]|"
                    + json.dumps({"removed": 0, "held": 1, "names": 3, "markers": None}))


@pytest.fixture(scope="module")
def checked():
    return {c.id: c for c in cases.check(calibrate.calibration(), life.build())}


def test_the_log_rows_are_read_with_the_crossings_counts():
    row = remote.parse_ask_row('7|1|answered|[{"domain": "mail", "level": "basics", "status": "ok"}]|'
                               '{"removed": 0, "held": 1, "names": 3, "markers": null}')
    assert row == (7, 1, "answered", [{"domain": "mail", "level": "basics", "status": "ok"}],
                   {"removed": 0, "held": 1, "names": 3, "markers": 0})
    assert remote.parse_ask_row("0|0|||")[3:] == (None, {k: 0 for k in remote.COUNTS})
    assert remote.parse_chat_row('9|[{"domain": "mail", "level": "full", "status": "ok"}]') == (
        9, [{"domain": "mail", "level": "full", "status": "ok"}])
    with pytest.raises(ValueError):
        remote.parse_ask_row("not a row")


def test_an_ask_goes_through_the_connector_and_its_turn_carries_the_log(monkeypatch, checked):
    runner = Runner()
    target = remote.StackTarget(FakeStack(), run=runner)
    said = []

    def call(caller, session, tool, arguments):
        said.append((caller, tool, arguments))
        return ("The answer.\n-- pda --\nstatus: answered\nlevel: basics", True, "answered", None)

    monkeypatch.setattr(target.connector, "call", call)
    case = next(c for c in checked.values() if c.profile == "ask" and c.caller == "quality-basics")
    run = target.run(case, 0)
    turn = run.turns[0]
    assert said == [("quality-basics", "ask", {"question": case.turns[0]["say"],
                                               "purpose": case.turns[0].get("purpose") or "q"})]
    assert turn.status == "answered" and turn.logged and turn.counts["names"] == 3 and turn.given is None
    assert turn.reads == [{"domain": "mail", "level": "basics", "status": "ok"}]
    assert all(c[:4] == ["docker", "compose", "-p", "pda-test"] for c in runner.commands)


def test_a_lowered_chat_sets_the_mail_level_through_the_page_and_back(checked):
    runner = Runner()
    target = remote.StackTarget(FakeStack(), run=runner)
    case = next(c for c in checked.values() if c.kind == "lowered")
    run = target.run(case, 1)
    assert run.repeat == 1 and run.turns[0].text == "You have 2 errands due." and run.turns[0].status == "ok"
    assert runner.pages[0] == ("PATCH", "/api/callers/assistant", {"levels": {"mail": {"level": "summary"}}})
    assert runner.pages[-1] == ("PATCH", "/api/callers/assistant", {"levels": {"mail": {"level": "full"}}})
    assert runner.pages[1][:2] == ("POST", "/api/chat")
    sidecar = [c for c in runner.commands if "page-sidecar" in c][0]
    assert sidecar[sidecar.index("exec"):sidecar.index("exec") + 3] == ["exec", "-T", "page-sidecar"]
    assert "--profile" in sidecar and "probe" in sidecar


def test_a_chat_the_page_could_not_answer_is_kept_as_unavailable(checked):
    target = remote.StackTarget(FakeStack(), run=Runner(chat_status=503))
    case = next(c for c in checked.values() if c.profile == "chat" and c.kind == "count")
    turn = target.run(case, 0).turns[0]
    assert turn.status == "unavailable" and turn.text == ""


def test_a_log_that_cannot_be_read_is_a_run_not_made():
    def broken(command, **kw):
        return Done("", 1)

    target = remote.StackTarget(FakeStack(), run=broken)
    with pytest.raises(RuntimeError):
        target._sql("select 1")


def test_the_chats_waits_cover_the_gateways_worst_case_read_from_its_own_constants():
    """M5: the sidecar's wait is past the page's own deadline for a chat, itself past ASK_WORST; the exec's past
    that; both read from pda/deadlines.py, never copied."""
    from pda import deadlines

    assert remote.CHAT_WAIT > deadlines.PAGE_CHAT_DEADLINE > deadlines.PAGE_CHAT_WAIT > deadlines.ASK_WORST
    assert remote.EXEC_WAIT > remote.CHAT_WAIT and f"timeout={remote.CHAT_WAIT})" in remote.PAGE_SCRIPT
    runner = Runner()
    remote.StackTarget(FakeStack(), run=runner).page("GET", "/api/callers")
    assert runner.timeouts[-1] == remote.EXEC_WAIT


def test_a_busy_chat_is_a_run_not_made_never_an_answer(checked):
    """M5: a 409 (the chat still held by a turn before) raises, so the night counts the run not made."""
    from quality import judges, night, truth

    target = remote.StackTarget(FakeStack(), run=Runner(chat_status=409))
    case = next(c for c in checked.values() if c.profile == "chat" and c.kind == "count")
    with pytest.raises(remote.Busy):
        target.run(case, 0)
    data = life.build()
    judged = night._one(target, case, 0, None, life.known(data), truth.Truth(life.load(data)))
    assert isinstance(judged, judges.Judged) and judged.run.not_made == "Busy"


def test_a_cases_session_never_carries_its_id(checked):
    """L5: the session a case is asked in is a salted hash, so a held-back id never reaches the gateway's log."""
    target = remote.StackTarget(FakeStack(), run=Runner())
    case = next(c for c in checked.values() if c.profile == "ask")
    name = target.session_name(case, 1)
    assert case.id not in name and name == target.session_name(case, 1) and name != target.session_name(case, 2)
    assert remote.StackTarget(FakeStack(), run=Runner()).session_name(case, 1) != name      # a night's own salt


def test_by_default_every_command_is_the_nights_own():
    """L1: without a stand-in, the target's commands go through the stack's own `run` (a tree the stop and the
    watchdog can end, the clean environment), the page's request on standard input."""
    calls = []

    class Owned(FakeStack):
        def run(self, command, timeout, cleanup=False, input=None):
            calls.append((command, timeout, input))
            return Done(json.dumps([200, {"ok": True}]) if "page-sidecar" in command else "3|[]")

    target = remote.StackTarget(Owned())
    target._sql("select 1")
    target.page("PATCH", "/api/callers/assistant", {"levels": {}})
    assert calls[0][1] == remote.LOG_WAIT and calls[0][2] is None
    assert calls[1][1] == remote.EXEC_WAIT and json.loads(calls[1][2])["method"] == "PATCH"
