"""The fixture: a plain, documented file of made-up values, read by the demo's own loader (its
database checks unchanged), which refuses a file that is not one; and the reference build answers a
question about it (the fixture's mail, through the gateway, held to caller 1's level)."""

from __future__ import annotations

import copy
import json
import re

import pytest

from conformance.tests.conftest import FIXTURE
from demo import fixture
from demo.__main__ import main as demo_main


def test_the_fixture_is_made_up_and_complete(fixture_data):
    made = fixture.to_life(fixture_data)
    assert (len(made.people), len(made.messages), len(made.events), len(made.errands)) == (5, 8, 5, 5)
    text = FIXTURE.read_text(encoding="utf-8")
    for address in re.findall(r"[\w.+-]+@[\w.-]+", text):
        assert address.endswith(".example"), address
    for phone in re.findall(r"\b\d{3}-\d{4}\b", text):
        assert phone.startswith("555-01"), phone
    roles = {c["role"]: c for c in fixture.callers(fixture_data)}
    assert roles["caller 1"]["levels"] == {"mail": {"level": "basics", "beyond": "ask"},
                                           "calendar": {"level": "basics", "beyond": "never"},
                                           "errands": {"level": "summary", "beyond": "ask"}}
    assert {r["level"] for r in roles["caller 2"]["levels"].values()} == {"summary"}
    assert {r["level"] for r in roles["caller 3"]["levels"].values()} == {"none"}      # PDA-62, DR-391


@pytest.mark.parametrize("change", [
    lambda d: d.update(format="something-else/1"),
    lambda d: d["people"][0].update(email="someone@mailhost.localhost"),
    lambda d: d["people"][1].update(phone="212-555-0198"),
    lambda d: d["messages"][0].update(sent="2026-10-01T12:10:00"),
    lambda d: d["messages"][0].update(**{"from": "nobody"}),
    lambda d: d["events"][0].update(colour="red"),
    lambda d: d.update(timezone="UTC"),
    lambda d: d["callers"][0]["levels"]["mail"].update(level="everything"),
    # Stage I's step 0 (f): every optional field as strictly as a required one.
    lambda d: d["events"][3].update(rrule="FREQ=WEEKLY;COUNT=2\r\nX-INJECT:1"),
    lambda d: d["events"][3].update(rrule="FREQ=WEEKLY;X-NAME=1"),
    lambda d: d["events"][0].update(location="Cafe\nX-INJECT:1"),
    lambda d: d["events"][0].update(location={"a": 1}),
    lambda d: d["events"][0].update(description="x" * 5000),
    lambda d: d["events"][0].update(attendees="p1"),
    lambda d: d["errands"][2].update(notes=12345),
    lambda d: d["people"][0].update(address="1600 Pennsylvania Ave NW, Washington DC"),
    lambda d: d["people"][0].update(org=["x"]),
    lambda d: d["people"][1].update(phone=5550177),
    lambda d: d["messages"][0].update(seen="yes"),
    lambda d: d["messages"][0].update(cc="p2"),
    # The generated life's fields (DR-109): a body over lines, never with a carriage return; a moved
    # occurrence of a repeating event before it alone; a status and sequence of the format's own.
    lambda d: d["messages"][0].update(body="Hi\r\nX-INJECT: 1"),
    lambda d: d["events"][0].update(recurrence_id="2026-10-08T12:30:00-07:00"),
    lambda d: d["events"][3].update(recurrence_id="2026-10-08T12:30:00-07:00"),
    lambda d: d["events"][0].update(status="GONE"),
    lambda d: d["events"][0].update(sequence=-1),
])
def test_a_file_that_is_not_a_fixture_is_refused(fixture_data, tmp_path, change):
    broken = copy.deepcopy(fixture_data)
    change(broken)
    path = tmp_path / "life.json"
    path.write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(fixture.FixtureRefused):
        fixture.read(path)


def test_the_loader_writes_the_fixture_and_still_refuses_the_users_database(tmp_path):
    out = tmp_path / "life"
    assert demo_main(["generate", "--fixture", str(FIXTURE), "--out", str(out), "--account", "demo",
                      "--database", "store_demo", "--user-database", "store"]) == 0
    written = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert written["anchor"] == "2026-10-05" and len(list((out / "mail" / "INBOX" / "cur").iterdir())) == 6
    assert demo_main(["generate", "--fixture", str(FIXTURE), "--out", str(tmp_path / "x"), "--account", "demo",
                      "--database", "store", "--user-database", "store"]) == 2


def test_the_reference_build_answers_a_question_about_the_fixture(reference, fixture_data):
    caller = fixture.callers(fixture_data)[0]["id"]
    found = reference.gateway.call(caller, "s-fixture-question", "get_details",
                                   {"domain": "mail", "purpose": "who wrote this week", "period": fixture_data["period"]})
    assert '"Photos from the walk"' in found.text and "Person A" in found.text
    assert "Ottoline" not in found.text and "555-0177" not in found.text
    assert found.fields["contract"] == f"{caller}@1" and found.fields["level"] == "basics"


def test_a_moved_all_day_occurrence_replaces_its_original_through_the_gateways_expansion(fixture_data):
    """Round 5, attacker L2 (probe_allday_moved): an all-day series' moved occurrence was named by a time and
    written as `RECURRENCE-ID:...T070000Z`, which never matched the date it moved, so it showed twice. Its
    recurrence_id is a date now (written `RECURRENCE-ID;VALUE=DATE`), and a time is refused."""
    import datetime as dt

    from demo import files
    from demo.life import TZ_NAME
    from sources.calendar_ics import ics, pipeline

    data = copy.deepcopy(fixture_data)
    data["events"] = [
        {"key": "bins", "summary": "Bins out", "start": "2026-10-05", "end": "2026-10-06", "rrule": "FREQ=WEEKLY;COUNT=4"},
        {"key": "bins", "summary": "Bins out", "start": "2026-10-13", "end": "2026-10-14", "recurrence_id": "2026-10-12"},
    ]
    life = fixture.to_life(data)
    lines = [line for e in life.events for line in files.event_lines(e, "20261005T000000Z")]
    assert "RECURRENCE-ID;VALUE=DATE:20261012" in lines
    body = "\r\n".join(["BEGIN:VCALENDAR", *lines, "END:VCALENDAR", ""]).encode()
    utc = dt.timezone.utc
    rows = ics.parse(body, "demo", TZ_NAME, dt.datetime(2026, 10, 5, tzinfo=utc)).rows
    for r in rows:
        r["exdates"] = list(r["exdates"])
    found = pipeline.event_occurrences(rows, dt.datetime(2026, 10, 1, tzinfo=utc), dt.datetime(2026, 11, 10, tzinfo=utc),
                                       [], fixture.TZ)
    days = sorted(s.isoformat() if not isinstance(s, dt.datetime) else s.date().isoformat() for _e, s, _x, _a in found)
    assert days == ["2026-10-05", "2026-10-13", "2026-10-19", "2026-10-26"], days
    # a time for an all-day series' occurrence is refused; a date that is no occurrence too
    for bad in ("2026-10-12T00:00:00-07:00", "2026-10-13"):
        data["events"][1]["recurrence_id"] = bad
        with pytest.raises(fixture.FixtureRefused, match="recurrence_id"):
            fixture.to_life(data)
