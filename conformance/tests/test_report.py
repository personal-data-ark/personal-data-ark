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


class _SlowControls:
    """A build's controls that take a second to answer and report a long lapse."""

    def __init__(self, lapse=600):
        self.calls, self.lapse = [], lapse

    def __call__(self, action, *values):
        import time

        time.sleep(1.0)
        self.calls.append((action, *values))
        return {"ready": True, "lapse_seconds": self.lapse}


def test_the_suites_waits_leave_its_event_loop_free_and_a_long_lapse_is_capped():
    """Stage I's step 0 (i): a control runs in a worker thread, so the event loop (the MCP sessions'
    keep-alive) goes on; a build's lapse past MOST_LAPSE is read but never waited out."""
    import anyio

    from conformance import wire

    controls = _SlowControls()
    run = checks.Run("http://127.0.0.1:9", controls, fixture=None, only={"PDA-33"})
    ticks = []

    async def main():
        async with anyio.create_task_group() as group:
            async def beat():
                for _ in range(8):
                    ticks.append(1)
                    await anyio.sleep(0.1)
            group.start_soon(beat)
            await run.control("ticket", "--", "-t-made-up", "send-once")

    anyio.run(main)
    assert len(ticks) >= 5, "the loop ran while the control waited"
    assert controls.calls == [("ticket", "--", "-t-made-up", "send-once")]
    run.ready(most=5)
    assert run.lapse == 600 and run.lapse > checks.MOST_LAPSE
    assert isinstance(wire.Controls("x"), wire.Controls)
