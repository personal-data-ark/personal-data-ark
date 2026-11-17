"""The page's controller (DR-55), with a made-up script runner (never Hyper-V): the settings' VM
alone, the four actions alone, each with its one fixed command line, one action at a time; a
rebuild is done only when the new VM's agent answers and its network check passes."""

from __future__ import annotations

import io
import json
import threading

import pytest

from action_agent import controller

VM = "made-up-agent-vm"


class Runner:
    """Records each command line; answers like vm.ps1 would."""

    def __init__(self, state="Running", code=0, hold: threading.Event | None = None):
        self.calls, self.state, self.code, self.hold = [], state, code, hold

    def __call__(self, args, timeout):
        self.calls.append((args, timeout))
        if self.hold and args[-1] != "State":
            self.hold.wait(5)
        return self.code, f"[action agent VM] something\n{json.dumps({'state': self.state})}\n"


def make(runner=None, rebuilt=None):
    sent = []
    ctl = controller.Controller(VM, sent.append, runner=runner or Runner(), rebuilt=rebuilt)
    return ctl, sent


def finish(ctl):
    for t in ctl.threads:
        t.join(5)


def rid(n=1):
    return f"r-madeup{n:08d}"


def test_state_runs_the_one_fixed_command():
    runner = Runner(state="Off")
    ctl, sent = make(runner)
    ctl.handle({"id": rid(), "vm": VM, "action": "state"})
    assert sent == [{"id": rid(), "outcome": "done", "state": "off"}]
    (args, timeout), = runner.calls
    assert args == ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                    str(controller.SCRIPT), "-Action", "State"]


@pytest.mark.parametrize("action,word", [("start", "Start"), ("stop", "Stop"), ("rebuild", "Rebuild")])
def test_each_action_runs_its_fixed_command_then_reports(action, word):
    runner = Runner()
    ctl, sent = make(runner)
    ctl.handle({"id": rid(), "vm": VM, "action": action})
    finish(ctl)
    assert sent == [{"id": rid(), "outcome": "started"}, {"id": rid(), "outcome": "done", "state": "running"}]
    assert [c[0][-1] for c in runner.calls] == [word, "State"]
    assert all(c[0][:-1] == controller.argv("state")[:-1] for c in runner.calls)
    assert runner.calls[0][1] == controller.TIMEOUTS[action]


@pytest.mark.parametrize("request_,why", [
    ({"id": rid(), "vm": "someone-elses-vm", "action": "stop"}, "not-this-vm"),
    ({"id": rid(), "vm": VM.upper(), "action": "stop"}, "not-this-vm"),
    ({"id": rid(), "vm": VM, "action": "delete"}, "not-an-action"),
    ({"id": rid(), "vm": VM, "action": "Start"}, "not-an-action"),
    ({"id": rid(), "vm": VM, "action": "start; Remove-VM *"}, "not-an-action"),
    ({"id": rid(), "vm": VM, "action": ["start"]}, "not-an-action"),
    ({"id": rid(), "vm": VM, "action": "start", "args": "-Force"}, "bad-request"),
    ({"vm": VM, "action": "start"}, "bad-request"),
    ({"id": "../../x", "vm": VM, "action": "start"}, "bad-request"),
    (None, "bad-request"),
])
def test_another_vm_another_action_or_another_shape_is_refused_and_nothing_runs(request_, why):
    runner = Runner()
    ctl, sent = make(runner)
    ctl.handle(request_)
    assert sent[0]["outcome"] == "refused" and sent[0]["why"] == why
    assert runner.calls == []


def test_one_action_at_a_time():
    hold = threading.Event()
    runner = Runner(hold=hold)
    ctl, sent = make(runner)
    ctl.handle({"id": rid(1), "vm": VM, "action": "rebuild"})
    ctl.handle({"id": rid(2), "vm": VM, "action": "start"})
    ctl.handle({"id": rid(3), "vm": VM, "action": "state"})          # a state is still answered
    hold.set()
    finish(ctl)
    assert {"id": rid(2), "outcome": "refused", "why": "busy"} in sent
    assert {"id": rid(3), "outcome": "done", "state": "running"} in sent
    assert sent[-1] == {"id": rid(1), "outcome": "done", "state": "running"}
    ctl.handle({"id": rid(4), "vm": VM, "action": "stop"})           # free again afterwards
    finish(ctl)
    assert sent[-1] == {"id": rid(4), "outcome": "done", "state": "running"}


def test_a_failing_script_and_an_unclean_rebuild_are_failures():
    ctl, sent = make(Runner(code=1))
    ctl.handle({"id": rid(), "vm": VM, "action": "start"})
    finish(ctl)
    assert sent[-1] == {"id": rid(), "outcome": "failed", "why": "script-failed", "state": "other"}
    for found in ("agent-silent", "wall-failed"):
        ctl, sent = make(rebuilt=lambda found=found: found)
        ctl.handle({"id": rid(), "vm": VM, "action": "rebuild"})
        finish(ctl)
        assert sent[-1] == {"id": rid(), "outcome": "failed", "why": found, "state": "running"}


def test_a_rebuild_is_done_when_the_agent_answers_and_the_wall_holds():
    answers = iter(["silent", "silent", "answers"])
    now = [0.0]
    assert controller.wait_rebuilt(lambda: next(answers), lambda: True, wait_s=100, every=10,
                                   clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s)) == "done"
    assert controller.wait_rebuilt(lambda: "answers", lambda: False) == "wall-failed"
    now = [0.0]
    assert controller.wait_rebuilt(lambda: "silent", lambda: True, wait_s=30, every=10,
                                   clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s)) == "agent-silent"


