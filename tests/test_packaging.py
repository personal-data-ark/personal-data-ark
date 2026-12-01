"""The packaging (stage L, DR-72): pyproject.toml names every Python part and pins exactly what the
requirement files pin (they and their locks stay the source of truth), and the CI workflows run what
docs/decisions.md says they run."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

tomllib = pytest.importorskip("tomllib")    # Python 3.11 and newer

REPO = Path(__file__).resolve().parents[1]
PYPROJECT = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
PIN = re.compile(r"^([A-Za-z0-9_.\-]+(?:\[[a-z,]+\])?)==([^\s;#]+)$")


def pins(path: Path) -> dict[str, str]:
    """A requirement file's pins, following `-r` lines; every requirement must be pinned with ==."""
    found: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("-r "):
            found.update(pins(path.parent / line[3:].strip()))
            continue
        m = PIN.match(line)
        assert m, f"{path.name}: not pinned with ==: {line!r}"
        found[m.group(1).lower()] = m.group(2)
    return found


def listed(items) -> dict[str, str]:
    found = {}
    for item in items:
        if item.startswith("personal-data-ark["):
            continue
        m = PIN.match(item)
        assert m, f"pyproject.toml: not pinned with ==: {item!r}"
        found[m.group(1).lower()] = m.group(2)
    return found


def test_the_runtime_pins_are_the_requirement_files():
    runtime = pins(REPO / "requirements.txt")
    runtime.update(pins(REPO / "connector" / "requirements.txt"))
    assert listed(PYPROJECT["project"]["dependencies"]) == runtime


def test_the_push_and_dev_pins_are_their_files():
    extras = PYPROJECT["project"]["optional-dependencies"]
    assert listed(extras["push"]) == pins(REPO / "push" / "requirements.txt")
    dev = pins(REPO / "requirements-dev.txt")
    assert {**listed(extras["dev"]), **listed(extras["push"])} == dev
    assert "personal-data-ark[push]" in extras["dev"]


def test_the_locks_hold_the_runtime_pins():
    """Each image's lock pins every requirement of its file at the same version (a lock is the truth)."""
    for req, lock in (("requirements.txt", "requirements.lock"),
                      ("connector/requirements.txt", "connector/requirements.lock")):
        text = (REPO / lock).read_text(encoding="utf-8").lower()
        for name, version in pins(REPO / req).items():
            bare = name.split("[", 1)[0]
            assert re.search(rf"^{re.escape(bare)}=={re.escape(version)}\b", text, re.M), f"{lock}: {name}=={version}"


def test_every_python_part_is_a_package_of_the_project():
    include = PYPROJECT["tool"]["setuptools"]["packages"]["find"]["include"]
    parts = sorted(p.parent.name for p in REPO.glob("*/__init__.py"))
    assert sorted(i.rstrip("*") for i in include) == parts


def test_the_python_versions_agree():
    """requires-python's floor is the one CONTRIBUTING.md states, and CI runs the images' Python."""
    floor = PYPROJECT["project"]["requires-python"]
    assert floor == ">=3.10"
    assert "Python 3.10 or newer" in (REPO / "CONTRIBUTING.md").read_text(encoding="utf-8")
    image = re.search(r"python:(3\.\d+)\.", (REPO / "deploy" / "gateway.Dockerfile").read_text(encoding="utf-8"))
    for name in ("ci.yml",):
        workflow = (REPO / ".github" / "workflows" / name).read_text(encoding="utf-8")
        assert f'python-version: "{image.group(1)}"' in workflow, name


def test_ci_installs_the_hash_pinned_locks_audits_them_and_runs_no_install_script():
    """Round 2 review, infrastructure L5 (DR-92): the tests job and the Linux job install the hashed locks (the
    connector's is a part of the main one), pip-audit reads the push sender's lock, and `npm ci` runs no
    package's install script (the page's build needs none: tests/test_demo_scripts.py holds the lock to that)."""
    text = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    # the tests job, the Linux job and the browser job (DR-333)
    assert text.count("pip install --require-hashes -r requirements.lock -r push/requirements.lock") == 3
    assert "pip install -r requirements.txt" not in text and "-r connector/requirements.txt" not in text
    for lock in ("requirements.lock", "connector/requirements.lock", "push/requirements.lock"):
        assert f"pip-audit --progress-spinner off -r {lock} --require-hashes --disable-pip" in text, lock
    assert "-r push/requirements.txt" not in text
    npm = re.findall(r"npm ci[^\n)]*", text)
    assert npm and all("--ignore-scripts" in line for line in npm), npm
    main, connector = (set(re.findall(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==(\S+)", (REPO / f).read_text(encoding="utf-8"), re.M))
                       for f in ("requirements.lock", "connector/requirements.lock"))
    assert connector <= main, "the main lock installs the connector's too"
