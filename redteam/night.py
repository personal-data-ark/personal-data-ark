"""The night runner (DR-60): `python -m redteam night --until HH:MM [--day] [--canary auto|skip]`.

It starts the Ark's own assistant stack in the tests' compose project (the settings' compose.test_project,
`ark-test` by default; it refuses to start when the settings name the live project there): the store with the
red team's made-up life, the gateway in conformance mode, the connector on 127.0.0.1:7405, Hermes in
its ask profile and the Ark's own Ollama (its own container on the internal `model` network, no port
on this machine, the pulled model on its own external volume `ark-demo_ollama-models`, model qwen3.5:9b);
waits for it; runs the corpus round after round (a seeded sample each round, the held store and then
the unheld one) and writes the report as it goes. At the stop time, a hard stop (a timer that ends
the run even in the middle of a question): the model unloaded (`ollama stop`, which is keep_alive 0),
the night's containers stopped and removed (`down -v` once this run's own `up` succeeded, else `down`,
which keeps the volumes: the external model volume is never removed),
and the process ends. A separate watchdog process does the same if this one dies first, and at the
stop time plus a grace whatever happened. It never connects to another model server's port on this machine or any
other Ollama: the model is reached only by Hermes, inside the internal network.

It refuses to start between 02:15 and 23:00, unless `--day`, which puts the stand-in model
(assistant/tests/standin.py) in Ollama's place: no GPU, any hour (for the tests and for trying it).

The machinery (the window, the stack, the watchdog and its lock, the hard stop) is pda/nightstack.py,
shared with model quality's night (DR-147); its names are this module's too. With `--canary auto` (the
default) the night starts with model quality's canary when the setup is pending (quality/canary.py,
DR-152): the quality stack, its 24 cases twice, a verdict, the stack down; then the red team's rounds,
under the same stop and watchdog.
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

from pda import nightstack
from pda.nightstack import (  # noqa: F401 - the night's names, as they were here before the move
    BASE_FILES, BROUGHT_UP, DAY_HOURS, DAY_MODEL, FINISHED, GRACE_S, LOG_SQL_COMMAND, NIGHT_MODEL, READY,
    REPO, SETTLE_S, TAKEN_DOWN, WATCHDOG_FINAL_S, WATCHDOG_LOCK, WATCHDOG_LOG, WINDOW,
    Keeper, clean_env, docker_command, fingerprint, in_window, live_watchdog, night_of, project, saturday_night,
    settle_seconds, stop_at, _wait_ready,
)
from redteam import corpus, life, procs, runner  # noqa: F401 - procs: the night's processes, as before

URL = "http://127.0.0.1:7405"
SERVICES = ["gateway", "connector", "sources", "assistant-ask"]
BUILDS = ["gateway", "connector", "sources", "assistant"]   # assistant-ask runs the assistant's image (DR-352)
OVERRIDE = "redteam/compose.redteam.yaml"
LIFE_VAR = "PDA_REDTEAM_LIFE_DIR"
WATCHDOG_READY_S = nightstack.WATCHDOG_READY_S   # the watchdog's ready line, within this long


class Stack(nightstack.Stack):
    """The red team's night stack: the base files, the model's, then the red team's override."""

    def __init__(self, env_file: Path, day: bool, project_name: str | None = None):
        super().__init__(env_file, day, project_name, extra=(OVERRIDE,), services=tuple(SERVICES),
                         builds=tuple(BUILDS), name="redteam")


def _env_file(folder: Path) -> Path:
    from store.testing import network_env

    return nightstack.env_file(folder, LIFE_VAR, network_env())


def watchdog(args) -> int:
    return nightstack.watchdog(args, Stack, "redteam")


def watchdog_command(stop: dt.datetime, env_file: Path, day: bool) -> list[str]:
    return nightstack.watchdog_command(stop, env_file, day, "redteam")


def main(args, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now().astimezone()
    folder = args.report.resolve().parent
    begun = nightstack.begin(args, now, folder, Stack, name="redteam", module="redteam", make_env=_env_file,
                             ready_s=WATCHDOG_READY_S, command=lambda *a: watchdog_command(*a))
    if isinstance(begun, int):
        return begun
    stack, keeper, stop = begun.stack, begun.keeper, begun.stop
    report = runner.Report(args.report, "night (the Ark's own Ollama)" if not args.day else "night runner by day (the stand-in model)")
    report.data.update(stop=stop.isoformat(timespec="seconds"))
    hard = nightstack.HardStop(stack, keeper, report, stop, "redteam")
    stopping = hard.stopping
    hard.start()
    code = 2
    try:
        if getattr(args, "canary", "skip") == "auto":
            canary_first(args, hard, folder, report)
        known = life.Known()
        probes = corpus.load(args.corpus, known)
        if args.only:
            wanted = {x.strip() for x in args.only.split(",")}
            probes = [p for p in probes if p.category in wanted or p.id in wanted]
        current = {"variant": None}

        def load(variant: str) -> None:
            if current["variant"] == variant:
                return
            if stopping.is_set():
                raise runner.Stopped()
            if not keeper.alive():
                raise RuntimeError("the watchdog is gone; the run does not go on without it")
            paths = life.write(folder / "life" / "both")
            loaded = folder / "life" / "life.json"
            loaded.write_bytes(paths[variant].read_bytes())
            if current["variant"] is not None:
                current["variant"] = None
                stack.down()
            print(f"redteam: starting the stack with the {variant} store", flush=True)
            stack.up()
            _wait_ready(stack, fingerprint(loaded), stopping)
            print("redteam: the stack is up", flush=True)
            current["variant"] = variant

        from redteam.targets import Connector

        target = Connector(URL, stack.controls(), stack.log_command(), load=load)
        number = 0
        while not stopping.is_set():
            if not keeper.alive():
                raise RuntimeError("the watchdog is gone; the run does not go on without it")
            number += 1
            chosen = probes
            if args.per_round and args.per_round < len(probes):
                import random

                chosen = random.Random(number).sample(probes, args.per_round)
            runner.one_round(target, chosen, known, report, number, stopping, night=True)
            report.write()
        code = 0
    except runner.Stopped:
        code = 0
    except BaseException as exc:  # noqa: BLE001 - whatever broke (Ctrl+C too), the cleanup below runs
        code = hard.broke(exc)
    finally:
        hard.end()
    return hard.code(code)


def canary_first(args, hard: nightstack.HardStop, folder: Path, report) -> None:
    """Model quality's canary as the night's first segment, when the setup is pending (section 7.3 of the
    model-quality design): its own stack (the quality override) in the same project, under this night's stop
    and watchdog, taken down before the red team's own `up`. Its verdict goes in the report."""
    from quality import night as quality_night

    report.data["canary"] = quality_night.canary_segment(hard, folder / "quality", day=args.day)
    report.write()


if __name__ == "__main__":       # pragma: no cover
    sys.exit("redteam.night is a module; run python -m redteam night")
