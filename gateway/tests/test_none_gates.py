"""The level none's gates that need no store (DR-391): `get_answer` refuses a ticket whose domain is at none now,
released or not, before its state is read; and a domain at none does not move a worded answer onto the below-full
path (it reads nothing, so a caller at full elsewhere is placed as at full everywhere)."""

from __future__ import annotations

import datetime as dt
import json
import types
from zoneinfo import ZoneInfo

import pytest

from gateway import ask, core, records, rules
from gateway.placeholders import Session
from gateway.scrub import Directory

NAME = "Briony Example"
CONFIG = types.SimpleNamespace(named_organisations={})


class _Row:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class _Conn:
    """Answers the ticket's select alone; anything else written would fail the test."""

    def __init__(self, row):
        self.row, self.sql = row, []

    def execute(self, sql, params=()):
        self.sql.append(sql)
        assert sql.lstrip().lower().startswith("select"), sql
        return _Row(self.row)


def _contract(**levels):
    full = {d: ("basics", "ask") for d in ("mail", "calendar", "errands")}
    return rules.Contract("c", "outside", True, 2, 500, dt.timedelta(days=1), {**full, **levels})


@pytest.mark.parametrize("state", ["released", "waiting", "collected"])
def test_get_answer_refuses_a_ticket_whose_domain_is_at_none_now(state):
    gateway = core.Gateway(core.Config(connect=None, today=dt.date(2026, 10, 5), zone=ZoneInfo("UTC")))
    detail = json.dumps({"kind": "level", "level": "full", "records": [{"record": 1, "line": f"{NAME} wrote"}]})
    conn = _Conn((state, detail, "mail"))
    entry = {"crossed": {}}
    with pytest.raises(core.Refusal) as refused:
        gateway._collect(conn, _contract(mail=("none", "ask")), Session(), {"ticket": "t-x"}, entry, None)
    assert refused.value.reason == "no-access"
    assert entry["rule"] == "mail: none" and entry["domain"] == "mail" and entry["ticket_id"] == "t-x"
    assert len(conn.sql) == 1, "nothing written: the ticket is left as it is"


def _place(levels):
    contract = types.SimpleNamespace(levels={d: (lv, "never") for d, lv in levels.items()})
    lease = ask.Lease("ask", "c", "s", "p", reads=[{"domain": "mail", "level": "full"}],
                      seen=[("full", f"1. Mail from {NAME} <briony@example.test>: lunch")],
                      shown=[("briony@example.test", NAME, False)])
    original = records.directory
    records.directory = lambda conn, named=None: Directory({})
    try:
        return ask.place(None, CONFIG, contract, Session(), f"{NAME} wrote about lunch.", lease, "Who wrote?")[0]
    finally:
        records.directory = original


def test_a_domain_at_none_beside_full_keeps_the_answer_as_at_full():
    at_full = _place({"mail": "full", "calendar": "full", "errands": "full"})
    with_none = _place({"mail": "full", "calendar": "none", "errands": "none"})
    below = _place({"mail": "full", "calendar": "basics", "errands": "full"})
    assert NAME in at_full and with_none == at_full
    assert below != at_full, "below full elsewhere still takes the below-full path"
