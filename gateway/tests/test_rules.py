"""Callers, contracts and levels in the store: seeded from the settings (PDA-11 for a caller not
listed), one contract in force with past versions kept (PDA-7), a level change taking effect on
the caller's next call (PDA-19), a caller switched off refused on every tool (PDA-6), and budgets
(PDA-10)."""

from __future__ import annotations

import datetime as dt
import textwrap

import pytest

from gateway import core, rules
from gateway.tests.conftest import ANCHOR, NOW, ZONE, details
from pda import settings as settings_module


def _settings(tmp_path, text: str):
    path = tmp_path / "settings.yaml"
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return settings_module.load(path)


def test_the_settings_seed_new_callers_and_leave_existing_ones_as_the_user_set_them(tmp_path, connect):
    name = "seeded-" + dt.datetime.now().strftime("%H%M%S%f")
    settings = _settings(tmp_path, f"""
        callers:
          {name}:
            kind: local
            mail: {{level: basics, beyond: never}}
            budget: {{requests: 7, minutes: 60}}
        """)
    with connect() as conn:
        assert name in rules.seed(conn, settings)
        c = rules.contract(conn, name)
        assert (c.kind, c.version, c.budget_requests, c.budget_period) == ("local", 1, 7, dt.timedelta(hours=1))
        assert c.levels == {"mail": ("basics", "never"), "calendar": ("none", "ask"), "errands": ("none", "ask")}
        rules.change(conn, name, levels={"mail": {"level": "full"}})
        assert name not in rules.seed(conn, settings), "a caller already there is the user's to change"
        assert rules.contract(conn, name).levels["mail"] == ("full", "never")


def test_a_caller_not_listed_starts_at_none_everywhere(connect):
    """PDA-11, DR-391: nothing until the user gives more."""
    with connect() as conn:
        with conn.transaction():
            rules.add_caller(conn, "unlisted-caller", kind="local")
        c = rules.contract(conn, "unlisted-caller")
        stored = conn.execute("select distinct level from gateway.levels where caller_id = 'unlisted-caller'").fetchall()
    assert all(level == ("none", "ask") for level in c.levels.values())
    assert stored == [("none",)]
    assert c.name == "unlisted-caller@1" and c.budget_requests == rules.START_BUDGET["requests"]


def test_a_level_change_takes_effect_on_the_next_call_and_keeps_the_old_version(gateway, caller, connect):
    name = caller(errands=("summary", "ask"))
    first = details(gateway, name, domain="errands", level="basics")
    assert first.fields["level"] == "summary" and first.fields["contract"] == f"{name}@1"
    with connect() as conn:
        assert rules.change(conn, name, levels={"errands": {"level": "basics"}}) == 2
    second = details(gateway, name, domain="errands", level="basics")
    assert second.fields["level"] == "basics" and second.fields["contract"] == f"{name}@2"
    assert second.status == "ok"
    with connect() as conn:
        versions = conn.execute("select version, in_force from gateway.contracts where caller_id = %s order by version",
                                (name,)).fetchall()
        logged = conn.execute("select contract, level from gateway.log where caller_id = %s order by log_id",
                              (name,)).fetchall()
    assert versions == [(1, False), (2, True)], "one contract in force; the past one kept (PDA-7)"
    assert logged == [(f"{name}@1", "summary"), (f"{name}@2", "basics")], "each entry names its own contract"


def test_a_caller_switched_off_is_refused_on_every_tool(gateway, caller, connect):
    name = caller()
    with connect() as conn:
        rules.switch(conn, name, False)
    results = [details(gateway, name, domain="mail"),
               gateway.call(name, "s", "ask", {"question": "What is on?", "purpose": "planning"}),
               gateway.call(name, "s", "get_answer", {"ticket": "t-anything"})]
    for result in results:
        assert (result.status, result.fields["reason"]) == ("refused", "caller-off")
    assert len({r.text.rsplit("given_at", 1)[0] for r in results}) == 1, "the same reason, the same words (PDA-3)"
    with connect() as conn:
        rules.switch(conn, name, True)
    assert details(gateway, name, domain="mail").status == "ok"


def test_an_unknown_caller_is_refused_without_a_contract(gateway):
    result = details(gateway, "nobody-knows-me", domain="mail")
    assert (result.status, result.fields["reason"]) == ("refused", "caller-off") and "contract" not in result.fields


def test_a_caller_over_its_budget_is_refused_until_the_period_ends(caller, connect):
    name = caller(budget={"requests": 2, "minutes": 60})
    clock = {"now": NOW}
    gateway = core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE, clock=lambda: clock["now"]))
    assert details(gateway, name, domain="errands").status == "ok"
    assert gateway.call(name, "s", "get_answer", {"ticket": "t-x"}).status == "unknown", "counts against none"
    assert details(gateway, name, domain="mail").status == "ok"
    over = details(gateway, name, domain="calendar")
    assert (over.status, over.fields["reason"]) == ("refused", "over-budget")
    assert details(gateway, name, domain="calendar").fields["reason"] == "over-budget", "refusals do not count"
    clock["now"] = NOW + dt.timedelta(hours=1)
    assert details(gateway, name, domain="calendar").status == "ok", "a new period"


def test_changes_are_refused_for_a_caller_or_level_that_does_not_exist(connect):
    with connect() as conn:
        with pytest.raises(rules.RuleError):
            rules.change(conn, "no-such-caller", levels={"mail": {"level": "full"}})
        with conn.transaction():
            rules.add_caller(conn, "change-check", kind="outside")
        with pytest.raises(rules.RuleError):
            rules.change(conn, "change-check", levels={"post": {"level": "full"}})
        with pytest.raises(rules.RuleError):
            rules.change(conn, "change-check", levels={"mail": {"level": "everything"}})
        assert rules.contract(conn, "change-check").version == 1
        assert rules.change(conn, "change-check", levels={"mail": {"level": "summary"}}) == 2
        assert rules.change(conn, "change-check", levels={"mail": {"level": "none"}}) == 3, "none is a level (DR-391)"
        assert rules.contract(conn, "change-check").levels["mail"] == ("none", "ask")


def test_the_store_takes_none_and_defaults_to_it(connect):
    """DR-391: the levels table's check holds none, and its default is none (50_gateway.sql, on a store made before
    none too: the file applied again puts both in place)."""
    with connect() as conn:
        found = conn.execute(
            "select pg_get_constraintdef(oid) from pg_constraint where conname = 'levels_level_check'").fetchone()
        default = conn.execute(
            "select column_default from information_schema.columns where table_schema = 'gateway' "
            "and table_name = 'levels' and column_name = 'level'").fetchone()
    assert "'none'" in found[0] and "'summary'" in found[0]
    assert default[0].startswith("'none'")
