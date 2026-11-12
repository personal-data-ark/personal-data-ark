"""The push sender's tests: its own on this machine, and its chain in the tests' compose project."""

from __future__ import annotations

import pytest

from store import testing


@pytest.fixture(scope="session")
def test_store():
    yield from testing.session_store()
