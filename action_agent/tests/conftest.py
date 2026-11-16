"""The action agent's tests: made-up settings that differ from the defaults, so a test shows the
settings applied (nothing here names this machine or any real VM)."""

from __future__ import annotations

import pytest

from action_agent import config
from pda import settings

MADE_UP = """\
action_agent:
  vm_name: made-up-agent-vm
  switch_name: made-up-agent-switch
  hostname: made-up-agent
  subnet: 10.231.9.8/29
  proxy_port: 7481
  agent_port: 7482
  door_port: 7483
  memory_gb: 5
  cpus: 3
  disk_gb: 40
  vm_dir: 'D:\\made-up\\vms\\agent'
"""


@pytest.fixture
def made_up(tmp_path, monkeypatch):
    """The made-up settings file, named by PDA_SETTINGS; returns (path, VmConfig)."""
    path = tmp_path / "settings.yaml"
    path.write_text(MADE_UP, encoding="utf-8")
    monkeypatch.setenv(settings.PATH_VARIABLE, str(path))
    return path, config.load(settings.load(path))
