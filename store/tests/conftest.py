"""The data store's tests share one compose project for the whole run (store/testing.py)."""

import pytest

from store import testing


@pytest.fixture(scope="session")
def test_store():
    yield from testing.session_store()
