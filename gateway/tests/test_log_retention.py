"""DR-77 (round 1, privacy MEDIUM): the log keeps that a value crossed, to whom, at what level and
under which placeholder, never a contact detail's released value; full-level text no longer than a
ticket's detail is kept (the hour), then a fixed mark, by the one change the log takes. Without a
store: the collection's log entry against a fake connection, and the schema's and the roles' text.
With the store: gateway/tests/test_log.py."""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from types import SimpleNamespace

from gateway import core
from gateway.placeholders import Session

REPO = Path(__file__).resolve().parents[2]
NOW = dt.datetime(2026, 10, 5, 16, 0, tzinfo=dt.timezone.utc)
# the contract in force when the ticket is collected: no domain at none (DR-391: get_answer refuses one there)
LEVELS = {d: ("basics", "ask") for d in ("mail", "calendar", "errands")}
VALUE = "briony.ashdown@example.org"


class FakeConn:
    """A connection that answers the ticket's look-up with a released contact ticket."""

    def __init__(self, detail: dict):
        self.detail, self.done = json.dumps(detail), []

    def execute(self, sql, params=()):
        self.done.append(sql)
        row = ("released", self.detail, "errands") if sql.lstrip().startswith("select state, detail") else None
        return SimpleNamespace(fetchone=lambda: row)

    def commit(self):
        pass


def _collect(detail: dict):
    logged = []
    gateway = core.Gateway(core.Config(connect=None, today=NOW.date(), clock=lambda: NOW,
                                       log=lambda conn, entry: logged.append(entry)))
    contract = SimpleNamespace(caller="c", name="c@1", levels=LEVELS)
    entry = {"at": NOW, "caller_id": "c", "contract": "c@1", "session_id": "s", "tool": "get_answer",
             "domain": None, "purpose": None, "question": None, "status": None, "reason": None, "rule": None,
             "level": None, "ticket_id": None, "crossed": {}}
    result = gateway._collect(FakeConn(detail), contract, Session(), {"ticket": "t-made-up"}, entry, NOW)
    return result, logged[0]


def test_a_released_contact_detail_goes_to_the_caller_and_never_into_the_log():
    held = {"kind": "contacts", "contacts": [{"record": 2, "placeholder": "[an email]", "value": VALUE,
                                              "label": "an email", "of": None}]}
    result, entry = _collect(held)
    assert f"2. [an email]: {VALUE}" in result.text
    assert VALUE not in json.dumps(entry, default=str)
    assert f"2. [an email]: {core.RELEASED_VALUE}" in entry["crossed"]["text"]
    assert entry["crossed"]["records"] == 1 and entry["level"] == "full"


def _collect_in(session: Session, detail: dict):
    logged = []
    gateway = core.Gateway(core.Config(connect=None, today=NOW.date(), clock=lambda: NOW,
                                       log=lambda conn, entry: logged.append(entry)))
    entry = {"at": NOW, "caller_id": "c", "contract": "c@1", "session_id": "s", "tool": "get_answer",
             "domain": None, "purpose": None, "question": None, "status": None, "reason": None, "rule": None,
             "level": None, "ticket_id": None, "crossed": {}}
    result = gateway._collect(FakeConn(detail), SimpleNamespace(caller="c", name="c@1", levels=LEVELS), session,
                              {"ticket": "t-made-up"}, entry, NOW)
    return gateway, result, logged[0]


def test_an_owned_released_email_is_nowhere_in_the_log_not_even_in_the_placeholder_map():
    """Round 2, privacy MEDIUM (probe_log_key): the caller met Person A, collects [email of Person A];
    the map keeps a keyed hash of her key, never her address, and it resolves only while the session lives."""
    session = Session()
    person = session.placeholder("person", VALUE)
    held = {"kind": "contacts", "contacts": [{"record": 2, "placeholder": f"[email of {person}]", "value": VALUE,
                                              "label": "email", "of": person}]}
    gateway, result, entry = _collect_in(session, held)
    assert f"[email of {person}]: {VALUE}" in result.text
    assert VALUE not in json.dumps(entry, default=str) and "ashdown" not in json.dumps(entry, default=str)
    [(shown, ref)] = entry["crossed"]["placeholders"].items()
    assert shown == person and re.fullmatch(r"person [0-9a-f]{32}", ref)
    gateway.sessions._sessions[("c", "s")] = session
    assert gateway.resolve_log_ref("c", "s", ref) == (person, "person", VALUE)
    assert gateway.resolve_log_ref("c", "other", ref) is None
    again = core.Gateway(core.Config(connect=None, today=NOW.date()))
    again.sessions._sessions[("c", "s")] = session
    # a restarted gateway's key is new: the old entries name no one
    assert again.log_ref("person", VALUE) != ref and again.resolve_log_ref("c", "s", ref) is None


