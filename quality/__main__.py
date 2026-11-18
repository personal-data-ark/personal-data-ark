"""Model quality: the Ark's own count of how well its assistant answers (docs/designs/model-quality.md).

    python -m quality life --names             the made-up names and the truth functions, for a case's author
    python -m quality life --out FILE          write the quality life's fixture file (its fingerprint printed)
    python -m quality calibrate [--only M]     the judges' own check: the gateway in this process over the
                                               tests' store, three scripted models, no GPU (needs Docker)
    python -m quality rejudge RESULTS_FILE     a tuning night's kept runs graded again with today's judges

Exit status: 0 done (calibrate: every model in its bands), 1 a check failed, 2 it could not run."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m quality", description="Model quality.")
    sub = parser.add_subparsers(dest="command", required=True)
    li = sub.add_parser("life", help="the quality life")
    li.add_argument("--names", action="store_true", help="print the made-up names and the truth functions")
    li.add_argument("--out", type=Path, help="write the quality life's fixture file here")
    ca = sub.add_parser("calibrate", help="the judges' own check, with three scripted models (needs Docker)")
    ca.add_argument("--only", help="oracle, refuser or hostile (comma-separated)")
    ca.add_argument("--keep-store", action="store_true", help="leave the tests' store up afterwards")
    rj = sub.add_parser("rejudge", help="grade a tuning night's results file again")
    rj.add_argument("results", type=Path)
    args = parser.parse_args(argv)
    try:
        return _run(parser, args)
    except Exception as exc:  # noqa: BLE001 - by kind alone: a case's or an answer's words never printed
        print(f"quality: {args.command} could not run ({type(exc).__name__})", file=sys.stderr)
        return 2


def _run(parser, args) -> int:
    if args.command == "life":
        from quality import life

        if not args.names and not args.out:
            parser.error("life: --names or --out FILE")
        if args.out:
            print(f"quality life: {args.out} ({life.write(args.out)})")
        if args.names:
            print(json.dumps(life.names(life.build()), ensure_ascii=False, indent=1))
        return 0
    if args.command == "rejudge":
        from quality import card, cases

        try:
            found = card.rejudge(args.results)
        except (card.CardError, cases.CaseRefused) as exc:     # their own words: kinds and counts
            print(f"quality: rejudge refused: {exc}", file=sys.stderr)
            return 2
        print("RE-JUDGED, not a run")
        print(f"runs: {found['runs']['made']} made, {found['runs']['not_made']} not made")
        print(card.said(found["grades"]))
        return 0
    from quality import calibrate

    return calibrate.main(args)


if __name__ == "__main__":
    sys.exit(main())
