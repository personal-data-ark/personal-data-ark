"""Every `python -m quality ...` the docs name is the runner's own (Part 6.3's "Done when", DR-157): each parses
with `quality.__main__`'s own parser, its placeholders standing as they are written. Nothing is run."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

from quality.__main__ import parser

REPO = Path(__file__).resolve().parents[2]
DOCS = ("docs/model-quality.md", "README.md", "docs/security-testing.md", "CONTRIBUTING.md")
COMMAND = re.compile(r"`python -m quality ([^`]+)`")


def named() -> list[tuple[str, str]]:
    return [(doc, found) for doc in DOCS for found in COMMAND.findall((REPO / doc).read_text(encoding="utf-8"))]


def test_the_docs_name_the_runners_commands():
    found = {doc for doc, _ in named()}
    assert {"docs/model-quality.md", "README.md", "docs/security-testing.md"} <= found


@pytest.mark.parametrize("doc, command", named())
def test_each_command_in_the_docs_parses(doc, command):
    args = parser().parse_args(shlex.split(command))
    assert args.command in {"life", "calibrate", "rejudge", "night", "split", "ship"}, (doc, command)


def test_a_command_the_runner_does_not_have_fails_to_parse():
    with pytest.raises(SystemExit):
        parser().parse_args(["rubric", "results.json"])
