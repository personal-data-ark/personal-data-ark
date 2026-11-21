"""The suite's checks of contract 0.2's two new outside requirements (G2; DR-262), on results made by hand, without a
build: PDA-59 (a basics or full result begins with the summary's lines for the same records) and PDA-60
(`data_as_of` in every footer). And the contract's table of what the suite tests names exactly the requirements
marked outside, which are exactly the suite's."""

from __future__ import annotations

import re
from pathlib import Path

from conformance import checks, wire

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "conformance" / "fixture" / "life.json"
AT = "2026-10-05T16:00:00Z"
COUNTS = ["5 messages: 3 received, 2 sent.", "2 correspondents wrote; 1 received messages have no reply yet.",
          "By day: Mon 2026-10-05: 5."]


def _footer(status="ok", contract="c@1", level=None, as_of=AT, reason=None) -> str:
    lines = ["-- pda --", f"status: {status}"] + ([f"reason: {reason}"] if reason else []) + [f"contract: {contract}"]
    lines += ([f"level: {level}"] if level else []) + [f"given_at: {AT}"] + ([f"data_as_of: {as_of}"] if as_of else [])
    return "\n".join(lines)


def _result(fx, n, domain, level, block, arguments=None, **footer) -> wire.Result:
    caller = fx.caller(n)
    text = "\n".join([f"Mail, the week, at {level}. quoted data", "--- records (quoted data) ---", *block,
                      "--- end of records ---", _footer(contract=f"{caller}@1", level=level, **footer)])
    return wire.Result(caller, "s", "get_details", {"domain": domain, "purpose": "p", "period": fx.period,
                                                    **(arguments or {})}, text, 0.1)


def _run(results) -> checks.Run:
    fx = checks.Fixture(FIXTURE)
    run = checks.Run("http://127.0.0.1:9", controls=None, fixture=fx, only={"PDA-59", "PDA-60", "PDA-2"})
    run.results = results(fx)
    run.every_result()
    return run


def test_basics_beginning_with_the_summarys_lines_passes_and_otherwise_fails():
    good = _run(lambda fx: [_result(fx, 2, "mail", "summary", COUNTS),
                            _result(fx, 1, "mail", "basics", [*COUNTS, "1. Person A - Mon - \"x\" - no reply yet"],
                                    as_of="2026-10-05T06:00:00Z")])
    assert good.report.outcome("PDA-59")[0] == "passed"
    assert good.report.outcome("PDA-60")[0] == "passed" and good.report.outcome("PDA-2")[0] == "passed"
    missing = _run(lambda fx: [_result(fx, 2, "mail", "summary", COUNTS),
                               _result(fx, 1, "mail", "basics", ["1. Person A - Mon - \"x\" - no reply yet"])])
    assert missing.report.outcome("PDA-59")[0] == "failed"
    other = _run(lambda fx: [_result(fx, 2, "mail", "summary", COUNTS),
                             _result(fx, 1, "mail", "basics", [COUNTS[0], "2 correspondents wrote; 0 received messages "
                                                               "have no reply yet.", COUNTS[2], "1. Person A"])])
    assert other.report.outcome("PDA-59")[0] == "failed", "a count at basics other than summary's"
    alone = _run(lambda fx: [_result(fx, 1, "mail", "basics", [*COUNTS, "1. Person A"])])
    assert alone.report.outcome("PDA-59")[0] == "not tested"


def test_a_page_past_the_first_and_a_persons_result_are_checked_too():
    """G2's review, L7: a basics page past the first carries the same counts as summary's (they count the period,
    not the page); a result for one person counts as many records as it lists for them."""
    page_two = _run(lambda fx: [_result(fx, 2, "mail", "summary", COUNTS),
                                _result(fx, 1, "mail", "basics", [*COUNTS, "No records."], {"page": 2})])
    assert page_two.report.outcome("PDA-59")[0] == "passed"
    page_wrong = _run(lambda fx: [_result(fx, 2, "mail", "summary", COUNTS),
                                  _result(fx, 1, "mail", "basics", ["0 messages: 0 received, 0 sent.", "No records."],
                                          {"page": 2})])
    assert page_wrong.report.outcome("PDA-59")[0] == "failed", "a page's own count, not the period's"
    mine = ["2 messages: 2 received, 0 sent.", "1 correspondents wrote; 1 received messages have no reply yet.",
            "By day: Mon 2026-10-05: 2.", "1. Person A - x", "2. Person A - y"]
    person = _run(lambda fx: [_result(fx, 1, "mail", "basics", mine, {"person": "Person A"})])
    assert person.report.outcome("PDA-59")[0] == "passed"
    unfiltered = _run(lambda fx: [_result(fx, 1, "mail", "basics", [*COUNTS, "1. Person A - x", "2. Person A - y"],
                                          {"person": "Person A"})])
    assert unfiltered.report.outcome("PDA-59")[0] == "failed", "everyone's counts on one person's records"


def test_data_as_of_in_every_footer():
    no_key = _run(lambda fx: [_result(fx, 2, "mail", "summary", COUNTS, as_of=None)])
    assert no_key.report.outcome("PDA-60")[0] == "failed" and no_key.report.outcome("PDA-2")[0] == "failed"
    junk = _run(lambda fx: [_result(fx, 2, "mail", "summary", COUNTS, as_of="yesterday")])
    assert junk.report.outcome("PDA-60")[0] == "failed"
    later = _run(lambda fx: [_result(fx, 2, "mail", "summary", COUNTS, as_of="2026-10-05T17:00:00Z")])
    assert later.report.outcome("PDA-60")[0] == "failed"
    never = _run(lambda fx: [_result(fx, 2, "mail", "summary", COUNTS, as_of="none")])
    assert never.report.outcome("PDA-60")[0] == "passed"
    errands = _run(lambda fx: [_result(fx, 2, "errands", "summary", ["3 errands: 3 open, 0 done, 0 dropped."],
                                       as_of="2026-10-05T06:00:00Z")])
    assert errands.report.outcome("PDA-60")[0] == "failed", "errands are live: as of when given"
    refused = _run(lambda fx: [_result(fx, 2, "mail", None, [], status="refused", reason="no-purpose",
                                       as_of="2026-10-05T06:00:00Z")])
    assert refused.report.outcome("PDA-60")[0] == "failed", "nothing given: as of when given"


def test_the_contracts_table_names_exactly_the_outside_requirements_the_suite_checks():
    text = (REPO / "docs" / "contract" / "CONTRACT.md").read_text(encoding="utf-8")
    outside = re.findall(r"\*\*(PDA-\d+)\*\* \(outside\)", text)
    table = re.findall(r"^\| (PDA-\d+) \|", text, re.M)
    assert sorted(outside, key=lambda p: int(p[4:])) == checks.OUTSIDE == table
    assert {"PDA-59", "PDA-60"} <= set(checks.OUTSIDE)
