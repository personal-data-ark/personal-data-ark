"""The whole repository's pytest set-up, loaded for every test folder: the Hypothesis profiles and
the `fuzz` marker (DR-59). Two profiles:

- `default` (every run): about a hundred examples a property, no example database written, no
  deadline (a slow machine is no failure).
- `fuzz` (longer runs, by hand or at night): `--hypothesis-profile=fuzz`, five thousand examples a
  property, in any folder (`pytest connector/tests -m fuzz --hypothesis-profile=fuzz`); `-m fuzz`
  picks the fuzzing tests alone.

Made-up values only."""

from __future__ import annotations

try:
    from hypothesis import HealthCheck, settings
except ImportError:               # the development requirements are not installed: no property tests
    settings = None

if settings is not None:
    _quiet = [HealthCheck.too_slow, HealthCheck.function_scoped_fixture]
    settings.register_profile("default", max_examples=100, deadline=None, database=None, suppress_health_check=_quiet)
    settings.register_profile("fuzz", max_examples=5000, deadline=None, database=None, suppress_health_check=_quiet)
    settings.load_profile("default")


def pytest_configure(config):
    config.addinivalue_line("markers", "fuzz: a Hypothesis fuzzing test (longer with --hypothesis-profile=fuzz)")
    config.addinivalue_line("markers", "docker: needs the Docker Engine running (starts containers); CI's tests job "
                            "deselects these with -m 'not docker' and the Linux job runs the stack itself (DR-72)")
    config.addinivalue_line("markers", "browser: drives a real browser with Playwright (requirements-browser.txt); CI's "
                            "browser job runs these, the tests job deselects them (DR-333)")
    config.addinivalue_line("markers", "windows: needs Windows PowerShell (the action agent's VM scripts); skipped "
                            "elsewhere")


import os  # noqa: E402

import pytest  # noqa: E402

# The fixtures that start the tests' store in Docker (store/testing.py session_store): a test asking for one,
# directly or through another fixture, needs the Docker Engine and is marked `docker` (stage L, DR-72). A test
# that runs `docker compose config` alone needs only the docker CLI and is not marked.
DOCKER_FIXTURES = frozenset({"test_store", "fixture_store"})
# Modules whose tests start containers without asking for those fixtures.
DOCKER_MODULES = frozenset({"redteam/tests/test_day.py", "redteam/tests/test_zz_night_e2e.py"})


def pytest_collection_modifyitems(config, items):
    for item in items:
        where = item.nodeid.split("::", 1)[0].replace("\\", "/")
        if DOCKER_FIXTURES & set(getattr(item, "fixturenames", ())) or where in DOCKER_MODULES:
            item.add_marker(pytest.mark.docker)
        if any("PowerShell" in str(m.kwargs.get("reason", "")) for m in item.iter_markers("skipif")):
            item.add_marker(pytest.mark.windows)       # skipped where Windows PowerShell is not (CI's runners)


@pytest.fixture(autouse=True)
def _made_up_program_data(tmp_path_factory, monkeypatch):
    r"""<ProgramData> for every test is a folder of the test's own (J3's third fix round): the tasks' copy
    lives in <ProgramData>\pda-action-agent\<vm_name>\task, and no test may read or write this
    machine's, in Python or in PowerShell (J3's fourth fix round: no test puts the real one back)."""
    try:
        from action_agent import config
    except ImportError:
        return
    root = tmp_path_factory.mktemp("programdata")
    monkeypatch.setattr(config, "program_data", lambda: str(root), raising=False)
    # And the PowerShell scripts' (J3's fourth review, L5): a test's PowerShell runs under the tests' guard
    # (action_agent/tests: guard.ps1, GUARD_PRELUDE), whose ProgramData is this one; one that would ask for
    # this machine's while this variable is set stops instead (common.ps1 Get-ArkProgramData), and its test fails.
    monkeypatch.setenv("PDA_TEST_PROGRAM_DATA", str(root))


@pytest.fixture(autouse=True)
def _no_release_copy(tmp_path_factory, monkeypatch):
    """No test sees this machine's release copy (DR-118, DR-125, DR-130): the one shared check asks about a
    folder of the test's own (no git, nothing beside it), so a checkout's commands (the demo, migrate, the host
    side) are not refused in process because the live Ark moved; a test of the refusal sets PDA_RELEASE_DIR or
    names its own folder. (PDA_RELEASE_DIR naming no copy refuses since DR-129, so it is unset here; a test's
    child process sees this machine as it is.)"""
    monkeypatch.delenv("PDA_RELEASE_DIR", raising=False)
    try:
        from pda import release
    except ImportError:
        return
    monkeypatch.setattr(release, "REPO", tmp_path_factory.mktemp("not-a-checkout"))
    release.image_tag.cache_clear()


@pytest.fixture(autouse=True)
def _tests_temp_is_no_system_folder(tmp_path_factory, monkeypatch):
    """pytest's temporary folders lie in the user's AppData on Windows, which `quality.cards_dir` refuses (round
    11): in a test's own process, the tests' temporary root alone is let through; every other AppData path is
    still refused. A test's child process sees the rule whole, so a night run as a child writes its cards under
    the checkout's build/ (redteam/tests/test_night_canary.py)."""
    try:
        from pda import settings as pda_settings
    except ImportError:
        return
    base = os.path.realpath(tmp_path_factory.getbasetemp()).replace("\\", "/")
    real = pda_settings._system_folder
    monkeypatch.setattr(pda_settings, "_system_folder",
                        lambda posix: not (posix == base or posix.startswith(base + "/")) and real(posix))
    # And another user's home (round 12): a test that names a home of its own still has its folders in this
    # user's home on Windows, which is another than the test's.
    users = pda_settings._users_home
    monkeypatch.setattr(pda_settings, "_users_home",
                        lambda posix: not (posix == base or posix.startswith(base + "/")) and users(posix))


@pytest.fixture(autouse=True)
def _night_locks_of_the_tests_own(tmp_path_factory, monkeypatch):
    """No test, nor a test's child process, ever writes the user's own night locks (round 12: a full Docker run
    left a stale `pda-test.lock` there, from a test's `python -m quality night`): every test's nights lock in the
    tests' temporary folder (PDA_REDTEAM_LOCKS, honoured with PDA_REDTEAM_TEST=1). A test of the user's folder
    unsets the flag and names a home of its own."""
    monkeypatch.setenv("PDA_REDTEAM_TEST", "1")
    monkeypatch.setenv("PDA_REDTEAM_LOCKS", str(tmp_path_factory.getbasetemp() / "night-locks"))
