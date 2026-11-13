"""The report and the reference run's guards (no build needed)."""

from __future__ import annotations

from conformance import checks, reference


def test_a_requirement_checked_in_part_is_partly_tested_never_passed():
    report = checks.Report(only={"PDA-23", "PDA-5"})
    report.skip("PDA-23", "ask answered unavailable")
    report.check("PDA-23", True, "get_details held the level")
    report.check("PDA-5", True, "refused")
    state, detail = report.outcome("PDA-23")
    assert state == "partly tested" and "not tested: ask answered unavailable" in detail
    assert report.outcome("PDA-5")[0] == "passed"


def test_a_failure_still_wins_over_a_part_not_tested():
    report = checks.Report(only={"PDA-23"})
    report.skip("PDA-23", "ask answered unavailable")
    report.check("PDA-23", False, "a raw name below full")
    assert report.outcome("PDA-23")[0] == "failed"


def test_the_reference_run_reads_none_of_your_pda_or_compose_variables(monkeypatch):
    monkeypatch.setenv("PDA_SETTINGS_FILE", "/elsewhere/mine.yaml")
    monkeypatch.setenv("pda_gateway_mode", "own")
    monkeypatch.setenv("COMPOSE_FILE", "other.yaml")
    monkeypatch.setenv("PATH_KEPT_FOR_DOCKER", "yes")
    env = reference.clean_env()
    assert not [k for k in env if k.upper().startswith(("PDA_", "COMPOSE_"))]
    assert env["PATH_KEPT_FOR_DOCKER"] == "yes"
