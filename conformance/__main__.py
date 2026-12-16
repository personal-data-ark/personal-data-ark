"""The conformance suite: checks a Personal Data Ark build's connector against every *outside*
requirement of the contract (docs/contract/CONTRACT.md, section 13), from outside, on the fixture.

    python -m conformance --url http://127.0.0.1:7405 --controls "COMMAND" [--fixture FILE]
                          [--only PDA-14,PDA-23] [--report report.json]

`--url` is the connector's address (a local one, or one behind a tunnel). `--controls` is the
command that reaches the build's conformance mode (conformance/README.md says what it must do); the
reference build's, in compose:

    docker compose -p ark-test -f deploy/compose.yaml ... exec -T gateway python -m gateway conformance

The report names every requirement passed, partly tested, failed or not tested (and why); the exit status is 0 when
none failed, 1 when one did, 2 when the run could not finish. Standard library and the MCP SDK's
client alone: nothing of any build is imported.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import anyio

from conformance import wire
from conformance.checks import OUTSIDE, Fixture, Run

FIXTURE = Path(__file__).resolve().parent / "fixture" / "life.json"


async def run_all(run: Run) -> None:
    r, fx = run.report, run.fx
    await anyio.to_thread.run_sync(run.ready)
    await anyio.to_thread.run_sync(run.http)
    one = ("PDA-1", "PDA-3", "PDA-4", "PDA-6", "PDA-12", "PDA-14", "PDA-15", "PDA-16", "PDA-17", "PDA-18", "PDA-20",
           "PDA-21", "PDA-23", "PDA-24", "PDA-25", "PDA-26", "PDA-27", "PDA-29", "PDA-30", "PDA-31", "PDA-32",
           "PDA-33", "PDA-34", "PDA-35", "PDA-46", "PDA-47", "PDA-2", "PDA-8", "PDA-10", "PDA-13")
    token = None
    if r.want(*one):
        token = await anyio.to_thread.run_sync(wire.sign_in, run.base, run.raw, run.controls, fx.caller(1))
        await run.caller_one(token)
    if r.want("PDA-26", "PDA-27", "PDA-33"):
        await run.caller_one_again(await anyio.to_thread.run_sync(wire.sign_in, run.base, run.raw, run.controls,
                                                                  fx.caller(1)))
    if r.want("PDA-10", "PDA-13", "PDA-27", "PDA-34"):
        await run.caller_two(await anyio.to_thread.run_sync(wire.sign_in, run.base, run.raw, run.controls,
                                                            fx.caller(2)))
    if r.want("PDA-62"):
        await run.caller_three(await anyio.to_thread.run_sync(wire.sign_in, run.base, run.raw, run.controls,
                                                              fx.caller(3)))
    run.every_result()
    await anyio.to_thread.run_sync(run.limits, token)


def report_lines(run: Run, error: str | None) -> tuple[list[str], dict]:
    rows, out = [], {"requirements": {}, "error": error}
    for req in OUTSIDE:
        if req not in run.report.only:
            continue
        state, detail = run.report.outcome(req)
        out["requirements"][req] = {"outcome": state, "detail": detail}
        rows.append(f"{req:<7} {state:<13} {detail}")
    counts = {k: sum(1 for v in out["requirements"].values() if v["outcome"] == k)
              for k in ("passed", "partly tested", "failed", "not tested")}
    out["counts"] = counts
    rows.append(f"{counts['passed']} passed, {counts['partly tested']} partly tested, {counts['failed']} failed, "
                f"{counts['not tested']} not tested"
                + (f"; the run stopped: {error}" if error else ""))
    return rows, out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m conformance", description="The Personal Data Ark conformance suite.")
    parser.add_argument("--url", required=True, help="the connector's address (without /mcp)")
    parser.add_argument("--controls", required=True, help="the command that reaches the build's conformance mode")
    parser.add_argument("--fixture", type=Path, default=FIXTURE, help="the fixture the build loaded")
    parser.add_argument("--only", help="a comma-separated list of requirements (default: every outside one)")
    parser.add_argument("--report", type=Path, help="also write the report here, as JSON")
    args = parser.parse_args(argv)
    only = {x.strip().upper() for x in args.only.split(",")} if args.only else set(OUTSIDE)
    if only - set(OUTSIDE):
        parser.error(f"not an outside requirement: {', '.join(sorted(only - set(OUTSIDE)))}")
    run = Run(args.url, wire.Controls(args.controls), Fixture(args.fixture), only)
    error = None
    try:
        anyio.run(run_all, run)
    except wire.Trouble as exc:
        error = str(exc)
    except Exception as exc:  # noqa: BLE001 - the run stops; what was checked is still reported
        error = f"{type(exc).__name__}: {str(exc)[:200]}"
    rows, out = report_lines(run, error)
    print("\n".join(rows))
    if args.report:
        args.report.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    if error:
        return 2
    return 1 if out["counts"]["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
