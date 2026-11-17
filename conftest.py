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
