"""Model quality: the Ark's own count of how well its assistant answers (docs/designs/model-quality.md).

    python -m quality life --names             the made-up names and the truth functions, for a case's author
    python -m quality life --out FILE          write the quality life's fixture file (its fingerprint printed)
    python -m quality calibrate [--only M]     the judges' own check: the gateway in this process over the
                                               tests' store, three scripted models, no GPU (needs Docker)
    python -m quality rejudge RESULTS_FILE     a tuning night's kept runs graded again with today's judges
    python -m quality night --half tuning|heldback --until HH:MM [--canary auto|skip] [--day]
                                               the night (quality/night.py): the canary first when the setup
                                               is pending, then the half; a card and a history line
    python -m quality split AUTHOR_FILE        the author's pool split: the tuning half, the held-back half in
                                               the private folder, the lock (quality/split.py)
    python -m quality split AUTHOR_FILE --tuning-ids FILE
                                               the same, the tuning half exactly the listed ids (DR-169)
    python -m quality split --spend            a held-back set that gave its two readings joins the tuning half
    python -m quality ship CARD [--heldback CARD] [--to demo/quality/small-gpu]
                                               a night's tuning card (and its results, the held-back card of its
                                               setup, the canary record that accepted it) into demo/quality/
    python -m quality ship --earlier           mark the shipped card as from an earlier setup than the
                                               repository's defaults (after a change of the model or HERMES_PIN)

Exit status: 0 done (calibrate: every model in its bands), 1 a check failed, 2 it could not run."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]


def parser() -> argparse.ArgumentParser:
    """The runner's commands, as the docs name them (quality/tests/test_docs_commands.py parses each)."""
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
    ni = sub.add_parser("night", help="the night: a pending canary, then a half (needs Docker)")
    ni.add_argument("--half", choices=("tuning", "heldback"), required=True)
    ni.add_argument("--until", required=True, help="the hard stop, local time HH:MM (or HH:MM:SS)")
    ni.add_argument("--canary", choices=("auto", "skip"), default="auto",
                    help="auto: the canary first when the setup is pending (default); skip: never")
    ni.add_argument("--day", action="store_true", help="by day: the stand-in model in Ollama's place, no GPU")
    ni.add_argument("--out", type=Path, default=None,
                    help="the cards' folder (default: the settings' quality.cards_dir, which the page reads)")
    ni.add_argument("--cases", type=Path, default=None,
                    help="another tuning file than the committed quality/cases/tuning.yaml (by day, to check the "
                         "machinery): never in the private folder; its cards never ship (a held-back night finds "
                         "its half from the settings)")
    sp = sub.add_parser("split", help="split the author's pool, or spend a held-back set")
    sp.add_argument("author", nargs="?", type=Path, help="the author's file (deleted once split)")
    sp.add_argument("--spend", action="store_true", help="a held-back set given its two readings joins the tuning half")
    sp.add_argument("--tuning-ids", type=Path, default=None,
                    help="a file of ids, one per line: exactly these cases form the tuning half (DR-169)")
    wd = sub.add_parser("watchdog", help=argparse.SUPPRESS)
    wd.add_argument("--until", type=float, required=True)
    wd.add_argument("--env-file", required=True)
    wd.add_argument("--day", action="store_true")
    sh = sub.add_parser("ship", help="a night's tuning card into demo/quality/ (section 9)")
    sh.add_argument("card", type=Path, nargs="?", help="the tuning card, in the night's cards/ folder")
    sh.add_argument("--heldback", type=Path, help="the held-back card of the same setup, when a reading was made")
    sh.add_argument("--earlier", action="store_true",
                    help="mark the shipped card as from an earlier setup (shipped.json's mark alone)")
    sh.add_argument("--to", type=Path, default=REPO / "demo" / "quality",
                    help="the shipped folder: demo/quality (the default model's, the default) or demo/quality/small-gpu "
                         "(the small GPU's, qwen3.5:4b); each takes its own setup's card alone (DR-350)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser_ = parser()
    args = parser_.parse_args(argv)
    if args.command in ("night", "watchdog"):
        from quality import night

        return night.watchdog(args) if args.command == "watchdog" else night.main(args)
    try:
        return _run(parser_, args)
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
    if args.command == "split":
        return _split(parser, args)
    if args.command == "ship":
        from quality import ship

        if args.earlier == bool(args.card) or (args.earlier and args.heldback):
            parser.error("ship: CARD [--heldback CARD], or --earlier alone")
        try:
            if args.earlier:
                differs = ship.mark_earlier(args.to)
                print(f"quality: the shipped card is marked as from an earlier setup: its {' and '.join(differs)} "
                      "differ from the repository's defaults")
                return 0
            found = ship.ship(args.card, to=args.to, heldback=args.heldback)
        except ship.ShipError as exc:                         # its own words: kinds, names and versions
            print(f"quality: ship refused: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(found, indent=1))
        return 0
    from quality import calibrate

    return calibrate.main(args)


def _split(parser, args) -> int:
    from quality import cases, split

    if bool(args.author) == bool(args.spend):
        parser.error("split: AUTHOR_FILE or --spend")
    if args.spend and args.tuning_ids:
        parser.error("split: --tuning-ids goes with AUTHOR_FILE, not --spend")
    try:
        private = split.private_dir()
        ids = split.read_tuning_ids(args.tuning_ids) if args.tuning_ids else None
        found = (split.spend(private=private) if args.spend
                 else split.split(args.author, private=private, tuning_ids=ids))
    except (split.SplitError, cases.CaseRefused) as exc:      # their own words: counts, positions and kinds
        print(f"quality: split refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(found, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
