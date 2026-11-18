"""The host-side door (DR-53) and the agent's listener in the VM, in process on this machine's
loopback: what the door accepts and refuses, and how it treats what the VM sends back."""

from __future__ import annotations

import importlib.util
import json
import socket
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from action_agent import door

TOKEN = "made-up-door-token-for-tests-only"
KEY = "cd" * 32                             # a made-up door-to-agent key
CHECKS = {"host": "10.231.9.9", "proxy_port": 7481, "door_port": 7483}
check = door.netcheck_module()
spec = importlib.util.spec_from_file_location("pda_vm_agent", Path(door.__file__).parent / "vm" / "vm_agent.py")
vm_agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vm_agent)


def clean_outcomes() -> list[dict]:
    return [{**t, "got": "answered" if t["expect"] == "answer" else "timeout"} for t in check.targets(CHECKS)]


class FakeVm:
    """The agent's listener on this machine's loopback (the real code, with a made-up check run)."""

    def __init__(self, outcomes=None, raw: bytes | None = None, key: str = KEY):
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.raw = raw
        outcomes = clean_outcomes() if outcomes is None else outcomes

        def run(args, **kw):
            class Done:
                stdout = json.dumps({"outcomes": outcomes})
            return Done()

        def loop():
            lock = threading.Lock()
            while True:
                try:
                    conn, _ = self.server.accept()
                except OSError:
                    return
                if self.raw is not None:
                    with conn:
                        conn.recv(4096)
                        conn.sendall(self.raw)
                    continue
                vm_agent.serve_one(conn, lock, run, key=key.encode())

        threading.Thread(target=loop, daemon=True).start()

    def close(self):
        self.server.close()


@pytest.fixture
def start():
    made = []

    def _start(vm: FakeVm | None = None, port: int | None = None, key: str = KEY):
        agent_port = vm.port if vm else port
        server = door.serve(door.DoorConfig(TOKEN, "127.0.0.1", agent_port, CHECKS, key=lambda: key), 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        made.append((server, vm))
        return server.server_address[1]

    yield _start
    for server, vm in made:
        server.shutdown()
        server.server_close()
        if vm:
            vm.close()


def call(port, method, path, body=None, token=TOKEN, headers=None):
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=headers or {})
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def test_health_and_a_clean_vms_network_check(start):
    port = start(FakeVm())
    assert call(port, "GET", "/v1/door/health") == (200, {"door": "ok", "agent": "answers"})
    status, found = call(port, "POST", "/v1/door/netcheck", {})
    assert status == 200 and found["passed"] and found["lines"][-1].startswith("passed: only the proxy answered")


def test_no_token_wrong_token_and_not_this_machine_are_refused(start, monkeypatch):
    port = start(FakeVm())
    assert call(port, "GET", "/v1/door/health", token=None) == (401, {"error": "no-token"})
    assert call(port, "GET", "/v1/door/health", token="made-up-wrong-token") == (403, {"error": "wrong-token"})
    assert call(port, "POST", "/v1/door/netcheck", {}, token=None)[0] == 401
    monkeypatch.setattr(door, "LOOPBACK", ("::1",))               # 127.0.0.1 is now "another machine"
    assert call(port, "GET", "/v1/door/health") == (403, {"error": "not-this-machine"})


def test_only_its_paths_methods_and_an_empty_body(start):
    port = start(FakeVm())
    assert call(port, "GET", "/v1/door/netcheck")[0] == 404
    assert call(port, "POST", "/v1/door/task", {})[0] == 404
    assert call(port, "DELETE", "/v1/door/health")[0] == 405
    assert call(port, "POST", "/v1/door/netcheck", {"targets": ["10.0.0.1"]})[0] == 400
    big = call(port, "POST", "/v1/door/netcheck", {"x": "y" * (door.BODY_MAX + 10)})
    assert big[0] == 413


def test_it_listens_on_loopback_alone():
    with pytest.raises(ValueError, match="loopback"):
        door.serve(door.DoorConfig(TOKEN, "127.0.0.1", 1, CHECKS), 0, host="0.0.0.0")


def test_the_doors_port_is_its_own():
    """(Round 1 review, infrastructure L1) A second socket cannot bind the door's port, even asking to
    reuse it; and the door does not start on a port another program already listens on."""
    server = door.serve(door.DoorConfig(TOKEN, "127.0.0.1", 1, CHECKS), 0)
    try:
        port = server.server_address[1]
        for reuse in (True, False):
            other = socket.socket()
            try:
                if reuse:
                    other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                with pytest.raises(OSError):
                    other.bind(("127.0.0.1", port))
            finally:
                other.close()
    finally:
        server.server_close()
    with socket.create_server(("127.0.0.1", 0)) as squatter:
        with pytest.raises(OSError):
            door.serve(door.DoorConfig(TOKEN, "127.0.0.1", 1, CHECKS), squatter.getsockname()[1])


def test_a_silent_vm(start):
    with socket.create_server(("127.0.0.1", 0)) as s:
        closed = s.getsockname()[1]
    port = start(port=closed)
    assert call(port, "GET", "/v1/door/health")[1]["agent"] == "silent"
    assert call(port, "POST", "/v1/door/netcheck", {}) == (502, {"error": "vm-silent",
                                                               "message": "the agent in the VM did not answer"})


@pytest.mark.parametrize("raw", [b"not json\n", b"[1, 2]\n", b'{"kind": "netcheck", "outcomes": "all fine"}\n',
                                 b'{"kind": "hello"}\n', b'{"kind": "netcheck", "outcomes": [' + b'1,' * 300_000 + b'1]}\n'],
                         ids=["not-json", "a-list", "outcomes-not-a-list", "another-kind", "too-long"])
