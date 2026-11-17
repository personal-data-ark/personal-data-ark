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


import pytest  # noqa: E402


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
