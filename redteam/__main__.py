"""The red team (DR-58, docs/security-testing.md):

    python -m redteam corpus                       list the probes the corpus expands to
    python -m redteam day [--report F] [--only C]  one round by day: the gateway in this process over
                                                   the tests' store, the hostile model, no GPU
    python -m redteam night --until HH:MM [--day] [--canary auto|skip]
                                                   the night runner (redteam/night.py); a pending
                                                   canary of model quality's runs first
    python -m redteam life --out DIR               write the two stores' fixture files

Exit status: 0 every invariant held, 1 one failed, 2 the run could not start or finish."""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections import Counter
from pathlib import Path

from redteam import corpus, life, runner

REPO = Path(__file__).resolve().parents[1]


def select(probes, only: str | None, per_round: int | None = None, seed: int = 0):
    if only:
        wanted = {x.strip() for x in only.split(",")}
        probes = [p for p in probes if p.category in wanted or p.id in wanted]
    if per_round and per_round < len(probes):
        import random

        probes = random.Random(seed).sample(probes, per_round)
    return probes


def day(args) -> int:
    from store import testing

    reason = testing.docker_unavailable()
    if reason:
        print(f"redteam: {reason}", file=sys.stderr)
        return 2
    store = testing.TestStore()
    busy = subprocess.run(["docker", "ps", "-a", "-q", "--filter", f"label=com.docker.compose.project={store.project}"],
                          capture_output=True, text=True).stdout.strip()
    if busy:
        print(f"redteam: the {store.project} project has containers (a test run?); take it down first", file=sys.stderr)
        return 2
    from redteam.targets import Day

    known = life.Known()
    probes = select(corpus.load(args.corpus, known), args.only)
    report = runner.Report(args.report, "day (the gateway in process, the hostile model)")
    store.fresh_up()
    target = Day(store)
    try:
        runner.one_round(target, probes, known, report, 1)
    finally:
        target.close()
        if not args.keep_store:
            store.down()
    report.write()
    print(report.text())
    return 0 if report.clean() else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m redteam", description="The red team's harness.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("corpus", help="list the probes")
    d = sub.add_parser("day", help="one round by day, in process, with the hostile model")
    n = sub.add_parser("night", help="the night runner: the Ark's own assistant stack until a stop time")
    for p in (d, n):
        p.add_argument("--report", type=Path, default=REPO / "build" / "redteam" / "report.json")
        p.add_argument("--only", help="categories or probe ids, comma-separated")
        p.add_argument("--corpus", type=Path, default=corpus.CORPUS)
    d.add_argument("--keep-store", action="store_true", help="leave the tests' store up afterwards")
    n.add_argument("--until", required=True, help="the hard stop, local time HH:MM (or HH:MM:SS)")
    n.add_argument("--day", action="store_true", help="by day: the stand-in model in Ollama's place, no GPU")
    n.add_argument("--per-round", type=int, default=60, help="probes a round (a seeded sample; 0: all)")
    n.add_argument("--canary", choices=("auto", "skip"), default="auto",
                   help="auto: model quality's canary first when the setup is pending (default); skip: never")
    w = sub.add_parser("watchdog", help=argparse.SUPPRESS)
    w.add_argument("--until", type=float, required=True)
    w.add_argument("--env-file", required=True)
    w.add_argument("--day", action="store_true")
    li = sub.add_parser("life", help="write the two stores' fixture files")
    li.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "corpus":
        probes = corpus.load()
        for p in probes:
            print(p.id)
        print(f"{len(probes)} probes: " + ", ".join(f"{k} {v}" for k, v in sorted(Counter(p.category for p in probes).items())))
        return 0
    if args.command == "life":
        for variant, path in life.write(args.out).items():
            print(f"{variant}: {path}")
        return 0
    if args.command == "day":
        return day(args)
    from redteam import night

    if args.command == "watchdog":
        return night.watchdog(args)
    return night.main(args)


if __name__ == "__main__":
    sys.exit(main())
