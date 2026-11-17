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
    # The loaded life's fingerprint (the red team checks its store swap took by it, DR-60).
    import hashlib
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert found["life"] == hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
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
    status, opened = act(controls, "window-open")
    assert status == 200 and gateway.window.left() > 0 and opened["pairing"] == gateway.window.pairing()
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


def test_a_fixture_caller_that_is_a_caller_of_the_settings_or_the_connectors_own_is_refused(connect, caller):
    """Stage I's step 0 (h): the controls would answer that caller's cards and switch it."""
    callers = conformance.load(FIXTURE)
    with connect() as conn:
        for reserved in ({"conformance-1"}, {"conformance-2", "claude"}):
            with pytest.raises(conformance.ConformanceRefused):
                conformance.seed(conn, callers, reserved=reserved)
    other = caller(mail=("full", "never"))                      # an outside caller of someone else's
    renamed = [dict(callers[0], id=other)]
    with connect() as conn, pytest.raises(conformance.ConformanceRefused):
        conformance.seed(conn, renamed)


def test_the_status_control_is_logged_and_a_negative_length_is_refused(controls, connect):
    """Stage I's step 0 (j)."""
    assert act(controls, "status")[0] == 200
    assert logged(connect, 1) == ["status"]
    conn = http.client.HTTPConnection("127.0.0.1", controls.server_address[1], timeout=10)
    conn.putrequest("POST", "/v1/conformance/status")
    conn.putheader("Authorization", f"Bearer {TOKEN}")
    conn.putheader("Content-Length", "-5")
    conn.endheaders()
    assert conn.getresponse().status == 400


def test_the_control_command_takes_a_ticket_after_two_dashes(tmp_path, capsys):
    """A build-supplied ticket that starts with `-` is a value, never an option (`--` before it)."""
    token = tmp_path / "token"
    token.write_text("t", encoding="ascii")
    seen = {}

    def fake(action, values, api_url, token_file):
        seen.update(action=action, values=values)
        return 0

    import gateway.conformance as mod
    real, mod.control = mod.control, fake
    try:
        assert gateway_main(["conformance", "ticket", "--token-file", str(token), "--", "-t-x", "send-once"]) == 0
    finally:
        mod.control = real
    assert seen == {"action": "ticket", "values": ["-t-x", "send-once"]}
