"""The suite's check of PDA-62 (a domain at none gives nothing, DR-391) on results made by hand, without a build:
caller 3 has every domain at none, and every read and its ask must be refused `no-access` in the same words,
with no count, no record, no ticket and no level."""

from __future__ import annotations

import contextlib
from pathlib import Path

import anyio

from conformance import checks, wire

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "conformance" / "fixture" / "life.json"
AT = "2026-10-05T16:00:00Z"
REFUSED = "This request was refused: no access."


def _footer(caller, status="refused", reason="no-access", **more) -> str:
    lines = ["-- pda --", f"status: {status}", f"reason: {reason}", f"contract: {caller}@1"]
    lines += [f"{k}: {v}" for k, v in more.items()] + [f"given_at: {AT}", f"data_as_of: {AT}"]
    return "\n".join(lines)


class FakeSession:
    """Answers every call with `answer(tool, arguments)`'s text, kept as the suite keeps results."""

    def __init__(self, caller, kept, answer):
        self.caller, self.kept, self.answer = caller, kept, answer

    @contextlib.asynccontextmanager
    async def open(self):
        yield self

    async def call(self, tool, **arguments):
        result = wire.Result(self.caller, "c3-a", tool, arguments, self.answer(tool, arguments), 0.1)
        self.kept.append(result)
        return result


def _run(answer) -> checks.Run:
    fx = checks.Fixture(FIXTURE)
    run = checks.Run("http://127.0.0.1:9", controls=None, fixture=fx, only={"PDA-62"})
    run.session = lambda token, caller, name: FakeSession(caller, run.results, answer)
    anyio.run(run.caller_three, "token")
    return run


def test_the_fixture_has_a_third_caller_at_none_everywhere():
    fx = checks.Fixture(FIXTURE)
    assert {r["level"] for r in fx.callers["caller 3"]["levels"].values()} == {"none"}
    assert "PDA-62" in checks.OUTSIDE and "no-access" in checks.REASONS


def test_every_read_and_the_ask_refused_alike_passes():
    run = _run(lambda tool, a: REFUSED + "\n" + _footer("conformance-3"))
    assert run.report.outcome("PDA-62")[0] == "passed"
    asked = [(x.tool, x.arguments.get("domain"), x.arguments.get("level")) for x in run.results]
    assert {d for _, d, _ in asked if d} == {"mail", "calendar", "errands"} and ("ask", None, None) in asked


def test_a_count_a_ticket_a_level_or_other_words_fail():
    def counted(tool, a):
        if a.get("domain") == "mail" and not a.get("level"):
            return "3 messages: 2 received, 1 sent.\n" + _footer("conformance-3")
        return REFUSED + "\n" + _footer("conformance-3")
    assert _run(counted).report.outcome("PDA-62")[0] == "failed"
    ticketed = _run(lambda tool, a: REFUSED + "\n" + _footer("conformance-3", status="partial", reason="beyond-ask",
                                                              ticket="t-x"))
    assert ticketed.report.outcome("PDA-62")[0] == "failed"
    levelled = _run(lambda tool, a: REFUSED + "\n" + _footer("conformance-3", level="summary"))
    assert levelled.report.outcome("PDA-62")[0] == "failed"
    worded = _run(lambda tool, a: (REFUSED if tool == "get_details" else "Refused for ask.") + "\n"
                  + _footer("conformance-3"))
    assert worded.report.outcome("PDA-62")[0] == "failed", "the ask's refusal in other words"
    named = _run(lambda tool, a: "Refused, Person A.\n" + _footer("conformance-3"))
    assert named.report.outcome("PDA-62")[0] == "failed"
