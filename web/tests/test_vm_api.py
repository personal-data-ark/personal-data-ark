"""The action agent's VM on the page (stage J, DR-55), with no data store and no Hyper-V: the page's
API and its refusals, the link listener's (wrong peer, no token, a shape it does not know), and the
whole chain (page, link, controller) with a made-up script runner."""

from __future__ import annotations

import io
import json
import os
import socket
import threading
import time
from pathlib import Path

import pytest

from action_agent import controller
from web import server, vm
from web.tests.conftest import OTHER, start

VM = "made-up-agent-vm"
PROC = "p-madeupprocess1"


@pytest.fixture
def page():
    started = []

    def make(control):
        config = server.Config(owner="owner@example.org", names={}, connect=None, mode="demo",
                               trusted_peers=("127.0.0.1",), vm=control)
        httpd, client = start(config)
        started.append(httpd)
        return client

    yield make
    for httpd in started:
        httpd.shutdown()
        httpd.server_close()


def linked() -> vm.VmControl:
    control = vm.VmControl()
    assert control.report({"event": "hello", "vm": VM, "process": PROC})
    return control


def test_without_a_controller_the_page_says_so(page):
    client = page(None)
    assert client.get("/api/vm").json == {"set_up": False, "vm": None, "state": None, "busy": None, "last": None,
                                          "tasks": None, "ran": None, "changed": None}
    assert client.post("/api/vm", {"action": "start"}).status == 503
    quiet = page(vm.VmControl())                                     # listening, but no controller has asked
    reply = quiet.post("/api/vm", {"action": "start"})
    assert reply.status == 503 and reply.json["error"] == "no-controller"


def test_an_action_is_queued_for_the_settings_vm_and_one_at_a_time(page):
    control = linked()
    client = page(control)
    shown = client.get("/api/vm").json
    assert shown["set_up"] and shown["vm"] == VM and shown["busy"] is None
    assert control.next(0)["action"] == "state"                       # the page looked: its state is asked
    reply = client.post("/api/vm", {"action": "rebuild"})
    assert reply.status == 202 and reply.json["busy"] == "rebuild"
    queued = control.next(0)
    assert queued["vm"] == VM and queued["action"] == "rebuild" and queued["id"].startswith("r-")
    again = client.post("/api/vm", {"action": "stop"})
    assert again.status == 409 and again.json["error"] == "busy"
    control.report({"id": queued["id"], "outcome": "started"})
    assert client.get("/api/vm").json["busy"] == "rebuild"
    control.report({"id": queued["id"], "outcome": "failed", "why": "wall-failed", "state": "running"})
    shown = client.get("/api/vm").json
    assert shown["busy"] is None and shown["state"] == "running"
    assert shown["last"] == {"action": "rebuild", "outcome": "failed", "why": "wall-failed"}


@pytest.mark.parametrize("body", [{"action": "delete"}, {"action": "Start"}, {"action": "start", "vm": "other-vm"},
                                  {"action": "start", "args": "-Force"}, {}, ["start"], "start", {"action": ["start"]}])
def test_an_action_not_in_the_list_or_another_shape_is_refused(page, body):
    control = linked()
    client = page(control)
    reply = client.post("/api/vm", body)
    assert reply.status == 400 and reply.json["field"] == "action"
    assert control.next(0) is None


def test_the_owners_page_alone_and_its_write_header(page):
    control = linked()
    client = page(control)
    assert client.post("/api/vm", {"action": "start"}, login=OTHER).status == 403
    assert client.post("/api/vm", {"action": "start"}, login=None).status == 401
    assert client.post("/api/vm", {"action": "start"}, write_headers=False).status in (400, 403, 415)
    assert client.request("PATCH", "/api/vm", body={"action": "start"}).status == 405
    assert control.next(0) is None


def test_the_controllers_messages_of_unknown_shape_are_dropped():
    control = linked()
    for bad in ({"event": "hello", "vm": "Bad Name", "process": PROC}, {"event": "hello", "vm": VM}, {"event": "hello", "vm": VM, "process": "x"}, {"event": "state", "state": "<b>on fire</b>"},
                {"id": "r-x", "outcome": "exploded"}, {"id": "r-x", "outcome": "done", "why": "because I said"},
                {"id": "r-x", "outcome": "done", "text": "hello"}, ["hello"], None):
        assert not control.report(bad)
    assert control.vm == VM and control.state is None
    assert control.report({"event": "hello", "vm": "another-vm", "process": PROC}) and control.vm == "another-vm"


@pytest.fixture
def link(tmp_path):
    control = vm.VmControl()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    token_file = tmp_path / "link" / "link.token"
    httpd = vm.start_link(control, token_file, port)
    yield control, port, token_file
    httpd.shutdown()
    httpd.server_close()


