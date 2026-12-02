"""INS-27: every command an agent runs answers in the envelope, with its documented exit codes (docs/designs/
install.md, section 10). Each command of section 5.3's tables, run with `--json` (or `--agent`) against
stand-ins, in its passing, failing and refused cases: stdout is one JSON object that `pda.output.validate`
accepts, `exit` equals the process's code, and the code is one docs/commands.md gives."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from pda import output, release
from pda.install.tests.conftest import ALL, ack, agent

REPO = Path(__file__).resolve().parents[3]
COMMANDS_MD = (REPO / "docs" / "commands.md").read_text(encoding="utf-8")


def documented() -> dict[str, set[int]]:
    """docs/commands.md's tables: each command's exit codes."""
    out = {}
    for line in COMMANDS_MD.splitlines():
        found = re.match(r"^\| `python -m ([^`]+)` \| ([0-9, ]+) \|", line)
        if found:
            name = re.sub(r" --json$", "", found.group(1))
            out[name] = {int(c) for c in found.group(2).split(",")}
    return out


DOCUMENTED = documented()
SEEN: dict[str, set[int]] = {}


def _seen(name: str, code: int) -> None:
    assert code in DOCUMENTED[name], (name, code, DOCUMENTED[name])
    SEEN.setdefault(name, set()).add(code)


# --- the envelope itself ------------------------------------------------------------------------------------------

def test_the_validator_takes_a_good_envelope_and_refuses_each_kind_of_bad_one():
    good = output.envelope("ark.install plan", [output.finding("preflight.passed", "pass", "git: found")])
    assert output.validate(good) == [] and good["ok"] and good["exit"] == 0
    bad = [
        {**good, "format": "personal-data-ark/result/0"},
        {k: v for k, v in good.items() if k != "data"},
        {**good, "exit": 3},
        {**good, "ok": False},
        {**good, "findings": [{"code": "NotACode", "level": "pass", "message": "m", "fix": None, "docs": None}]},
        {**good, "findings": [{"code": "a.b", "level": "loud", "message": "m", "fix": None, "docs": None}]},
        {**good, "findings": [{"code": "a.b", "level": "fail", "message": "m", "fix": None, "docs": None}]},
        {**good, "findings": [{"code": "a.b", "level": "info", "message": "m", "fix": {"by": "anyone", "run": "x"},
                               "docs": None}]},
        {**good, "user_steps": [{"run": "no words"}]},
    ]
    for each in bad:
        assert output.validate(each), each
    with pytest.raises(ValueError):
        output.emit({**good, "exit": 7})


# --- the installer's subcommands ----------------------------------------------------------------------------------

def _pairs(answers):
    return [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in answers.items()]


def test_the_installer_in_its_passing_failing_and_refused_cases(clone, docker, capsys, tmp_path, monkeypatch):
    def run(*argv):
        env = agent(capsys, *argv)
        _seen(f"ark.install {argv[0]}", env["exit"])
        return env

    run("explain", "demo")
    monkeypatch.setattr("pda.install.manifest.TOPICS_LATER", {"a-later-topic": "a later part"})
    run("explain", "a-later-topic")                           # a topic a later part writes: not done
    run("explain", "nothing-of-the-kind")
    run("questions")
    run("questions", "--stage", "nowhere")
    run("check")                                              # nothing answered: not done
    run("answer", "demo.page=perhaps")
    run("answer", "connect.local=stdio")                      # no ack: refused
    run("answer", *_pairs(ALL))
    run("answer", "connect.local=stdio", "--ack", ack(capsys, "connect.local"))
    run("apply", "--dry-run")
    run("apply")
    run("check")
    run("plan")
    run("start", "--dry-run")
    run("tour")                                               # the demo is not running yet: not done
    docker.set(health="demo", up_volumes=["ark-demo_store-data"])
    run("start")
    # Part 9: doctor reads the running demo; each removal lists first, and in agent mode needs --yes (not done: 1)
    run("doctor")
    run("doctor", "--bundle")
    run("doctor", "--since", "0")                             # refused
    for name in ("stop", "remove", "reset"):
        run(name, "--dry-run")
        run(name)
    run("tour")
    run("tour", "--list")
    run("tour", "--step", "no-such-step")                     # refused
    docker.set(up_fails=True)
    run("start")                                              # failing: not done
    docker.set(up_fails=False, health="own")
    run("start")                                              # refused, and taken down
    run("doctor")                                             # the demo is down: failing, not done
    # Part 6.1: secrets and connect --off
    run("secrets")                                            # no option needs one
    run("secrets", "--replace", "no_such_secret")             # refused
    run("connect", "--off", "funnel")                         # Funnel is not on: nothing done
    run("connect", "--off", "local")                          # Part 7.1: back to none, the user's removal named
    run("connect")                                            # neither option named: refused
    run("answer", "connect.funnel=true", "tunnel.tailnet=sample-tailnet-q7.ts.net", "--ack",
        ack(capsys, "connect.funnel"))
    run("secrets")                                            # the key is the user's step: not done
    lines = ["deploy/compose.yaml", "deploy/compose.connector.yaml", "deploy/compose.funnel.yaml"]
    docker.set(health="demo", up_fails=True, ps=[], projects=[{"Name": "ark-demo", "Status": "running(3)", "ConfigFiles":
                                                               ",".join(str((clone / f).resolve()) for f in lines)}])
    run("connect", "--off", "funnel")                         # the line without Funnel fails to come up: not done
    docker.set(up_fails=False)
    run("prepare")
    monkeypatch.setattr("pda.install.__main__.prepare_run", lambda argv, cwd: (1, "no network"))
    run("prepare")
    (clone / "settings.yaml").write_text("unknown: 1\n", encoding="utf-8")
    for name in ("plan", "apply", "check", "prepare"):
        run(name)
    monkeypatch.setattr("pda.upgrade.elevated", lambda: True)
    run("prepare")
    run("check")
    run("questions")
    for name in ("change", "adopt", "restore", "doctor", "stop", "remove", "reset"):
        argv = {"change": ["change", "demo.page"]}.get(name, [name])
        assert agent(capsys, *argv)["exit"] == 2
        SEEN.setdefault(f"ark.install {name}", set()).add(2)
    # Part 8.1, in a clone of its own: adopt and restore (an agent's, and a person's no), change (the wizard's)
    from pda.install import __main__ as main
    from pda.install.tests.test_drivers import Tty, fresh

    monkeypatch.setattr("pda.upgrade.elevated", lambda: False)
    docker.world_file.write_text("{}", encoding="utf-8")
    root = tmp_path / "part8"
    fresh(root, monkeypatch, ready=True)
    run("answer", *_pairs({**ALL, "machine.assistant": "model", "assistant.small_gpu": True}))
    run("apply")
    for name in ("adopt", "restore"):
        run(name)                                             # no hand edit: nothing to do
        (root / "settings.yaml").write_text("page:\n  today: 2026-10-05\n", encoding="utf-8")
        run(name, "--dry-run")
        monkeypatch.setattr("sys.stdin", Tty("no\n"))
        _seen(f"ark.install {name}", main.main([name]))       # a person's no: not done
        capsys.readouterr()
        run(name)
    from pda.install.tests.test_check import MARKER

    (root / "settings.yaml").write_text(f"store:\n  password: {MARKER}\n", encoding="utf-8")
    run("adopt")                                              # a password is never kept in the draft: refused
    run("restore")
    run("change", "demo.page")                                # an agent runs answer, apply and start: refused
    docker.set(health="demo", up_volumes=["ark-demo_store-data"])
    for lines in ("\ny\nn\n", "\ny\ny\n"):                     # keep the answer, write; start not now, then start
        monkeypatch.setattr("sys.stdin", Tty(lines))
        code = main.main(["--json", "change", "demo.page"])
        env = json.loads(capsys.readouterr().out)
        assert output.validate(env) == [] and env["exit"] == code
        _seen("ark.install change", code)
    for name, codes in DOCUMENTED.items():
        if name.startswith("ark.install "):
            assert SEEN.get(name) == codes, (name, SEEN.get(name), codes)


def test_a_bad_argument_in_agent_mode_is_a_refused_envelope(clone, capsys):
    from pda.install import __main__ as main

    code = main.main(["--agent", "answer", "--no-such-flag"])
    env = json.loads(capsys.readouterr().out)
    assert code == 2 and env["exit"] == 2 and env["findings"][0]["code"] == "refused.bad-argument"


def test_as_a_process_the_exit_is_the_envelopes():
    for argv, expected in ((["explain", "demo"], 0), (["explain", "no-such-topic"], 2), (["tour"], 2)):
        done = subprocess.run([sys.executable, "-m", "ark.install", "--agent", *argv], cwd=REPO, capture_output=True,
                              text=True, timeout=120, stdin=subprocess.DEVNULL)
        env = json.loads(done.stdout)
        assert output.validate(env) == [] and env["exit"] == done.returncode == expected


# --- the existing commands' --json --------------------------------------------------------------------------------

def _envelope(capsys, code: int, name: str) -> dict:
    said = capsys.readouterr()
    lines = said.out.splitlines()
    assert len(lines) == 1, said.out
    env = json.loads(lines[0])
    assert output.validate(env) == [] and env["exit"] == code
    _seen(name, code)
    return env


def _copy(tmp_path: Path) -> Path:
    copy = tmp_path / "ark-live"
    copy.mkdir()
    for args in (["init", "-q"], ["config", "--local", release.MARK, "true"]):
        subprocess.run(["git", "-c", "core.hooksPath=", *args], cwd=copy, check=True, capture_output=True)
    return copy


def test_pda_settings_check_and_demo_only(capsys, tmp_path, monkeypatch):
    from pda import settings

    monkeypatch.setattr(settings, "compose_problem", lambda *a, **k: None)
    monkeypatch.delenv(settings.PATH_VARIABLE, raising=False)
    monkeypatch.delenv(release.DIR_VARIABLE, raising=False)
    mine = tmp_path / "settings.yaml"
    mine.write_text("demo:\n  seed: 7\n", encoding="utf-8")
    monkeypatch.setenv(settings.PATH_VARIABLE, str(mine))
    env = _envelope(capsys, settings.main(["check", "--json"]), "pda.settings check")
    assert [f["code"] for f in env["findings"]] == ["settings.valid"]
    env = _envelope(capsys, settings.main(["demo-only", "--json"]), "pda.settings demo-only")
    assert [f["code"] for f in env["findings"]] == ["settings.made-up-life"]
    mine.write_text("gateway:\n  mode: own\npage:\n  mode: own\n", encoding="utf-8")
    env = _envelope(capsys, settings.main(["demo-only", "--json"]), "pda.settings demo-only")
    assert env["exit"] == 1 and env["findings"][0]["code"] == "settings.own-data"
    mine.write_text("unknown: 1\n", encoding="utf-8")
    env = _envelope(capsys, settings.main(["check", "--json"]), "pda.settings check")
    assert env["exit"] == 2 and "unknown key" in env["findings"][0]["message"]
    monkeypatch.setenv(release.DIR_VARIABLE, str(_copy(tmp_path)))
    env = _envelope(capsys, settings.main(["demo-only", "--json"]), "pda.settings demo-only")
    assert env["exit"] == 1 and "refused" in env["findings"][0]["message"]
    assert SEEN["pda.settings check"] == DOCUMENTED["pda.settings check"]
    assert SEEN["pda.settings demo-only"] == DOCUMENTED["pda.settings demo-only"]


def test_pda_gpu_check(capsys, tmp_path, monkeypatch):
    from pda import gpu, settings

    monkeypatch.delenv(release.DIR_VARIABLE, raising=False)
    monkeypatch.setenv(settings.PATH_VARIABLE, str(settings.EXAMPLE_FILE))
    monkeypatch.setattr(gpu, "cards", lambda *a, **k: None)
    env = _envelope(capsys, gpu.main(["check", "--json"]), "pda.gpu check")
    assert env["data"]["verdict"] == "warn" and env["findings"][-1]["code"] == "gpu.small"
    monkeypatch.setattr(gpu, "cards", lambda *a, **k: [("A made-up card", 24576, 24000)])
    env = _envelope(capsys, gpu.main(["check", "--json"]), "pda.gpu check")
    assert env["data"]["verdict"] == "pass" and env["data"]["memory_mib"] == 24576
    bad = tmp_path / "bad.yaml"
    bad.write_text("unknown: 1\n", encoding="utf-8")
    monkeypatch.setenv(settings.PATH_VARIABLE, str(bad))
    assert _envelope(capsys, gpu.main(["check", "--json"]), "pda.gpu check")["exit"] == 2
    assert SEEN["pda.gpu check"] == DOCUMENTED["pda.gpu check"]


def test_pda_release_check(capsys, tmp_path, monkeypatch):
    monkeypatch.delenv(release.DIR_VARIABLE, raising=False)
    env = _envelope(capsys, release.main(["check", "demo", "--json"]), "pda.release check")
    assert env["findings"][0]["code"] == "release.may-run" and env["data"]["copy"] is None
    copy = _copy(tmp_path)
    monkeypatch.setenv(release.DIR_VARIABLE, str(copy))
    env = _envelope(capsys, release.main(["check", "demo", "--json"]), "pda.release check")
    assert env["findings"][0]["code"] == "release.refused" and env["data"]["copy"] == str(copy)
    assert SEEN["pda.release check"] == DOCUMENTED["pda.release check"]


def test_deploy_leakscan(capsys, monkeypatch):
    from deploy import leakscan

    def fail(project):
        raise leakscan.ScanError("no Docker here")

    monkeypatch.setattr(leakscan, "containers", fail)
    env = _envelope(capsys, leakscan.main(["--json"]), "deploy.leakscan")
    assert env["exit"] == 2 and env["findings"][0]["code"] == "leak.could-not-run"
    for passed, code in ((True, 0), (False, 1)):
        monkeypatch.setattr(leakscan, "containers", lambda project: [{"service": "connector", "id": "c0ffee"}])
        monkeypatch.setattr(leakscan, "plan", lambda found, extra: ({}, {}))
        monkeypatch.setattr(leakscan, "probe", lambda cid, targets: {})
        monkeypatch.setattr(leakscan, "judge", lambda result, expect, p=passed: {"passed": p, "made-up": True})
        monkeypatch.setattr(leakscan, "report_lines", lambda verdict, project: ["leak scan: a made-up verdict"])
        env = _envelope(capsys, leakscan.main(["--json"]), "deploy.leakscan")
        assert env["exit"] == code and env["data"]["verdicts"]["passed"] is passed
    assert SEEN["deploy.leakscan"] == DOCUMENTED["deploy.leakscan"]


# --- UTF-8 whatever the console (DR-341) -----------------------------------------------------------------------------
# The demo's first install, Windows: the tour's curly quotes reached the agent as U+FFFD through a pipe.

_EMIT = ("import sys; from pda import output; "
         "sys.exit(output.emit(output.envelope('ark.install tour', data={'said': sys.argv[1]}, exit=0)))")
WORDS = "\u201cPick up dry cleaning\u201d \u2014 it\u2019s Friday \u2192 caf\u00e9 \u00b7 \u2713"


@pytest.mark.parametrize("encoding", [None, "cp1252", "utf-8", "ascii"], ids=["default", "cp1252", "utf-8", "ascii"])
def test_the_envelope_reaches_a_pipe_as_utf8_whatever_the_consoles_code_page(encoding):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    if encoding:
        env["PYTHONIOENCODING"] = encoding
    done = subprocess.run([sys.executable, "-c", _EMIT, WORDS], cwd=REPO, capture_output=True, timeout=60, env=env,
                          stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    line = done.stdout.decode("utf-8")                       # strict: any other bytes fail here
    assert line.endswith("\n") and line.count("\n") == 1
    assert json.loads(line)["data"]["said"] == WORDS and "\ufffd" not in line


def test_a_stream_with_no_byte_buffer_takes_the_text():
    import io
    out = io.StringIO()
    assert output.emit(output.envelope("ark.install tour", data={"said": WORDS}, exit=0), stream=out) == 0
    assert json.loads(out.getvalue())["data"]["said"] == WORDS
