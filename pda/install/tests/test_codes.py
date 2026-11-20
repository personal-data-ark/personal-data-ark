"""INS-24: every finding has a stable code, a message and a fix, and the codes are documented (docs/designs/
install.md, section 10). Each code has a level, a template, a fix with `by` (or none) and documents that resolve;
docs/commands.md's table equals the registry; every code the commands name is registered (every finding the
tests see is held to the registry by conftest's `agent`); and a code once listed is never missing: it stays, or
moves to RETIRED."""

from __future__ import annotations

import re
import string
from pathlib import Path

from pda import output
from pda.install import codes, docs

REPO = Path(__file__).resolve().parents[3]
# Every code as of Part 2 (2026-11-19): a code may be added, never dropped but into codes.RETIRED.
LISTED = frozenset("""
refused.elevated refused.release-copy refused.not-built refused.no-terminal refused.bad-argument
refused.secret-answer refused.needs-ack refused.orientation refused.settings-variable refused.test-project refused.both-connectors
preflight.passed preflight.os preflight.git-missing preflight.node-missing preflight.node-version
preflight.docker-missing preflight.docker-access preflight.compose-old preflight.compose-unread preflight.port-taken
preflight.origin-other demo.not-demo demo.store-own demo.health install.not-ours install.unknown install.tied
answer.invalid questions.unanswered draft.newer draft.unreadable draft.migrated settings.invalid files.hand-edit
files.not-applied files.env-stale files.cards-folder later.part gpu.small gpu.said start.up start.failed
start.unanswered start.address preflight.engine-old tour.demo-down tour.needs tour.finished tour.unreadable
containers.down ports.published check.passed settings.valid settings.refused settings.compose-unread
settings.made-up-life settings.own-data gpu.fits release.may-run release.refused leak.passed leak.found
leak.could-not-run
""".split())


def test_each_code_has_a_level_a_template_a_fix_and_documents_that_resolve():
    for name, c in codes.REGISTRY.items():
        assert output.CODE.match(name), name
        assert c.level in output.LEVELS, name
        assert c.template and c.template == c.template.strip(), name
        assert c.fix is None or (c.fix[0] in output.BY and c.fix[1] in ("run", "say") and c.fix[2]), name
        assert docs.anchor_exists(c.docs), (name, c.docs)
        fields = {f for _, f, _, _ in string.Formatter().parse(c.template) if f}
        if c.fix:
            fields |= {f for _, f, _, _ in string.Formatter().parse(c.fix[2]) if f}
        finding = codes.finding(name, **{f: "x" for f in fields})
        assert output._finding_problems(finding) == [], name


def test_the_commands_page_lists_exactly_the_registry():
    text = (REPO / "docs" / "commands.md").read_text(encoding="utf-8")
    section = text.split("## The codes", 1)[1].split("\n## ", 1)[0]
    rows = {}
    for line in section.splitlines():
        found = re.match(r"^\| `([^`]+)` \| (\w+) \| (.*) \| (agent|user|-) \|$", line)
        if found:
            rows[found.group(1)] = (found.group(2), found.group(3), found.group(4))
    expected = {name: (c.level, c.template.replace("|", "/"), c.fix[0] if c.fix else "-")
                for name, c in codes.REGISTRY.items()}
    assert rows == expected


def test_every_code_the_commands_name_is_registered():
    named = set()
    pattern = re.compile(r"""(?:Refusal\(|\.add\(|\(\(|emit_codes\([^\[]*\[\(|found\.append\(\(|"""
                         r"""findings\.append\(\(|\[\()\s*"([a-z][a-z0-9-]*\.[a-z0-9.-]+)\"""")
    sources = [*(REPO / "pda" / "install").glob("*.py"), REPO / "pda" / "settings.py", REPO / "pda" / "gpu.py",
               REPO / "pda" / "release.py", REPO / "deploy" / "leakscan.py"]
    for path in sources:
        named |= set(pattern.findall(path.read_text(encoding="utf-8")))
    named = {n for n in named if not n.endswith((".py", ".yaml", ".md", ".json", ".com"))}
    assert named and named <= set(codes.REGISTRY), named - set(codes.REGISTRY)


def test_a_listed_code_is_never_missing_and_a_retired_one_never_reused():
    assert LISTED <= set(codes.REGISTRY) | set(codes.RETIRED), LISTED - set(codes.REGISTRY) - set(codes.RETIRED)
    assert not set(codes.RETIRED) & set(codes.REGISTRY)
