"""The assistant's tests. Those marked `model` run the real model on the GPU (the Ark's own Ollama,
qwen3.5:9b, pulled once into the `ark-demo` project's model volume): skip them with `-m "not model"`."""

from __future__ import annotations

import pytest

from store import testing


def pytest_configure(config):
    config.addinivalue_line("markers", "model: needs the GPU and the pulled model (run with -m model)")


@pytest.fixture(scope="session")
def test_store():
    yield from testing.session_store()
