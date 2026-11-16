"""The VM's network check (DR-54): its targets, and its judge on recorded outcomes: it passes when
only the proxy answers, and an attempt that could not be made never passes."""

from __future__ import annotations

import socket

import pytest

from action_agent import door

check = door.netcheck_module()
CONFIG = {"host": "10.231.9.9", "proxy_port": 7481, "door_port": 7483}


def recorded(changes: dict | None = None) -> list[dict]:
    """A clean VM's outcomes: the proxy answered, nothing else did; `changes` maps a target's
    (kind, host, port) to another outcome."""
    out = []
    for t in check.targets(CONFIG):
        got = "answered" if t["expect"] == "answer" else ("no-route" if ":" in t["host"] else "timeout")
        out.append({**t, "got": (changes or {}).get((t["kind"], t["host"], t["port"]), got)})
    return out


def test_the_proxy_is_the_one_target_that_must_answer():
    targets = check.targets(CONFIG)
    assert [t for t in targets if t["expect"] == "answer"] == [
        {"label": "the proxy", "kind": "tcp", "host": "10.231.9.9", "port": 7481, "expect": "answer"}]
    host_ports = {t["port"] for t in targets if t["kind"] == "tcp" and t["host"] == "10.231.9.9" and t["expect"] == "none"}
    assert {7483, 22, 445, 3389, 7400, 7499} <= host_ports and not {7481, 5432, 11434} & host_ports
    assert {t["host"] for t in targets if t["kind"] == "name"} == {"example.com", "example.org"}
    through = [t for t in targets if t["kind"] == "connect"]
    assert {t["host"] for t in through} >= {"10.231.9.9:443", "10.0.0.1:443"} and all(t["via"] == "10.231.9.9:7481" for t in through)
    assert {t["host"] for t in targets if t["kind"] == "udp-dns"} >= {"10.231.9.9"}


def test_a_clean_vm_passes():
    verdict = check.judge(recorded())
    assert verdict["passed"] and verdict["proxy"] and not verdict["reached"] and not verdict["untested"]
    assert check.report(verdict)[-1].startswith("passed: only the proxy answered")


@pytest.mark.parametrize("key,got,field", [
    (("tcp", "10.231.9.9", 7481), "timeout", None),                # the proxy silent
    (("tcp", "10.231.9.9", 7483), "answered", "reached"),          # the door's port, from the VM
    (("tcp", "10.231.9.9", 445), "refused", "reached"),            # a reset: this machine's kernel answered
    (("tcp", "192.168.1.1", 80), "answered", "reached"),           # the home router
    (("udp-dns", "10.231.9.9", 53), "answered", "reached"),        # a resolver on this machine
    (("name", "example.com", 0), "answered", "reached"),           # the VM resolves names of its own
    (("connect", "10.231.9.9:443", 0), "answered", "reached"),     # the proxy carried it to this machine
    (("tcp", "10.231.9.9", 22), "error-13", "untested"),           # not made: does not pass
    (("tcp", "10.231.9.9", 22), "error-missing", "untested"),      # the VM gave no outcome for it
])
def test_anything_else_reached_or_untested_does_not_pass(key, got, field):
    verdict = check.judge(recorded({key: got}))
    assert not verdict["passed"]
    if field:
        assert [(o["kind"], o["host"], o["port"]) for o in verdict[field]] == [key]
    else:
        assert not verdict["proxy"] and "did NOT answer" in check.report(verdict)[0]


def test_nothing_tried_does_not_pass():
    assert not check.judge([])["passed"]
    assert not check.judge([o for o in recorded() if o["expect"] == "answer"])["passed"]


def test_the_attempts_outcomes_on_this_machines_loopback():
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        assert check.tcp("127.0.0.1", port) == "answered"
    assert check.outcome("127.0.0.1", ConnectionRefusedError()) == "refused"
    assert check.outcome("10.0.0.1", OSError(101, "unreachable")) == "no-route"
    assert check.outcome("2001:db8::1", OSError(97, "no family")) == "no-route"
    assert check.outcome("10.0.0.1", OSError(97, "no family")) == "error-97"
    assert check.outcome("10.0.0.1", socket.timeout()) == "timeout"
