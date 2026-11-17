"""scripts/lock_requirements.py's file filter (round 1 review, infrastructure L5): with --python 3.12 a lock
keeps the source and the wheels CPython 3.12 can install, and no other version's (made-up file names)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("lock_requirements",
                                              Path(__file__).resolve().parents[1] / "scripts" / "lock_requirements.py")
lock = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lock)


@pytest.mark.parametrize("filename, kind, kept", [
    ("pkg-1.0.tar.gz", "sdist", True),
    ("pkg-1.0-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl", "bdist_wheel", True),
    ("pkg-1.0-cp312-cp312-win_amd64.whl", "bdist_wheel", True),
    ("pkg-1.0-cp39-abi3-manylinux_2_28_x86_64.whl", "bdist_wheel", True),
    ("pkg-1.0-py3-none-any.whl", "bdist_wheel", True),
    ("pkg-1.0-py2.py3-none-any.whl", "bdist_wheel", True),
    ("pkg-1.0-1-py3-none-any.whl", "bdist_wheel", True),
    ("pkg-1.0-cp313-cp313-win_arm64.whl", "bdist_wheel", False),
    ("pkg-1.0-cp315-cp315t-musllinux_1_2_x86_64.whl", "bdist_wheel", False),
    ("pkg-1.0-cp312-cp312t-manylinux_2_28_x86_64.whl", "bdist_wheel", False),
    ("pkg-1.0-cp313-abi3-manylinux_2_28_x86_64.whl", "bdist_wheel", False),
    ("pkg-1.0-py2-none-any.whl", "bdist_wheel", False),
    ("pkg-1.0.exe", "bdist_wininst", False),
])
def test_only_the_files_python_3_12_installs_are_kept(filename, kind, kept):
    assert lock.usable(filename, kind, "3.12") is kept
    assert lock.usable(filename, kind, None) is True                  # without --python: every file