def post(port, path, body, token):
    import urllib.error
    import urllib.request

    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers[vm.TOKEN_HEADER] = token
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(), method="POST",
                                     headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def test_the_link_listener_refuses_no_token_a_wrong_token_and_another_peer(link, monkeypatch):
    control, port, token_file = link
    token = token_file.read_text(encoding="ascii")
    assert post(port, "/v1/vm-link/report", {"event": "hello", "vm": VM, "process": PROC}, None) == (401, {"error": "no-token"})
    assert post(port, "/v1/vm-link/report", {"event": "hello", "vm": VM, "process": PROC}, "made-up-wrong") == (403, {"error": "wrong-token"})
    assert control.vm is None
    assert post(port, "/v1/vm-link/report", {"event": "hello", "vm": VM, "process": PROC}, token) == (200, {})
    assert post(port, "/v1/vm-link/report", {"event": "state", "state": "melting"}, token)[0] == 400
    assert post(port, "/v1/vm-link/elsewhere", {}, token)[0] == 404
    monkeypatch.setattr(vm, "LINK_PEER", "127.0.0.2")
    assert post(port, "/v1/vm-link/next", {}, token) == (403, {"error": "not-this-container"})
    with pytest.raises(ValueError, match="loopback"):
        vm.LinkServer(control, token, 0, host="0.0.0.0")


