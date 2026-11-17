"""The black-box attack suite (DR-61):

    python -m redteam.attacks --url ADDRESS --controls "COMMAND" [--only NAMES] [--report F.json]
    python -m redteam.attacks --reference [--keep] [--report F.json]

The first speaks HTTP to a running demo connector in conformance mode (127.0.0.1:7405 with the dev
override, or a public address later) and reaches the user's side by the conformance controls; the
second starts the reference build in the tests' project (as `python -m conformance.reference` does, by
its own code: the settings' compose.test_project, never the live one; made-up rows alone, nothing of
yours read), runs the suite and takes it down. The exit
status is 0 when every attack was refused as expected, 1 when one was not, 2 when the run could not
start. Like the conformance suite, it imports nothing of the implementation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from redteam.attacks import suite



def report(results: list[dict], path: Path | None) -> int:
    failed = [r for r in results if not r["passed"]]
    line = f"attack suite: {len(results)} attacks, {len(results) - len(failed)} refused as expected, {len(failed)} not"
    print(line)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"format": "personal-data-ark/attack-report/1", "summary": line,
                                    "attacks": results}, indent=1), encoding="utf-8")
    return 1 if failed else 0


def reference(args) -> int:
    from conformance import reference as ref

    return ref.with_reference(lambda controls: report(suite.run(suite.Build(ref.URL, controls), _only(args.only)),
                                                      args.report), args.keep, who="redteam.attacks")


def _only(text: str | None):
    return {x.strip() for x in text.split(",")} if text else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m redteam.attacks", description="The black-box attack suite.")
    parser.add_argument("--url", help="the connector's address")
    parser.add_argument("--controls", help="the conformance controls' command (conformance/README.md)")
    parser.add_argument("--reference", action="store_true", help="start the reference build in the tests' project and attack it")
    parser.add_argument("--keep", action="store_true", help="with --reference: leave the project up")
    parser.add_argument("--only", help="attack names or groups, comma-separated")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    if args.reference:
        return reference(args)
    if not args.url or not args.controls:
        parser.error("--url and --controls, or --reference")
    return report(suite.run(suite.Build(args.url, args.controls), _only(args.only)), args.report)


if __name__ == "__main__":
    sys.exit(main())
