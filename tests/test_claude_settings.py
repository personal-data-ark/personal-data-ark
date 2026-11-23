"""INS-32: the committed deny list covers the private files (docs/designs/install.md, sections 7.2 and 9.1; DR-284).

`.claude/settings.json` is the repository's own Claude Code settings: `permissions.deny` alone, two `Read(...)` entries
for each file and folder of rule 4, taken from `manifest.PRIVATE_FILES` (the list `RULES` names), and nothing else: no
`allow`, no `ask`, no hook, no server, no environment. The first entry is anchored to the folder Claude Code started
in (`Read(./settings.yaml)`); the second matches the same path under any folder (`Read(**/settings.yaml)`), so a
session opened in a subfolder, or in the main checkout reading a worktree's files, is covered too (install-10 review,
L5). It stops Claude Code's Read tool on those files, and the file commands Claude Code recognises in a shell command
it can analyse; a command that reaches a file another way (`grep -r`, a script) is outside it (section 9.3), so it is
a second line, not a boundary. Whether Claude Code folds case on Windows when it matches is left to Part 11's live
check.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from pda.install import manifest

REPO = Path(__file__).resolve().parents[1]
SETTINGS = REPO / ".claude" / "settings.json"


def _settings() -> dict:
    return json.loads(SETTINGS.read_text(encoding="utf-8"))


def entries_for(private: str) -> tuple[str, str]:
    """The two deny entries for one of rule 4's paths: anchored at the session's folder, and under any folder. A
    folder (`secrets/`) is everything under it, a file itself."""
    path = f"{private}**" if private.endswith("/") else private
    return f"Read(./{path})", f"Read(**/{path})"


def wanted() -> set[str]:
    return {e for p in manifest.PRIVATE_FILES for e in entries_for(p)}


def missing(deny) -> set[str]:
    """The entries rule 4 needs that a deny list lacks."""
    return wanted() - set(deny)


def _matches(entry: str, rel: str) -> bool:
    """Whether a `Read(...)` entry matches a path relative to the repository, as gitignore-style patterns do: `./`
    anchors at the root, `**/` is any folder or none, `**` at the end is everything under, `*` stays within a name."""
    pattern = entry[len("Read("):-1]
    out, i = "", 0
    if pattern.startswith("./"):
        pattern = pattern[2:]
    elif pattern.startswith("**/"):
        out, pattern = "(?:.*/)?", pattern[3:]
    while i < len(pattern):
        if pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.fullmatch(out, rel) is not None


def _git(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *argv], cwd=REPO, capture_output=True, check=False)


def tracked() -> list[str]:
    done = _git("ls-files", "-z")
    assert done.returncode == 0, done.stderr
    return [raw.decode("utf-8") for raw in done.stdout.split(b"\x00") if raw]


def test_ins32_the_settings_parse_and_hold_a_deny_list_alone():
    found = _settings()
    assert set(found) == {"permissions"}, "the committed settings hold the deny list alone"
    assert set(found["permissions"]) == {"deny"}, "no allow, ask or other permission: the deny list alone"
    deny = found["permissions"]["deny"]
    assert isinstance(deny, list) and deny and all(isinstance(e, str) for e in deny)
    assert len(deny) == len(set(deny))


def test_ins32_every_private_file_of_rule_4_is_denied_to_read_in_both_forms():
    deny = _settings()["permissions"]["deny"]
    for private in manifest.PRIVATE_FILES:
        assert f"`{private}`" in manifest.RULES[3], private          # the list rule 4 names
        anchored, anywhere = entries_for(private)
        assert anchored in deny and anywhere in deny, private
    assert missing(deny) == set()


def test_ins32_the_list_is_rule_4s_and_nothing_else():
    assert set(_settings()["permissions"]["deny"]) == wanted()


def test_ins32_the_check_finds_a_missing_entry():
    deny = _settings()["permissions"]["deny"]
    assert entries_for("secrets/") == ("Read(./secrets/**)", "Read(**/secrets/**)")
    assert entries_for("deploy/.env") == ("Read(./deploy/.env)", "Read(**/deploy/.env)")
    for entry in deny:
        assert missing([e for e in deny if e != entry]) == {entry}, entry
    assert missing([]) == wanted() and len(wanted()) == 2 * len(manifest.PRIVATE_FILES)


def test_ins32_the_entries_match_the_private_files_where_they_are():
    for private in manifest.PRIVATE_FILES:
        rel = private.replace("*", "adopt-20261122") + ("held" if private.endswith("/") else "")
        anchored, anywhere = entries_for(private)
        assert _matches(anchored, rel) and _matches(anywhere, rel), private
        assert _matches(anywhere, f"sub/folder/{rel}") and not _matches(anchored, f"sub/folder/{rel}"), private
        assert _matches(anywhere, f".claude/worktrees/install-10/{rel}"), private
    assert not _matches("Read(**/settings.yaml)", "settings.example.yaml")
    assert not _matches("Read(**/secrets/**)", "docs/secrets.md")


def test_ins32_no_tracked_file_is_denied():
    """No file of the repository's, the guides' and the documents they send the agent to among them, matches an
    entry: the deny list holds the private files back and nothing the agent needs to read."""
    deny = _settings()["permissions"]["deny"]
    files = tracked()
    assert "AGENTS.md" in files and "llms.txt" in files and "settings.example.yaml" in files
    hit = sorted((rel, e) for rel in files for e in deny if _matches(e, rel))
    assert not hit, hit


def test_the_only_committed_claude_settings_is_this_one():
    """git tracks one Claude Code settings file, this one, and no local one anywhere; settings.local.json is the
    machine's own and gitignored; the skill is a file of its own, not a setting."""
    files = tracked()
    settings = sorted(rel for rel in files if re.search(r"(^|/)\.claude/settings[^/]*\.json$", rel))
    assert settings == [".claude/settings.json"], settings
    assert _git("check-ignore", "-q", "--no-index", ".claude/settings.local.json").returncode == 0
    assert ".claude/skills/install-ark/SKILL.md" in files
