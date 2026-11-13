"""The conformance mode (stage H2, DR-46), over the tests' store: refused for the user's own store,
before anything is written; the fixture's callers added as outside callers; the controls on the
loopback with their token alone, acting on the fixture's callers and their cards alone, each use
logged. Made-up values only."""

from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from gateway import conformance
from gateway.__main__ import main as gateway_main
from gateway.tests.conftest import details

FIXTURE = Path(__file__).resolve().parents[2] / "conformance" / "fixture" / "life.json"
TOKEN = "made-up-conformance-token"


def test_the_mode_is_refused_unless_the_made_up_life_is_served(test_store, capsys):
    for served in ("own", "unmarked"):
        with pytest.raises(conformance.ConformanceRefused):
            conformance.check(served)
    conformance.check("demo")
    assert gateway_main(["serve", "--mode", "own", "--conformance", str(FIXTURE), "--test"]) == 2
    assert "made-up life alone" in capsys.readouterr().err


@pytest.fixture
def controls(gateway, connect):
    callers = conformance.load(FIXTURE)
    with connect() as conn:
        conformance.seed(conn, callers)
        for c in callers:
            conn.execute("update gateway.callers set is_on = true where caller_id = %s", (c["id"],))
        conn.execute("update gateway.connector set is_on = true where one")
        conn.commit()
    server = conformance.ConformanceListener(("127.0.0.1", 0), gateway, TOKEN, callers,
                                             json.loads(FIXTURE.read_text(encoding="utf-8")))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def act(server, action, body=None, token=TOKEN):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
    conn.request("POST", f"/v1/conformance/{action}", json.dumps(body or {}),
                 {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    resp = conn.getresponse()
    return resp.status, json.loads(resp.read() or b"{}")


def logged(connect, most=4):
    with connect() as conn:
        return [r[0] for r in conn.execute("select status from gateway.log where tool = 'conformance' "
                                           "order by log_id desc limit %s", (most,)).fetchall()]


def test_the_controls_need_their_token_and_bind_the_loopback_alone(gateway, controls):
    assert act(controls, "status", token="wrong")[0] == 401
    status, found = act(controls, "status")
    assert status == 200 and found["callers"] == ["conformance-1", "conformance-2"] and found["lapse_seconds"] == int(gateway.config.lapse.total_seconds())
    with pytest.raises(ValueError):
        conformance.ConformanceListener(("0.0.0.0", 0), gateway, TOKEN, [], {})


def test_the_controls_act_on_the_fixtures_callers_alone_and_each_use_is_logged(gateway, controls, caller, connect):
    other = caller(mail=("basics", "ask"))
    assert act(controls, "caller", {"caller": other, "on": False})[0] == 400
    assert act(controls, "caller", {"caller": "conformance-1", "on": False}) == (200, {"caller": "conformance-1",
                                                                                     "on": False})
    assert details(gateway, "conformance-1", domain="mail").fields["reason"] == "caller-off"
    act(controls, "caller", {"caller": "conformance-1", "on": True})
    # A card of another caller's ticket is not the suite's to answer; one of the fixture's callers is.
    theirs = details(gateway, other, domain="mail", level="full").fields["ticket"]
    assert act(controls, "ticket", {"ticket": theirs, "answer": "send-once"})[0] == 404
    ours = details(gateway, "conformance-1", domain="mail", level="full").fields["ticket"]
    assert act(controls, "ticket", {"ticket": ours, "answer": "send-once"})[1]["state"] == "approved"
    assert act(controls, "window-open")[0] == 200 and gateway.window.left() > 0
    assert act(controls, "switch", {"on": False})[0] == 200
    assert details(gateway, "conformance-1", domain="mail").fields["status"] == "ok"   # not through the connector
    act(controls, "switch", {"on": True})
    assert logged(connect, 6) == ["switch", "switch", "window-open", "ticket", "caller", "caller"]


def test_the_controls_take_on_or_off_alone(tmp_path, capsys):
    from gateway import conformance

    token = tmp_path / "token"
    token.write_text("t", encoding="ascii")
    for action, args in (("switch", ["onn"]), ("switch", ["yes"]), ("caller", ["conformance-1", "yes"])):
        assert conformance.control(action, args, "http://127.0.0.1:9", token) == 2
        assert '"bad-request"' in capsys.readouterr().out
