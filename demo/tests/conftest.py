"""The demo's tests share the data store's test project for the whole run (store/testing.py)."""

import pytest

from store import testing


@pytest.fixture(scope="session")
def test_store():
    yield from testing.session_store()
