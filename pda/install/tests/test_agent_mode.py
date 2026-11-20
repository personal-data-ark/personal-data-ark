"""INS-6: agent mode never prompts and never reads stdin (docs/designs/install.md, section 10): every subcommand
run with a stdin that fails any read, and as a process with stdin closed and with stdin a pipe holding text; a
step needing the user is a `user_steps` entry."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from pda.install.tests.conftest import agent, codes_of
from pda.install.tests.test_refusals import _argv, _subcommands

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


@pytest.mark.parametrize("name", sorted(_subcommands()))
def test_no_subcommand_reads_stdin(name, clone, capsys):
    env = agent(capsys, *_argv(name))                  # agent() fails on any read of stdin
    assert env["exit"] in (0, 1, 2)


def test_without_a_subcommand_agent_mode_is_plan_and_the_wizard_refuses_without_a_terminal(clone, capsys):
    assert agent(capsys)["command"] == "pda.install plan"
    assert codes_of(agent(capsys, flag="--json")) == ["refused.no-terminal"]


def test_a_step_only_the_user_can_take_is_a_user_step(clone, docker, capsys):
    docker.set(engine=False)
    env = agent(capsys, "plan")
    assert env["exit"] == 2 and env["user_steps"] and "Docker" in env["user_steps"][0]["say"]


def _process(*argv: str, stdin) -> subprocess.CompletedProcess:
    env = {**os.environ, "PDA_INSTALL_TEST": "1", "PDA_INSTALL_DOCKER": "false-docker-never-here",
           "PDA_INSTALL_GPU": "none"}
    return subprocess.run([sys.executable, "-m", "pda.install", "--agent", *argv], cwd=REPO, capture_output=True,
                          text=True, timeout=120, env=env, **stdin)


@pytest.mark.parametrize("stdin", [{"stdin": subprocess.DEVNULL}, {"input": "yes\ny\nconnector_ts_authkey\n"}],
                         ids=["closed", "a-pipe-holding-text"])
@pytest.mark.parametrize("argv", [["explain", "connect.funnel"], ["questions", "--stage", "connect"], ["tour"],
                                  ["secrets"], ["plan"]])
def test_as_a_process_it_answers_in_one_object_whatever_stdin_holds(argv, stdin):
    done = _process(*argv, stdin=stdin)
    lines = done.stdout.splitlines()
    assert len(lines) == 1, done.stdout + done.stderr
    env = json.loads(lines[0])
    assert env["exit"] == done.returncode
    assert "connector_ts_authkey\n" not in done.stdout
