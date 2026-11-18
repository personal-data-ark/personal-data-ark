"""The fixture's moved-occurrence check (`demo/fixture._occurs`, standard library only) against the
gateway's own expansion (`sources/calendar_ics/recur.py`): over many rules the format accepts, a day
and time is an occurrence for one exactly when it is for the other; a rule the gateway does not expand
(BYDAY with MONTHLY or YEARLY) is refused by the format (DR-124)."""

from __future__ import annotations

import copy
import datetime as dt
import json
import random
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from demo import fixture
from demo.life import TZ, TZ_NAME
from sources.calendar_ics import recur

DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def _rule(rng: random.Random) -> str:
    freq = rng.choice(["DAILY", "WEEKLY", "MONTHLY", "YEARLY"])
    parts = [f"FREQ={freq}"]
    if rng.random() < .5:
        parts.append(f"COUNT={rng.randint(1, 12)}")
    elif rng.random() < .5:
        until = dt.date(2026, 9, 1) + dt.timedelta(days=rng.randint(0, 500))
        parts.append(f"UNTIL={until:%Y%m%d}" + rng.choice(["", f"T{rng.randint(0, 23):02d}0000Z"]))
    if rng.random() < .4:
        parts.append(f"INTERVAL={rng.randint(1, 3)}")
    if freq in ("DAILY", "WEEKLY") and rng.random() < .5:
        parts.append("BYDAY=" + ",".join(sorted(rng.sample(DAYS, rng.randint(1, 3)), key=DAYS.index)))
    return ";".join(parts)


def test_the_fixture_and_the_gateway_agree_on_every_occurrence():
    rng, zone = random.Random(5), ZoneInfo(TZ_NAME)
    end = dt.datetime(2028, 6, 1, tzinfo=dt.timezone.utc)
    disagree, rules = [], 0
    for _ in range(400):
        rule = _rule(rng)
        assert fixture.RRULE.match(rule), rule
        timed = rng.random() < .7
        first = dt.date(2026, 9, 1) + dt.timedelta(days=rng.randint(0, 30))
        start = dt.datetime.combine(first, dt.time(9, 30), TZ) if timed else first
        given = {o.astimezone(TZ) if timed else o for o in recur.occurrences(start, rule, zone if timed else None, end)}
        rules += 1
        for k in range(400):
            day = first + dt.timedelta(days=k)
            when = dt.datetime.combine(day, dt.time(9, 30) if timed else dt.time(), TZ)
            if fixture._occurs(start, rule, when) != ((when if timed else day) in given):
                disagree.append((rule, start, day))
    assert rules == 400 and disagree == []


@pytest.mark.parametrize("rule", ["FREQ=MONTHLY;BYDAY=TH", "FREQ=YEARLY;COUNT=2;BYDAY=MO"])
def test_a_rule_the_gateway_does_not_expand_is_refused(rule):
    with pytest.raises(recur.Unsupported):
        recur.parse_rule(rule)
    data = copy.deepcopy(fixture_data())
    event = next(e for e in data["events"] if e.get("rrule"))
    event["rrule"] = rule
    with pytest.raises(fixture.FixtureRefused, match="BYDAY"):
        fixture.to_life(data)


def fixture_data() -> dict:
    """The conformance suite's fixture: one weekly series among its events."""
    return json.loads((Path(__file__).resolve().parents[2] / "conformance" / "fixture" / "life.json").read_text(encoding="utf-8"))