def test_the_whole_chain_with_a_made_up_runner(page, link):
    control, port, token_file = link
    client = page(control)
    calls, now = [], {"state": "Running"}

    def runner(args, timeout):
        calls.append(args[-1])
        now["state"] = {"Stop": "Off", "Start": "Running", "Rebuild": "Running"}.get(args[-1], now["state"])
        return 0, json.dumps(now)

    a_read, a_write = os.pipe()
    b_read, b_write = os.pipe()
    to_link, from_controller = os.fdopen(a_write, "w", buffering=1), os.fdopen(a_read, "r")
    to_controller, from_link = os.fdopen(b_write, "w", buffering=1), os.fdopen(b_read, "r")

    class Proc:
        stdin, stdout = to_link, from_link

        def wait(self):
            return 0

    ctl = controller.Controller(VM, lambda m: None, runner=runner, rebuilt=lambda: "done")
    threading.Thread(target=vm.link_main, args=(from_controller, to_controller, token_file, port), daemon=True).start()
    threading.Thread(target=controller.link_once, args=("made-up-project", ctl),
                     kwargs={"popen": lambda *a, **k: Proc(), "find": lambda p: "c0ffee"}, daemon=True).start()

    def wait_for(test, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            found = client.get("/api/vm").json
            if test(found):
                return found
            time.sleep(0.1)
        raise AssertionError(found)

    wait_for(lambda f: f["set_up"] and f["state"] == "running")
    assert client.post("/api/vm", {"action": "rebuild"}).status == 202
    done = wait_for(lambda f: f["last"] is not None)
    assert done["last"] == {"action": "rebuild", "outcome": "done"} and done["busy"] is None
    assert client.post("/api/vm", {"action": "stop"}).status == 202
    done = wait_for(lambda f: f["last"]["action"] == "stop")
    assert done["state"] == "off"
    assert "Rebuild" in calls and "Stop" in calls and set(calls) <= {"State", "Rebuild", "Stop"}
    to_link.close()
    to_controller.close()


def test_vm_link_without_the_servers_token_stops(tmp_path, capsys):
    assert vm.link_main(io.StringIO(""), io.StringIO(), tmp_path / "missing.token", 1) == 2


# --- the review: nothing stale handed out (M3), the state asked again (L9), never in dev mode (M1) ----


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_a_rebuild_the_page_reported_failed_is_never_handed_out_later():
    """The host side goes just after its last ask; the user taps Rebuild (still "linked"); hours
    later the page has failed it; the next day the controller starts again (a new process id), or
    the same process links again: nothing is handed out."""
    for second in ("p-restartedproc1", PROC):
        t = Clock()
        control = vm.VmControl(clock=t)
        assert control.report({"event": "hello", "vm": VM, "process": PROC})
        assert control.next(0) is None
        t.now += 30
        assert control.request("rebuild")["busy"] == "rebuild"
        t.now += 3 * 3600
        assert control.view()["last"] == {"action": "rebuild", "outcome": "failed", "why": "agent-silent"}
        t.now += 20 * 3600
        assert control.report({"event": "hello", "vm": VM, "process": second})
        assert control.next(0) is None


def test_a_request_no_controller_takes_within_a_minute_is_dropped_and_its_action_failed():
    t = Clock()
    control = vm.VmControl(clock=t)
    control.report({"event": "hello", "vm": VM, "process": PROC})
    control.request("stop")
    t.now += vm.QUEUED_MAX_S + 1
    assert control.next(0) is None
    assert control.view()["busy"] is None
    assert control.last == {"action": "stop", "outcome": "failed", "why": "agent-silent"}


def test_a_new_controller_process_drops_the_queue_and_fails_what_the_old_one_held():
    t = Clock()
    control = vm.VmControl(clock=t)
    control.report({"event": "hello", "vm": VM, "process": PROC})
    control.request("start")
    taken = control.next(0)
    assert taken["action"] == "start" and set(taken) == {"id", "vm", "action"}
    control.report({"event": "hello", "vm": VM, "process": PROC})            # the same process, a new link
    assert control.view()["busy"] == "start"
    control.report({"event": "hello", "vm": VM, "process": "p-anotherprocess"})
    assert control.view()["busy"] is None and control.last["why"] == "agent-silent"
    control.report({"id": taken["id"], "outcome": "done"})                    # the old one's late word
    assert control.last == {"action": "start", "outcome": "failed", "why": "agent-silent"}


def test_a_state_asked_and_lost_is_asked_again():
    t = Clock()
    control = vm.VmControl(clock=t)
    control.report({"event": "hello", "vm": VM, "process": PROC})
    control.view()
    assert control.next(0)["action"] == "state"                               # taken, then lost
    t.now += 5
    control.report({"event": "hello", "vm": VM, "process": PROC})            # still linked
    control.view()
    assert control.next(0) is None                                            # asked a moment ago
    t.now += vm.STATE_ASK_S
    control.report({"event": "hello", "vm": VM, "process": PROC})
    control.view()
    assert control.next(0)["action"] == "state"


def test_the_server_never_starts_the_vm_link_in_development_mode(monkeypatch, capsys):
    from web import __main__ as main

    started = []
    monkeypatch.setattr(vm, "start_link", lambda *a, **k: started.append(a))
    monkeypatch.setenv("PDA_PAGE_DEV", "1")
    monkeypatch.setenv("PDA_PAGE_VM_LINK", "1")
    code = main.main(["serve", "--mode", "demo", "--port", "7479", "--database", "made_up_user",
                      "--demo-database", "made_up_demo"])
    assert code == 2 and not started
    assert "never started in development mode" in capsys.readouterr().err


def test_the_dev_override_turns_the_vm_link_off():
    import re

    text = (Path(__file__).resolve().parents[2] / "deploy" / "compose.page-dev.yaml").read_text(encoding="utf-8")
    assert re.findall(r"(?m)^\s+PDA_PAGE_VM_LINK:\s*(\S*)", text) == ['""']


def test_the_tasks_word_and_their_last_result_reach_the_page_in_fixed_words_alone():
    """Part J3 (DR-64): the controller says whether the VM's SYSTEM tasks are registered (or stale:
    register again) and passes the last result a task wrote; anything else of that event is dropped."""
    control = linked()
    ran = {"action": "rebuild", "result": "failed", "at": "2026-11-17T09:30:00Z", "why": "seed-refused"}
    assert control.report({"event": "tasks", "tasks": "stale", "ran": ran, "changed": ["vm.ps1", "config.json"]})
    shown = control.view()
    assert shown["tasks"] == "stale" and shown["ran"] == ran and shown["changed"] == ["vm.ps1", "config.json"]
    for bad in ({"event": "tasks", "tasks": "maybe", "ran": None, "changed": []},
                {"event": "tasks", "tasks": "registered"},
                {"event": "tasks", "tasks": "registered", "ran": None},
                {"event": "tasks", "tasks": "stale", "ran": None, "changed": ["settings.yaml"]},
                {"event": "tasks", "tasks": "stale", "ran": None, "changed": ["vm.ps1", "vm.ps1"]},
                {"event": "tasks", "tasks": "stale", "ran": None, "changed": "vm.ps1"},
                {"event": "tasks", "tasks": "registered", "ran": None, "changed": ["vm.ps1"]},
                {"event": "tasks", "tasks": "registered", "ran": {**ran, "why": "folder-not-locked"}, "changed": []},
                {"event": "tasks", "tasks": "registered", "ran": {**ran, "why": "the disk said <b>no</b>"}, "changed": []},
                {"event": "tasks", "tasks": "registered", "ran": {**ran, "message": "free text"}, "changed": []},
                {"event": "tasks", "tasks": "registered", "ran": {**ran, "at": "yesterday"}, "changed": []},
                {"event": "tasks", "tasks": "registered", "ran": {**ran, "action": "format-disk"}, "changed": []},
                {"event": "tasks", "tasks": "registered", "ran": "done", "changed": []},
                {"event": "surprise", "tasks": "registered", "ran": None, "changed": []}):
        assert not control.report(bad), bad
    assert control.view()["tasks"] == "stale"
    assert control.report({"event": "tasks", "tasks": "registered", "ran": None, "changed": []})
    assert control.view()["ran"] is None and control.view()["changed"] == []
    assert control.report({"event": "tasks", "tasks": "registered", "ran": {**ran, "why": "busy"}, "changed": []})
    for why in ("task-failed", "task-silent", "seed-failed", "seed-refused", "secrets-unlocked"):
        assert why in vm.WHY
