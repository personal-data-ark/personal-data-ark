"""No user-facing text says `pda` (docs/designs/ark-rename.md, sections 1, 5 and 7.5; DR-311, DR-363): what a user of
the demo sees or types says Ark. Scanned: the strings the engine prints (`pda/install/tour.py`, `codes.py`,
`manifest.py`, `__main__.py`: every string constant but a docstring), AGENTS.md, GEMINI.md, the skill, and every
document `llms.txt` lists outside its "Optional" part, for `pda` as a word, `pda-` and `pda_`.

Allowed, as section 5 keeps them: the contract's `PDA-n` ids and the `PDA_*` variables (upper case: never matched),
the code's own names (`pda/...` paths and `pda.<module>`, but never `pda.install`, the command, which is
`ark.install`), the own-data path's commands (`python -m pda.settings` and the like), the store's own-data mark
`pda.own_data`, the release copy's marks, the OAuth scope and the answers' footer (`-- pda --`), the images' insides
(`/run/pda-...`, `/var/lib/pda-...`), the action agent's names, the nights' own images, and the history: the old
demo's paragraph in docs/commands.md and deploy/README.md's "Moving to the name `ark`"."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
ENGINE = ("pda/install/tour.py", "pda/install/codes.py", "pda/install/manifest.py", "pda/install/__main__.py")
GUIDES = ("AGENTS.md", "GEMINI.md", ".claude/skills/install-ark/SKILL.md", "README.md")

FOUND = re.compile(r"(?<![\w.$/{-])pda(?:\b|[-_])")
ALLOWED = re.compile("|".join([
    r"(?<![\w.$/{-])pda\.(?!install\b)[a-z_]+",          # the code's own modules, and pda.own_data, pda.release
    r"(?<![\w.$/{-])pda/",                               # the code's own paths
    r"-- pda --", r"`pda` scope", r"the `pda`\s+scope", r"\bpda offline_access",
    r"(?<![\w.$/{-])pda-(?:action-agent|agent|vm-agent|vm-link|test-page|quality|redteam|first-action-hashes|"
    r"release-copy|conformance)",
    r"\[pda\] release",
    r"python -m pda\.install keeps working",              # the old command's one note on stderr (DR-362)
    r"--project pda\b",                                   # an Ark of your own made before the rename
    r"`pda` that would be imported",                      # the package, as the admin copy refuses a planted one
]))
SKIP_START = (re.compile(r"^\*\*A demo installed as `pda`\*\*"), re.compile(r"^## Moving to the name `ark`"))


def _listed() -> list[str]:
    """The documents llms.txt lists for users: every link above its "Optional" part."""
    text = (REPO / "llms.txt").read_text(encoding="utf-8").split("## Optional", 1)[0]
    return sorted({m for m in re.findall(r"\]\(([^)#]+)\)", text) if (REPO / m).is_file()})


def _lines(text: str) -> list[tuple[int, str]]:
    """The lines to read: the history's paragraph and section passed over whole."""
    out, skipping = [], None
    for number, line in enumerate(text.splitlines(), 1):
        if skipping == "para" and not line.strip():
            skipping = None
        elif skipping == "section" and line.startswith("## "):
            skipping = None
        if skipping is None:
            if SKIP_START[0].match(line):
                skipping = "para"
            elif SKIP_START[1].match(line):
                skipping = "section"
        if skipping is None:
            out.append((number, line))
    return out


def _said(line: str) -> list[str]:
    rest = ALLOWED.sub(" ", line)
    return [m.group(0) for m in FOUND.finditer(rest)]


def _strings(path: Path) -> list[tuple[int, str]]:
    """Every string constant of a module but its docstrings, with its line."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    return [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def test_the_scan_finds_what_it_looks_for_and_passes_what_section_5_keeps():
    for said in ("the project `pda`", "pda-gateway:0.1-dev", "pda_store-data", "python -m pda.install plan",
                 "compose -p pda -f x"):
        assert _said(said), said
    for kept in ("PDA-12", "PDA_STORE_USER", "python -m pda.settings env --write", "pda.own_data", "-- pda --",
                 "`pda/output.py`", "/run/pda-gateway", "pda-action-agent", "the `pda` scope", "ark-demo_store-data"):
        assert not _said(kept), kept


@pytest.mark.parametrize("rel", ENGINE)
def test_the_engines_printed_strings_say_ark(rel):
    found = [(n, s[:80]) for n, s in _strings(REPO / rel) if _said(s)]
    assert found == [], (rel, found)


@pytest.mark.parametrize("rel", sorted(set(GUIDES) | set(_listed())))
def test_the_documents_a_user_reads_say_ark(rel):
    found = [(n, line.strip()[:100]) for n, line in _lines((REPO / rel).read_text(encoding="utf-8")) if _said(line)]
    assert found == [], (rel, found)
