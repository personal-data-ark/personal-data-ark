"""The tests' own data store: the compose file under the tests' project name (the settings file's
compose.test_project, `pda-test` by default; never the live project: a settings file that names it
there, or that cannot be read, stops the tests' store before anything is taken down), with its own
volumes and the dev override's port for tests (7402 by default).

`session_store()` is the body of a session fixture. The first test that asks for it removes
whatever the tests' project left behind (`down -v`), brings the store up from nothing and waits
for it to be healthy; the last one to finish tears the project down, volumes included. Several
test folders may each define a fixture on it: they share one store. Without Docker, the tests
that need it are skipped, saying why. PDA_KEEP_TEST_STORE=1 leaves the store up after the run,
for a look inside. Nothing here touches any other compose project.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from pda import settings as settings_module

REPO = Path(__file__).resolve().parent.parent
COMPOSE_FILES = [REPO / "deploy" / "compose.yaml", REPO / "deploy" / "compose.dev.yaml"]
KEEP_VARIABLE = "PDA_KEEP_TEST_STORE"
UP_TIMEOUT = 200  # seconds; a first pull of the image is not counted (pull it once beforehand)
NETWORK_VARIABLES = ("PDA_STORE_SUBNET", "PDA_STORE_GATEWAY")


def network_env() -> dict[str, str]:
    """The tests' `store` subnet and its reserved first address (DR-63): the settings file's
    store.test_subnet where one is there and reads (a change made there for a clash with a network
    of this machine reaches the tests too), else the example's. Apart from the live project's by the
    settings' own check, so the two projects run side by side."""
    try:
        chosen = settings_module.load()
    except settings_module.SettingsError:
        chosen = settings_module.load(settings_module.EXAMPLE_FILE)
    net, gateway = settings_module.store_subnet(chosen.get("store.test_subnet"))
    return {"PDA_STORE_SUBNET": str(net), "PDA_STORE_GATEWAY": str(gateway)}


def docker_unavailable() -> str | None:
    """Why Docker cannot be used here, or None when it can."""
    if shutil.which("docker") is None:
        return "docker is not installed, so the tests that need the data store are skipped"
    try:
        result = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"],
                                capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return "docker did not answer, so the tests that need the data store are skipped"
    if result.returncode != 0:
        return "Docker is not running, so the tests that need the data store are skipped"
    return None


class TestStore:
    """The tests' compose project."""

    __test__ = False  # not a test class, whatever its name

    def __init__(self, settings=None):
        self.settings = settings or settings_module.load(settings_module.EXAMPLE_FILE)
        # The settings file's own tests' project, checked against its live one (round 1 review,
        # infrastructure M2): `down` below takes this project's volumes.
        self.project = settings_module.test_project()
        self.env = {**os.environ, **self.settings.compose_env(test=True), **network_env()}

    def compose(self, *args: str, timeout: int = UP_TIMEOUT, check: bool = True,
                env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        """`docker compose` on the tests' project; `env` overrides some of its variables."""
        cmd = ["docker", "compose", "-p", self.project]
        for f in COMPOSE_FILES:
            cmd += ["-f", str(f)]
        result = subprocess.run([*cmd, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", env={**self.env, **(env or {})},
                                timeout=timeout, cwd=REPO)
        if check and result.returncode != 0:
            raise RuntimeError(f"docker compose {' '.join(args)} failed:\n{result.stdout}\n{result.stderr}")
        return result

    def fresh_up(self) -> None:
        """From nothing: the project's containers and volumes removed, then the store up, its own
        database marked as the tests' (made-up rows alone): there the services serve it with the
        example's passwords (store.db.own_store_refusal)."""
        self.down()
        # before any test starts the page: the user's, never Docker's (round 10); the folder this project's compose
        # call mounts (its own PDA_QUALITY_DIR, which beats deploy/.env's), never deploy/.env's (round 11)
        settings_module.page_mount_made(environ=self.env)
        self.compose("up", "-d", "--wait", "store")
        self.mark_tests()

    def mark_tests(self) -> None:
        from store.db import TESTS_SETTING

        database = self.settings.get("store.database")
        self.compose("exec", "-T", "store", "psql", "-v", "ON_ERROR_STOP=1", "-q", "-U", self.settings.get("store.user"),
                     "-d", "postgres", "-c", f"alter database \"{database}\" set {TESTS_SETTING} = 'on'")

    def down(self) -> None:
        self.compose("--profile", "demo", "down", "-v", "--remove-orphans", timeout=120)

    def connect(self, database: str | None = None, **kwargs):
        from store import db

        return db.connect(self.settings, database or self.settings.get("store.database"), test=True, **kwargs)


_state: dict = {"users": 0, "store": None}


def session_store():
    """Yield the tests' store, shared by every fixture that asks; skip without Docker."""
    import pytest

    reason = docker_unavailable()
    if reason:
        pytest.skip(reason)
    if _state["users"] == 0:
        store = TestStore()
        store.fresh_up()
        _state["store"] = store
    _state["users"] += 1
    try:
        yield _state["store"]
    finally:
        _state["users"] -= 1
        if _state["users"] == 0:
            if os.environ.get(KEEP_VARIABLE) != "1":
                _state["store"].down()
            _state["store"] = None