def test_the_states_words_are_fixed():
    assert controller.parse_state('{"state": "Running"}') == "running"
    assert controller.parse_state('noise\n{"state": "Missing"}\n') == "missing"
    assert controller.parse_state('{"state": "<b>odd</b>"}') == "other"
    assert controller.parse_state("Traceback ...") == "other"


def test_the_link_says_hello_and_carries_lines_both_ways():
    class Proc:
        def __init__(self):
            self.stdin = io.StringIO()
            self.stdout = io.StringIO(json.dumps({"id": rid(), "vm": VM, "action": "state"}) + "\n" + "not json\n"
                                      + "x" * 5000 + "\n")

        def wait(self):
            return 0

    proc = Proc()
    seen = {}

    def popen(args, **kw):
        seen["args"] = args
        return proc

    ctl = controller.Controller(VM, lambda m: None, runner=Runner())
    why = controller.link_once("made-up-project", ctl, popen=popen, find=lambda project: "c0ffee")
    assert why == "the link ended"
    assert seen["args"] == ["docker", "exec", "-i", "c0ffee", "python", "-m", "web", "vm-link"]
    lines = [json.loads(x) for x in proc.stdin.getvalue().splitlines()]
    assert lines[0] == {"event": "hello", "vm": VM, "process": ctl.process}
    assert ctl.process.startswith("p-") and ctl.process != controller.Controller(VM, print).process
    assert lines[1] == {"id": rid(), "outcome": "done", "state": "running"}
    assert lines[2] == {"id": None, "outcome": "refused", "why": "bad-request"}
    assert len(lines) == 3                                             # the over-long line was dropped


class _Bounded:
    """A link's output read with a bound alone: readline(size) with size > 0, never iterated whole."""

    def __init__(self, text: str):
        import io

        self.inner, self.sizes = io.StringIO(text), []

    def readline(self, size=-1):
        assert size and size > 0, "an unbounded readline"
        self.sizes.append(size)
        return self.inner.readline(size)

    def __iter__(self):
        raise AssertionError("the link's output iterated without a bound")


def test_the_links_lines_are_read_with_a_bound():
    """(Round 1 review, infrastructure L5) An over-long line from the page's link is read in pieces and
    dropped, never held whole; the next line is still taken."""
    stream = _Bounded("y" * 1_000_000 + "\n" + json.dumps({"id": rid(), "vm": VM, "action": "state"}) + "\n")

    class Proc:
        stdin, stdout = io.StringIO(), stream

        def wait(self):
            return 0

    ctl = controller.Controller(VM, lambda m: None, runner=Runner())
    assert controller.link_once("made-up-project", ctl, popen=lambda a, **k: Proc(), find=lambda p: "c0ffee") == \
        "the link ended"
    assert max(stream.sizes) == controller.LINK_LINE_MAX + 1
    lines = [json.loads(x) for x in Proc.stdin.getvalue().splitlines()]
    assert lines[1:] == [{"id": rid(), "outcome": "done", "state": "running"}]
    exact = "z" * (controller.LINK_LINE_MAX - 1) + "\n"
    assert list(controller.read_lines(_Bounded(exact + "z" * controller.LINK_LINE_MAX + "\n" + "a\n"))) == [exact, "a\n"]


def test_no_page_container_no_link():
    ctl = controller.Controller(VM, lambda m: None, runner=Runner())
    assert controller.link_once("made-up-project", ctl, popen=None, find=lambda p: None) == "no page container"


def _inspected(env=("PDA_PAGE_VM_LINK=1",), cmd=("python", "-m", "web", "serve"), bindings=None, ports=None):
    return json.dumps([{"Config": {"Env": list(env), "Cmd": list(cmd), "Entrypoint": None},
                        "HostConfig": {"PortBindings": bindings or {}},
                        "NetworkSettings": {"Ports": ports or {"8080/tcp": None}}}])


def _docker(inspected: str, seen: list):
    def run(args, **kw):
        seen.append(args)
        out = "abc123\n" if args[1] == "ps" else inspected
        return type("Done", (), {"returncode": 0, "stdout": out})()
    return run


def test_the_page_container_is_found_by_its_compose_labels():
    seen = []
    assert controller.page_container("made-up-project", run=_docker(_inspected(), seen)) == "abc123"
    assert "label=com.docker.compose.project=made-up-project" in seen[0]
    assert "label=com.docker.compose.service=page" in seen[0]
    assert seen[1] == ["docker", "inspect", "--type", "container", "abc123"]


@pytest.mark.parametrize("inspected", [
    _inspected(env=("PDA_PAGE_VM_LINK=1", "PDA_PAGE_DEV=1")),
    _inspected(cmd=("python", "-m", "web", "serve", "--dev")),
    _inspected(bindings={"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "7403"}]}),
    _inspected(ports={"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "7403"}]}),
    "not json", "[]", "[{}]",
])
def test_a_page_container_in_development_mode_is_refused(inspected):
    """(the review, M1) A page in development mode trusts any local peer: the controller never
    links to it (nor to one it cannot read)."""
    assert controller.page_container("made-up-project", run=_docker(inspected, [])) is None
