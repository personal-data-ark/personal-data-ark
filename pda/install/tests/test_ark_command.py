"""The installer's command under the Ark's name (docs/designs/ark-rename.md, section 4; DR-311, DR-362):
`python -m ark.install` is `pda.install`'s own command line, and `python -m pda.install` keeps working for one
release, saying once on stderr that the command is now `python -m ark.install`, its stdout still the envelope alone."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def _run(module: str, *argv: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", module, *argv], cwd=REPO, capture_output=True, text=True,
                          timeout=120, stdin=subprocess.DEVNULL, encoding="utf-8")


def test_ark_install_is_the_installers_command_line():
    done = _run("ark.install", "--help")
    assert done.returncode == 0 and done.stdout.startswith("usage: python -m ark.install"), done.stdout[:200]
    assert "note:" not in done.stderr


def test_the_old_command_says_the_new_one_once_on_stderr_and_its_envelope_is_unchanged():
    old, new = _run("pda.install", "--agent", "no-such-command"), _run("ark.install", "--agent", "no-such-command")
    assert old.returncode == new.returncode == 2
    assert json.loads(old.stdout) == json.loads(new.stdout), "stdout stays the one envelope"
    assert old.stderr.count("python -m ark.install") == 1 and "note:" in old.stderr
    assert new.stderr == ""


def test_the_engine_prints_the_new_command():
    from pda.install import __main__ as main, codes, engine, remove

    assert main.AGENT == remove.AGENT == "python -m ark.install --agent"
    assert all("python -m pda.install" not in (c.fix[2] if c.fix else "") for c in codes.REGISTRY.values())
    assert engine.HEADER.startswith("# Written by python -m ark.install")


def test_a_settings_file_the_engine_wrote_before_the_rename_is_still_in_its_form():
    from pda.install import engine

    now = engine.HEADER.format(version=7) + "assistant:\n  model: made-up\n"
    before = now.replace("python -m ark.install", "python -m pda.install")
    assert engine._as_now(before) == now and engine._as_now(now) == now
    assert engine.read_back(before)[0] == 7


def test_an_older_python_is_told_in_one_line_what_is_needed():
    """The first command a new user types: on a Python older than 3.10 it says so plainly (with the Windows
    launcher's form), not in a traceback from inside the engine."""
    older = ("import runpy, sys; sys.version_info = (3, 9, 18, 'final', 0); "
             "runpy.run_module('ark.install', run_name='__main__')")
    done = subprocess.run([sys.executable, "-c", older, "--help"], cwd=REPO, capture_output=True, text=True,
                          timeout=120, stdin=subprocess.DEVNULL, encoding="utf-8")
    assert done.returncode == 1 and not done.stdout, done.stdout[:200]
    assert "Python 3.10 or newer is needed" in done.stderr and "py -m ark.install" in done.stderr, done.stderr
    assert "Traceback" not in done.stderr
