"""The installer before `.venv` exists: a Python without PyYAML (DR-308; design section 4.0).

The demo's first install (a fresh Windows machine) stopped at the first command AGENTS.md gives, `python -m ark.install
--agent plan`, with `ModuleNotFoundError: No module named 'yaml'`; `doctor` did the same. Each test here runs the
installer as its own process with `yaml` made unimportable (`sys.modules["yaml"] = None`, as a Python without PyYAML
has it) against a clone of its own, and holds every output to the envelope.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from pda import output
from pda.install import engine, manifest

REPO = Path(__file__).resolve().parents[3]

# The installer's own entry, PyYAML blocked first; ROOT is the test's clone, and `prepare`'s two steps are recorded,
# never run (nothing is installed by a test).
WRAPPER = textwrap.dedent("""
    import sys
    sys.modules["yaml"] = None
    from pathlib import Path
    import pda.install.__main__ as main
    main.ROOT = Path(sys.argv[1])
    main.prepare_run = lambda argv, cwd: (0, "")
    code = main.main(sys.argv[2:])
    assert sys.modules["yaml"] is None, "PyYAML was imported"
    sys.exit(code)
""")


@pytest.fixture
def fresh(tmp_path) -> Path:
    root = tmp_path / "clone"
    (root / "deploy").mkdir(parents=True)
    return root


def run(root: Path, *argv: str) -> dict:
    env = {**os.environ, "PDA_INSTALL_TEST": "1", "PDA_INSTALL_DOCKER": "false-docker-never-here",
           "PDA_INSTALL_GPU": "none", "PYTHONPATH": str(REPO)}
    for name in ("PDA_SETTINGS", "PDA_STORE_OWN_DATA", "PDA_PRIVATE_NAMES"):
        env.pop(name, None)
    done = subprocess.run([sys.executable, "-c", WRAPPER, str(root), "--agent", *argv], cwd=REPO,
                          capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL, env=env)
    assert "Traceback" not in done.stderr and "No module named" not in done.stderr, done.stderr
    lines = done.stdout.splitlines()
    assert len(lines) == 1, done.stdout + done.stderr
    got = json.loads(lines[0])
    assert output.validate(got) == [] and got["exit"] == done.returncode, (got, done.stderr)
    return got


def codes_of(env: dict) -> list[str]:
    return [f["code"] for f in env["findings"]]


def test_plan_gives_the_orientation_without_pyyaml(fresh):
    env = run(fresh, "plan")
    # beside the orientation, the machine's read-only checks alone (DR-326): here Docker is never reachable
    found = codes_of(env)
    assert found[0] == "preflight.os" and {"preflight.docker-missing", "preflight.docker-not-on-path"} & set(found)
    assert not {"preflight.no-venv", "install.tied", "settings.invalid"} & set(found)
    first = env["data"]["steps"][0]
    assert first["kind"] == "orientation" and not first["done"] and first["parts"]
    assert env["data"]["next"] == "python -m ark.install --agent answer orientation.done=true"


def test_the_ready_then_plan_then_prepare_run_without_pyyaml(fresh):
    """The steps before `.venv`, in AGENTS.md's order: the orientation's ready is kept (the draft written as JSON,
    which is YAML), `plan` reads it and runs the preflight, and `prepare` runs."""
    said = run(fresh, "answer", "orientation.done=true")
    assert said["exit"] == 0 and said["data"]["answers"] == [{"id": "orientation.done", "ok": True}]
    plan = run(fresh, "plan")
    assert plan["data"]["steps"][0]["done"] is True and plan["data"]["stages"] is not None
    assert "preflight.passed" in codes_of(plan) and "preflight.no-venv" not in codes_of(plan)
    prepared = run(fresh, "prepare")
    assert prepared["exit"] == 0 and codes_of(prepared) == ["preflight.passed"]


def test_the_draft_written_without_pyyaml_is_read_by_the_venv(fresh):
    """`.venv`'s engine, PyYAML and all, reads the JSON draft as it is, and writes it back as YAML."""
    run(fresh, "answer", "orientation.done=true")
    clone = engine.Clone(fresh)
    text = clone.draft.read_text(encoding="utf-8")
    assert json.loads(text)["orientation"] == {"done": True}
    draft = engine.read_draft(clone)
    assert draft.orientation_done and draft.answers == {} and draft.manifest == manifest.MANIFEST_VERSION
    engine.write_draft(clone, draft)
    assert clone.draft.read_text(encoding="utf-8").startswith("format: ")


def test_doctor_gives_findings_without_pyyaml(fresh):
    run(fresh, "answer", "orientation.done=true")
    env = run(fresh, "doctor")
    found = codes_of(env)
    assert env["exit"] == 1 and found[0] == "preflight.no-venv"
    assert {"preflight.docker-missing", "preflight.docker-not-on-path"} & set(found)   # Docker read (DR-326),
    assert "doctor.passed" in found                                                     # then the disk
    fix = env["findings"][0]["fix"]
    assert fix["by"] == "agent" and "python -m ark.install --agent prepare" in fix["say"]
    assert env["data"]["versions"]["python"]


def test_a_command_that_reads_yaml_refuses_in_the_envelope_without_pyyaml(fresh):
    """Never a traceback: `apply` before `.venv` says what it waits for, and nothing is written."""
    run(fresh, "answer", "orientation.done=true")
    env = run(fresh, "apply", "--dry-run")
    assert env["exit"] == 2 and codes_of(env) == ["preflight.no-venv"]
    assert "ark.install apply" in env["findings"][0]["message"]
    assert not (fresh / "settings.yaml").exists()


def test_doctor_without_pyyaml_still_reads_the_made_up_life_first(fresh):
    """Settings that serve the user's own data, read as text without PyYAML: that one finding, and nothing else."""
    run(fresh, "answer", "orientation.done=true")
    (fresh / "settings.yaml").write_text("gateway:\n  mode: own\n", encoding="utf-8")
    env = run(fresh, "doctor")
    assert env["exit"] == 1 and codes_of(env) == ["demo.not-demo"]
