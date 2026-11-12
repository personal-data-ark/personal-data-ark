"""Shared helpers for the repository's own tests.

Every planted value (an address, a phone number, a token) is built at run time from
pieces, so no real-looking value sits in a committed file and the hook stays clean.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "privacy_check.py"


# The tests never read the machine's own git config (a global pda.requireNames, a signing
# setting): git sees an empty global config and no system config, here and in every child.
_EMPTY_GIT_CONFIG = Path(tempfile.mkdtemp(prefix="pda-tests-")) / "empty.gitconfig"
_EMPTY_GIT_CONFIG.write_text("", encoding="utf-8")
GIT_ISOLATION = {"GIT_CONFIG_GLOBAL": str(_EMPTY_GIT_CONFIG), "GIT_CONFIG_NOSYSTEM": "1"}
os.environ.update(GIT_ISOLATION)


def j(*parts: str) -> str:
    """Join pieces: keeps planted values out of the source as whole strings."""
    return "".join(parts)


@pytest.fixture(scope="session")
def pc():
    """The privacy check, imported as a module."""
    spec = importlib.util.spec_from_file_location("privacy_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["privacy_check"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def names_file(tmp_path):
    """A made-up private names file: two terms, a comment and a blank line."""
    path = tmp_path / "made_up_private_names.txt"
    path.write_text("# made-up private names for the tests\n\nQuillfeather\nMarrowby Hall\n", encoding="utf-8")
    return path
