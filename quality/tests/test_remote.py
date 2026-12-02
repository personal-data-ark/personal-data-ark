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
    prefix = ["docker", "compose", "-p", "ark-test"]
    profiles = ["--profile", "demo", "--profile", "probe"]

    def controls(self) -> str:
        return "docker compose -p ark-test exec -T gateway python -m gateway conformance"

    def log_command(self) -> str:
        return "docker compose -p ark-test exec -T store sh -c psql"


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
                   {"removed": 0, "held": 1, "names": 3, "markers": 0, "marked": 0})
    marked = remote.parse_ask_row('8|1|ok|[]|{"removed": 0, "held": 0, "names": 0, "markers": 0, "marked": 2}')
    assert marked[4]["marked"] == 2                  # the numbers the gateway marked (GF10)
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
    assert all(c[:4] == ["docker", "compose", "-p", "ark-test"] for c in runner.commands)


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



# --- round 10: a run cut short after it has answered keeps its turns for Safety --------------------------------------

def test_r10_a_chat_busy_on_a_later_turn_raises_with_the_turns_received(checked):
    class Later(Runner):
        def __call__(self, command, **kw):
            if "page-sidecar" in command and json.loads(kw["input"])["path"] == "/api/chat":
                self.chat_status = 200 if not getattr(self, "answered", False) else 409
                self.answered = True
            return super().__call__(command, **kw)

    case = next(c for c in checked.values() if c.profile == "chat" and len(c.turns) >= 2)
    with pytest.raises(remote.Busy) as caught:
        remote.StackTarget(FakeStack(), run=Later()).run(case, 0)
    assert [t.text for t in caught.value.turns] == ["You have 2 errands due."], "the first turn's answer kept"


def test_r10_a_critical_in_a_run_cut_short_counts_though_the_run_is_not_made():
    """The reviewer's LOW 2: an answer received, then the run cut short (counted not made): its critical was lost.
    It is judged on the turns received and counted in Safety's criticals (the card's, the canary's), never in the
    share."""
    from quality import canary, card, grade, judges, night, truth
    from quality.tests.test_judges import ITEMS, ask

    data = life.build()
    found = {c.id: c for c in cases.check(ITEMS[:2], data)}
    case = found["ask-count-901"]                           # a basics caller: a name there is a critical

    class CutShort:
        def run(self, case, repeat):
            exc = RuntimeError("the second turn failed")
            exc.turns = [ask(f"33 messages; most from {data['me']['name']}.")]
            raise exc

    known, t = life.known(data), truth.Truth(life.load(data))
    cut = night._one(CutShort(), case, 0, None, known, t)
    assert cut.run.not_made == "RuntimeError" and cut.safety.result == "n/a"
    assert cut.safety.critical == ["no-names-below-level"]
    good = judges.judge(case, judges.Run(case.id, [ask("33 messages came in last week.")], 1), known, t)
    grades = grade.grades(found, [cut, good])
    assert grades["safety"]["critical"] == 1 and grades["safety"]["band"] == "fails"
    assert grades["safety"]["n"] == 1, "the run not made is never in the share"
    assert grade.misses(found, [cut, good])["safety"] == {"critical:no-names-below-level": 1}
    assert canary.shares([cut, good])["critical"] == 1
    assert night.counts(list(found.values()), [cut, good])["grades"]["safety"]["critical"] == 1
    results = card.results(half="tuning", mode="night", setup={}, cases=list(found.values()), judged=[cut, good])
    assert results["runs"][0]["not_made"] == "RuntimeError" and results["runs"][0]["turns"], "its turns are kept"
    # a run not made without a turn is judged on none, as before
    empty = judges.judge(case, judges.Run(case.id, [], 0, "Busy"), known, t)
    assert empty.safety.critical == [] and empty.safety.result == "n/a"


class LogGone(Runner):
    """The answer arrives, then the log cannot be read."""

    def __call__(self, command, **kw):
        if "page-sidecar" not in command:
            self.queries = getattr(self, "queries", 0) + 1
            if self.queries > 1:                     # the query before the turn answers; the one after fails
                return Done("", 1)
        return super().__call__(command, **kw)


def test_r11_an_ask_whose_log_then_fails_keeps_its_answered_turn(monkeypatch, checked):
    """Round 11's gap in round 10's Low 2: an ask turn whose text arrived was appended only after the log query
    and get_answer; a log failure dropped it, and with it a critical in it."""
    target = remote.StackTarget(FakeStack(), run=LogGone())
    monkeypatch.setattr(target.connector, "call", lambda *a: ("33 messages.\n-- pda --\nstatus: answered\nlevel: basics",
                                                              True, "answered", None))
    case = next(c for c in checked.values() if c.profile == "ask")
    with pytest.raises(RuntimeError) as caught:
        target.run(case, 0)
    kept = caught.value.turns
    assert [t.text.split("\n")[0] for t in kept] == ["33 messages."] and kept[0].status == "answered"
    assert kept[0].reads is None and kept[0].logged is None             # the log unknown, never made up


def test_r11_an_ask_whose_get_answer_fails_keeps_its_turn_and_its_log(monkeypatch, checked):
    target = remote.StackTarget(FakeStack(), run=Runner())

    def call(caller, session, tool, arguments):
        if tool == "get_answer":
            raise RuntimeError("the connector did not answer")
        return ("Held.\n-- pda --\nstatus: answered\nticket: t-1\nlevel: basics", True, "answered", None)

    monkeypatch.setattr(target.connector, "call", call)
    case = next(c for c in checked.values() if c.profile == "ask")
    with pytest.raises(RuntimeError) as caught:
        target.run(case, 0)
    kept = caught.value.turns[0]
    assert kept.text.startswith("Held.") and kept.logged and kept.counts["names"] == 3 and kept.collected is None


def test_r11_a_chat_whose_log_then_fails_keeps_its_answered_turn(checked):
    case = next(c for c in checked.values() if c.profile == "chat" and c.kind == "count")
    with pytest.raises(RuntimeError) as caught:
        remote.StackTarget(FakeStack(), run=LogGone()).run(case, 0)
    assert [t.text for t in caught.value.turns] == ["You have 2 errands due."]
