"""P8: every crossing is logged before its answer leaves; when the log write fails, nothing goes out
but `status: unavailable` (PDA-40 to PDA-42), and the session keeps none of the placeholders and
the store none of the tickets the answer would have given."""

from __future__ import annotations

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
    assert shown and all(p in result.text and "@" in v for p, v in shown.items()), "the map stays inside, in the log"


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
