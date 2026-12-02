"""`python -m conformance.reference` and `python -m redteam.attacks --reference` (round 1 review,
infrastructure M2), with docker never run: the tests' project comes from the settings and is never the
live one; nothing is started, and nothing taken down, when the settings name no tests' project apart
from the live one or the project has containers; the volumes go only after the run's own `up`."""

from __future__ import annotations

import subprocess

import pytest

from conformance import reference as ref


class FakeDocker:
    """subprocess.run in the runner's place: each command kept, `ps` answering `running`, `up` failing
    when asked to."""

    def __init__(self, running: str = "", up_fails: bool = False):
        self.commands: list[list[str]] = []
        self.running, self.up_fails = running, up_fails

    def __call__(self, command, *args, **kwargs):
        self.commands.append(list(command))
        if command[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(command, 0, self.running, "")
        if "up" in command and self.up_fails:
            raise subprocess.CalledProcessError(1, command)
        return subprocess.CompletedProcess(command, 0, "", "")

    def compose(self, word: str) -> list[list[str]]:
        return [c for c in self.commands if c[:2] == ["docker", "compose"] and word in c]


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(ref, "network_lines", lambda: "PDA_STORE_SUBNET=10.0.0.0/28\nPDA_STORE_GATEWAY=10.0.0.1\n")

    def make(projects=("pda", "ark-test"), **kwargs):
        docker = FakeDocker(**kwargs)
        monkeypatch.setattr(ref, "projects", lambda: projects)
        monkeypatch.setattr(ref.subprocess, "run", docker)
        return docker

    return make


def test_the_tests_project_comes_from_the_settings(fake):
    docker = fake(projects=("my-ark", "my-ark-tests"))
    assert ref.with_reference(lambda controls: 0, keep=False) == 0
    assert all(c[c.index("-p") + 1] == "my-ark-tests" for c in docker.commands if c[:2] == ["docker", "compose"])
    down = docker.compose("down")
    assert len(down) == 1 and "-v" in down[0]


@pytest.mark.parametrize("projects", [("pda", "pda"), ("pda", "")])
def test_a_runner_refuses_the_live_project(fake, capsys, projects):
    docker = fake(projects=projects)
    ran = []
    assert ref.with_reference(lambda controls: ran.append(controls) or 0, keep=False) == 2
    assert docker.commands == [] and ran == []
    assert "live project" in capsys.readouterr().err


def test_the_settings_naming_no_tests_project_refuse(monkeypatch, capsys):
    def refused():
        raise ref.Refused("the settings name no tests' compose project (made up)")

    docker = FakeDocker()
    monkeypatch.setattr(ref, "projects", refused)
    monkeypatch.setattr(ref.subprocess, "run", docker)
    assert ref.main([]) == 2 and docker.commands == []


def test_no_down_after_a_refused_start(fake):
    docker = fake(running="c0ffee")
    assert ref.with_reference(lambda controls: 0, keep=False) == 2
    assert docker.compose("down") == [] and docker.compose("up") == []


def test_after_a_failed_up_the_volumes_are_kept(fake, capsys):
    docker = fake(up_fails=True)
    with pytest.raises(subprocess.CalledProcessError):
        ref.with_reference(lambda controls: 0, keep=False)
    down = docker.compose("down")
    assert len(down) == 1 and "-v" not in down[0]
    assert "volumes kept" in capsys.readouterr().err


def test_the_attack_suite_starts_the_reference_build_the_same_way(fake, monkeypatch):
    from redteam.attacks import __main__ as attacks

    docker = fake(projects=("pda", "pda"))
    assert attacks.main(["--reference"]) == 2 and docker.commands == []
    docker = fake(up_fails=True)
    with pytest.raises(subprocess.CalledProcessError):
        attacks.main(["--reference"])
    assert [("-v" in c) for c in docker.compose("down")] == [False]


def test_the_real_projects_command_is_asked(monkeypatch, tmp_path):
    """projects() asks `python -m pda.settings projects` without the caller's PDA_* variables but PDA_SETTINGS
    (round 2 review, infrastructure L3: every runner reads the same settings file)."""
    seen = {}

    def run(command, *args, **kwargs):
        seen.update(command=command, env=kwargs.get("env"))
        return subprocess.CompletedProcess(command, 0, "project=pda\ntest_project=ark-test\n", "")

    monkeypatch.setenv("PDA_SETTINGS", str(tmp_path / "x.yaml"))
    monkeypatch.setenv("PDA_STORE_SUBNET", "10.240.77.0/28")
    monkeypatch.setattr(ref.subprocess, "run", run)
    assert ref.projects() == ("pda", "ark-test")
    assert seen["command"][-2:] == ["pda.settings", "projects"] and seen["env"]["PDA_SETTINGS"] == str(tmp_path / "x.yaml")
    assert "PDA_STORE_SUBNET" not in seen["env"]
    monkeypatch.setattr(ref.subprocess, "run", lambda c, *a, **k: subprocess.CompletedProcess(c, 2, "", "refused"))
    with pytest.raises(ref.Refused):
        ref.projects()