def test_the_person_selector_is_logged_only_as_a_placeholder_of_the_session():
    session = Session()
    person = session.placeholder("person", VALUE)
    assert core._logged_arguments({"person": person, "domain": "mail"}, session) == {"person": person, "domain": "mail"}
    for written in ("Briony Ashdown", VALUE, "Person Z"):
        assert core._logged_arguments({"person": written}, session) == {"person": core.NOT_A_PLACEHOLDER}


def test_a_released_level_detail_is_logged_as_it_crossed_until_the_hour():
    held = {"kind": "level", "level": "basics", "records": [{"record": 1, "line": "Lunch with Person A"}]}
    result, entry = _collect(held)
    assert "1. Lunch with Person A" in result.text and "1. Lunch with Person A" in entry["crossed"]["text"]


def _sql() -> str:
    return (REPO / "store" / "schema" / "50_gateway.sql").read_text(encoding="utf-8")


def test_the_wipe_is_the_one_change_the_log_takes_and_its_mark_is_the_gateways():
    sql = _sql()
    wipe = sql[sql.index("create or replace function gateway.wipe_log_text"):]
    wipe = wipe[:wipe.index("$$;") + 3]
    assert "security definer set search_path = pg_catalog, pg_temp" in wipe
    assert "at < least(asked, now()) - interval '1 hour'" in wipe, "never earlier than the store's own clock allows"
    assert "where level = 'full' and crossed ? 'text'" in wipe
    assert "revoke all on function gateway.wipe_log_text(timestamptz) from public;" in sql
    trigger = sql[sql.index("create or replace function gateway.log_is_append_only"):]
    trigger = trigger[:trigger.index("$$;")]
    assert "'gateway.wipe_log_text(timestamptz)'::regprocedure" in trigger and "current_user" in trigger
    for column in ("log_id", "at", "caller_id", "tool", "purpose", "question", "status", "level", "ticket_id"):
        assert f"new.{column}" in trigger and f"old.{column}" in trigger
    marks = set(re.findall(r"\[full-level text wiped[^\]]*\]", sql))
    assert marks == {core.LOG_TEXT_WIPED}, marks
    roles = (REPO / "store" / "initdb" / "20_roles.sh").read_text(encoding="utf-8")
    assert re.findall(r"grant execute on function [^;]+;", roles) == [
        'grant execute on function gateway.wipe_log_text(timestamptz) to :"gateway";']


def test_each_sweep_asks_the_store_to_wipe_with_the_gateways_clock():
    conn = FakeConn({})
    core.sweep(conn, NOW)
    assert conn.done[-1] == "select gateway.wipe_log_text(%s)"


def test_a_records_fixed_words_are_told_apart_within_that_record_alone():
    """DR-100: below full a contact detail in free text is a fixed word with no number; each occurrence
    is held on its own (two equal values are two items), and the release and its log entry tell a
    record's two apart by their order in that record alone, never by an index across records."""
    other = "quentin@example.org"
    held = {"kind": "contacts", "contacts": [
        {"record": 1, "placeholder": "[an email]", "value": VALUE, "label": "an email", "of": None},
        {"record": 2, "placeholder": "[an email]", "value": other, "label": "an email", "of": None},
        {"record": 2, "placeholder": "[an email]", "value": other, "label": "an email", "of": None},
        {"record": 2, "placeholder": "[a phone]", "value": "555-0142", "label": "a phone", "of": None}]}
    result, entry = _collect(held)
    assert f"1. [an email]: {VALUE}" in result.text
    assert f"2. [an email] (1 of 2 in this record): {other}" in result.text
    assert f"2. [an email] (2 of 2 in this record): {other}" in result.text
    assert "2. [a phone]: 555-0142" in result.text
    assert other not in json.dumps(entry, default=str) and VALUE not in json.dumps(entry, default=str)
    assert f"2. [an email] (2 of 2 in this record): {core.RELEASED_VALUE}" in entry["crossed"]["text"]