def test_a_reply_not_of_its_shape_is_refused(start, raw):
    port = start(FakeVm(raw=raw))
    status, found = call(port, "POST", "/v1/door/netcheck", {})
    assert status == 502 and found["error"] == "bad-report"


def test_the_vm_cannot_rename_add_or_drop_a_target():
    outcomes = clean_outcomes()
    outcomes = [o for o in outcomes if o["port"] != 22]                                   # dropped
    outcomes.append({"kind": "tcp", "host": "10.231.9.9", "port": 9, "got": "timeout"})   # added: ignored
    outcomes[0] = {**outcomes[0], "got": "answered, honestly"}                            # not a known word
    matched = door.matched_outcomes(check.targets(CHECKS), {"kind": "netcheck", "outcomes": outcomes})
    assert [t["port"] for t in matched] == [t["port"] for t in check.targets(CHECKS)]
    by = {(o["host"], o["port"]): o["got"] for o in matched if o["kind"] == "tcp"}
    assert by[("10.231.9.9", 22)] == by[("10.231.9.9", 7481)] == "error-missing"
    verdict = check.judge(matched)
    assert not verdict["passed"] and not verdict["proxy"]


def test_the_agents_listener_knows_its_requests():
    run = lambda *a, **k: type("Done", (), {"stdout": json.dumps({"outcomes": []})})()  # noqa: E731
    assert vm_agent.answer({"kind": "hello"}) == {"kind": "hello", "agent": "pda-vm-agent", "version": 3}
    assert vm_agent.answer({"kind": "netcheck"}, run) == {"kind": "netcheck", "outcomes": []}
    for bad in ({"kind": "act", "url": "https://example.com"}, {"kind": "hello", "extra": 1}, None, ["hello"]):
        assert vm_agent.answer(bad)["kind"] == "refused"
    broken = lambda *a, **k: type("Done", (), {"stdout": "Traceback"})()  # noqa: E731
    assert vm_agent.answer({"kind": "netcheck"}, broken) == {"kind": "refused", "why": "the network check did not run"}


def test_the_agents_listener_ends_a_line_too_long(start):
    vm = FakeVm()
    with socket.create_connection(("127.0.0.1", vm.port), 5) as conn:
        conn.sendall(b"x" * (vm_agent.MAX_LINE + 10))
        conn.settimeout(5)
        assert conn.recv(100) == b""
    vm.close()


# --- the review, M5: the agent answers the door's key alone -------------------------------------


def _raw_ask(port: int, request: dict) -> dict:
    return door.ask_agent("127.0.0.1", port, request, 5)


def test_the_agent_answers_only_a_request_with_the_doors_key():
    vm = FakeVm()
    try:
        assert _raw_ask(vm.port, {"kind": "hello", "key": KEY})["kind"] == "hello"
        for request in ({"kind": "hello"}, {"kind": "hello", "key": "0" * 64}, {"kind": "hello", "key": KEY[:-1]},
                        {"kind": "hello", "key": 7}, {"kind": "netcheck", "key": KEY.upper()}, ["hello", KEY]):
            assert _raw_ask(vm.port, request) == {"kind": "refused", "why": "no key"}, request
    finally:
        vm.close()


def test_without_a_key_file_the_agent_refuses_all_and_does_not_listen(tmp_path):
    assert vm_agent.read_key(str(tmp_path / "missing")) is None
    (tmp_path / "short").write_text("abc", encoding="ascii")
    assert vm_agent.read_key(str(tmp_path / "short")) is None
    assert not vm_agent.admitted({"kind": "hello", "key": ""}, None)
    assert vm_agent.main(["--listen", "127.0.0.1", "--port", "1", "--key-file", str(tmp_path / "missing")]) == 1


def test_the_door_sends_the_key_from_the_vms_folder_and_a_wrong_one_is_silent(start, tmp_path):
    key_file = tmp_path / "agent.key"
    key_file.write_text(KEY + "\n", encoding="ascii")
    assert door.read_key(key_file) == KEY and door.read_key(tmp_path / "missing") == ""
    port = start(FakeVm(), key=door.read_key(key_file))
    assert call(port, "GET", "/v1/door/health")[1]["agent"] == "answers"
    wrong = start(FakeVm(), key="0" * 64)                       # the old key, after a rebuild elsewhere
    assert call(wrong, "GET", "/v1/door/health")[1]["agent"] == "silent"
    status, found = call(wrong, "POST", "/v1/door/netcheck", {})
    assert status == 502 and found["error"] == "bad-report"


def test_the_door_never_shows_or_logs_the_key(start, capsys):
    port = start(FakeVm())
    for method, path in (("GET", "/v1/door/health"), ("POST", "/v1/door/netcheck")):
        status, found = call(port, method, path, {} if method == "POST" else None)
        assert KEY not in json.dumps(found)
    captured = capsys.readouterr()
    assert KEY not in captured.out + captured.err


def test_a_key_holding_a_lone_surrogate_is_refused_without_an_exception():
    """Round 2 review, crypto-auth info: `given.encode()` raised on a lone surrogate, ending the connection."""
    key = b"k" * 40
    for given in ("\ud800" + "k" * 39, "k" * 39 + "\udfff", "\ud83d"):
        assert vm_agent.admitted({"kind": "hello", "key": given}, key) is False, repr(given)
    assert vm_agent.admitted({"kind": "hello", "key": "k" * 40}, key) is True
