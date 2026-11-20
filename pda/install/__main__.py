"""The installer's command line (docs/designs/install.md, section 5.3).

    python -m pda.install [--agent] [--json] COMMAND ...

Every subcommand asks pda.release's one shared check first (DR-130): those that read only are allowed
anywhere, those that write files or start containers are refused from a checkout while this clone's Ark runs
from a release copy, or when that cannot be told. Without a subcommand: the wizard (`--agent`: `plan`).

Built in parts (section 11). This release holds Part 1, the questions and their check: each subcommand of
section 5.3 is parsed and gated here, and says which part builds it until it is built (exit 2, nothing done).
"""

from __future__ import annotations

import argparse
import sys

from pda import release

# Each subcommand, and the part of section 11 that builds it.
PARTS = {
    "plan": "Part 2.1", "prepare": "Part 2.1", "questions": "Part 2.1", "answer": "Part 2.1", "explain": "Part 2.1",
    "apply": "Part 2.1", "check": "Part 2.1", "start": "Part 2.2", "tour": "Part 4.1", "secrets": "Part 6.1",
    "connect": "Part 6.1", "change": "Part 8.1", "adopt": "Part 8.1", "restore": "Part 8.1", "doctor": "Part 9.1",
    "stop": "Part 9.3", "remove": "Part 9.3", "reset": "Part 9.3",
}
WIZARD = "start"   # the wizard ends in apply and start: it is gated as start is


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m pda.install",
                                description="The Personal Data Ark's demo installer (docs/designs/install.md).")
    p.add_argument("--agent", action="store_true", help="an agent drives: JSON on stdout, never a prompt")
    p.add_argument("--json", action="store_true", help="the envelope on stdout, in any mode")
    sub = p.add_subparsers(dest="command")
    sub.add_parser("plan", help="the preflight, what the engine will and will not touch, and where the draft stands")
    sub.add_parser("prepare", help="make .venv with the pinned requirements, as the demo scripts make it")
    q = sub.add_parser("questions", help="the next stage's questions")
    q.add_argument("--stage")
    q.add_argument("--advanced", action="store_true")
    q.add_argument("--new", action="store_true", help="the questions added since the files were written")
    a = sub.add_parser("answer", help="validate answers and keep the valid ones in the draft")
    a.add_argument("pairs", nargs="*", metavar="ID=VALUE")
    a.add_argument("--json", dest="answers_file", metavar="FILE", help="the answers as a JSON file")
    a.add_argument("--ack", metavar="DIGEST", help="the explanation's ack, for an option that needs one")
    e = sub.add_parser("explain", help="a question's explanation, or a topic's quoted documentation")
    e.add_argument("topic", metavar="TOPIC_OR_ID")
    for name, words in (("apply", "write the files"), ("start", "bring the demo up in its project")):
        sub.add_parser(name, help=words).add_argument("--dry-run", action="store_true")
    c = sub.add_parser("connect", help="take an option down and start what it replaced")
    c.add_argument("--off", metavar="local|funnel")
    t = sub.add_parser("tour", help="the tour's next step, or the one named")
    t.add_argument("--list", action="store_true")
    for flag in ("--step", "--skip", "--repeat"):
        t.add_argument(flag, metavar="ID")
    t.add_argument("--reset", action="store_true")
    t.add_argument("--end", action="store_true")
    s = sub.add_parser("secrets", help="the secrets the answers need, each set or missing")
    s.add_argument("--replace", metavar="NAME")
    sub.add_parser("check", help="the files against the engine's render").add_argument("--containers",
                                                                                       action="store_true")
    sub.add_parser("change", help="the wizard for one question").add_argument("id", metavar="ID")
    sub.add_parser("adopt", help="take a hand edit of settings.yaml as the engine's answer")
    sub.add_parser("restore", help="put the engine's version of settings.yaml back")
    d = sub.add_parser("doctor", help="the running demo, read only, each problem with its fix")
    d.add_argument("--containers", action="store_true")
    d.add_argument("--since", type=float, metavar="HOURS")
    d.add_argument("--bundle", action="store_true")
    d.add_argument("--out", metavar="FOLDER")
    for name in ("stop", "remove", "reset"):
        r = sub.add_parser(name, help="the engine's undo (section 5.9)")
        r.add_argument("--dry-run", action="store_true")
        r.add_argument("--yes", action="store_true")
        if name == "remove":
            r.add_argument("--everything", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    command = args.command or ("plan" if args.agent else WIZARD)
    # pda.release's one shared check, for every subcommand (DR-130)
    moved = release.gate("pda.install", command, args, what=f"pda.install: {command}")
    if moved:
        print(moved, file=sys.stderr)
        return 2
    print(f"pda.install: {args.command or 'the wizard'}: not built yet ({PARTS.get(command, 'Part 8.1')} of "
          "docs/designs/install.md, section 11); nothing was done", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
