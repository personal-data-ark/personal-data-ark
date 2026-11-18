"""P8: every crossing is logged before its answer leaves; when the log write fails, nothing goes out
but `status: unavailable` (PDA-40 to PDA-42), and the session keeps none of the placeholders and
the store none of the tickets the answer would have given."""

from __future__ import annotations

import json
import re

import psycopg
import pytest

from gateway import core, words
from gateway.tests.conftest import ALL, ANCHOR, NOW, ZONE, details


def _log(connect, caller):
    with connect() as conn:
        cur = conn.execute("select * from gateway.log where caller_id = %s order by log_id", (caller,))
        names = [d.name for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]


def test_an_answer_is_logged_with_what_crossed(gateway, caller, connect):
    name = caller(mail=("basics", "ask"))
    result = details(gateway, name, "logged", domain="mail", period="week", purpose="a summary for the user")
    [entry] = _log(connect, name)
    assert (entry["caller_id"], entry["contract"], entry["session_id"], entry["tool"]) == (name, f"{name}@1", "logged",
                                                                                         "get_details")
    assert (entry["domain"], entry["purpose"], entry["status"], entry["level"]) == ("mail", "a summary for the user",
                                                                                  "ok", "basics")
    assert entry["rule"] == "mail: basics, beyond ask" and entry["at"] == NOW
    assert entry["crossed"]["text"] == result.text.split("\n" + words.FOOTER_LINE)[0], "what crossed, as sent"
    shown = entry["crossed"]["placeholders"]
    # the map stays inside, in the log, each key as a keyed hash, never an address (DR-77, round 2)
    assert shown and all(p in result.text and re.fullmatch(r"(?:person|place|organisation) [0-9a-f]{32}", v)
                         for p, v in shown.items()), shown
    assert all(gateway.resolve_log_ref(name, "logged", v)[0] == p for p, v in shown.items()), "resolved while it lives"


@pytest.mark.parametrize("call,reason", [
    (lambda gw, name: gw.call(name, "s", "get_details", {"domain": "mail"}), "no-purpose"),
    (lambda gw, name: gw.call(name, "s", "get_details", {"domain": "post", "purpose": "x"}), "unknown-domain"),
])
def test_refusals_are_logged(gateway, caller, connect, call, reason):
    name = caller()
    call(gateway, name)
    [entry] = _log(connect, name)
    assert (entry["status"], entry["reason"]) == ("refused", reason)


def _failing(conn, entry):
    raise psycopg.errors.InsufficientPrivilege("the log refused the write")


@pytest.mark.parametrize("level,beyond", [("basics", "ask"), ("summary", "never")])
def test_when_the_log_write_fails_nothing_goes_out(caller, connect, people, level, beyond):
    name = caller(mail=(level, beyond))
    gateway = core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE, clock=lambda: NOW, log=_failing))
    with connect() as conn:
        tickets_before = conn.execute("select count(*) from gateway.tickets").fetchone()[0]
    result = details(gateway, name, "failing", domain="mail", level="full", period=ALL)
    assert result.status == "unavailable" and result.text.startswith(words.UNAVAILABLE)
    assert result.text.split("\n" + words.FOOTER_LINE)[0] == words.UNAVAILABLE, "no record, no count, no placeholder"
    assert "ticket" not in result.fields and "level" not in result.fields
    assert gateway.sessions.get(name, "failing").by_placeholder == {}, "the session kept nothing"
    with connect() as conn:
        assert conn.execute("select count(*) from gateway.tickets").fetchone()[0] == tickets_before
    assert _log(connect, name) == []
    # The same for a refusal: a refusal that cannot be logged does not go out either.
    refused = gateway.call(name, "failing", "get_details", {"domain": "mail"})
    assert refused.status == "unavailable"


def test_when_the_store_is_down_nothing_goes_out(caller):
    def down():
        raise psycopg.OperationalError("no store")
    gateway = core.Gateway(core.Config(connect=down, today=ANCHOR, zone=ZONE, clock=lambda: NOW))
    result = details(gateway, "anyone", domain="errands")
    assert result.status == "unavailable" and words.parse_footer(result.text)["status"] == "unavailable"


def test_the_log_is_append_only(gateway, caller, connect):
    name = caller()
    details(gateway, name, domain="errands")
    with connect() as conn:
        with pytest.raises(psycopg.Error, match="append-only"):
            conn.execute("update gateway.log set status = 'ok' where caller_id = %s", (name,))


# --- what the log keeps of a crossing at full (round 1, DR-77) -----------------------------------------

def _text(connect, name):
    return [(e["level"], e["crossed"].get("text"), e["crossed"].get("placeholders")) for e in _log(connect, name)]


def test_full_level_text_is_wiped_after_the_hour_and_nothing_else(gateway, caller, connect):
    name = caller(mail=("full", "ask"))
    result = details(gateway, name, "full", domain="mail", period="week", level="full")
    [(level, text, placeholders)] = _text(connect, name)
    assert level == "full" and text == result.text.split("\n" + words.FOOTER_LINE)[0]
    before = _log(connect, name)[0]
    for minutes, kept in ((59, True), (61, False)):
        later = core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE,
                                         clock=lambda m=minutes: NOW + core.dt.timedelta(minutes=m)))
        later.sweep()
        [after] = _log(connect, name)
        assert (after["crossed"]["text"] == text) is kept, minutes
    assert after["crossed"]["text"] == core.LOG_TEXT_WIPED
    assert {k: v for k, v in after.items() if k != "crossed"} == {k: v for k, v in before.items() if k != "crossed"}
    assert {k: v for k, v in after["crossed"].items() if k != "text"} == \
        {k: v for k, v in before["crossed"].items() if k != "text"}, "who, the counts and the map stay"


def test_basics_text_stays_and_a_clock_ahead_of_the_store_wipes_nothing_early(caller, connect):
    import datetime as dt

    real = dt.datetime.now(dt.timezone.utc)
    now = core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE, clock=lambda: real))
    full, basics = caller(mail=("full", "ask")), caller(mail=("basics", "never"))
    details(now, full, domain="mail", period=ALL, level="full")
    details(now, basics, domain="mail", period=ALL)
    ahead = core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE,
                                     clock=lambda: real + dt.timedelta(days=2)))
    ahead.sweep()
    assert _text(connect, full)[0][1] != core.LOG_TEXT_WIPED, "the store's own clock bounds the wipe"
    assert _text(connect, basics)[0][1] != core.LOG_TEXT_WIPED


def test_the_gateway_may_wipe_but_never_change_the_log_itself(gateway, caller, connect):
    name = caller(mail=("full", "ask"))
    details(gateway, name, domain="mail", period="week", level="full")
    with connect() as conn:
        assert conn.execute("select gateway.wipe_log_text(%s)", (NOW,)).fetchone()[0] >= 0
        conn.commit()
        with pytest.raises(psycopg.Error):
            conn.execute("update gateway.log set crossed = jsonb_set(crossed, '{text}', %s::jsonb) where caller_id = %s",
                         (json.dumps(core.LOG_TEXT_WIPED), name))
