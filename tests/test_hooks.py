"""The pre-commit, pre-merge-commit and commit-msg hooks, run for real in a throwaway repository.

Each test makes a fresh git repository in a temp folder, copies the hooks and the
privacy check into it, points core.hooksPath at them, and tries a commit. Planted
values are built at run time (see conftest.j), never stored in this file whole.

These tests are the evidence that the hooks refuse what they must, so they need
gitleaks: without it on PATH they fail, saying so. Set PDA_SKIP_GITLEAKS_TESTS=1 to
skip them instead (on a machine that cannot install it; never in CI).
"""

from __future__ import annotations

import os
import random
import shutil
import string
import subprocess
from pathlib import Path

import pytest

from conftest import GIT_ISOLATION, REPO, j

GITLEAKS = shutil.which("gitleaks")
GIT = shutil.which("git")
SKIP_VARIABLE = "PDA_SKIP_GITLEAKS_TESTS"

TOOLING = [".githooks/pre-commit", ".githooks/pre-merge-commit", ".githooks/commit-msg",
           ".githooks/_find_python.sh", "scripts/privacy_check.py", ".gitattributes"]


@pytest.fixture
def gitleaks():
    """Fails the test when gitleaks is missing, unless PDA_SKIP_GITLEAKS_TESTS=1 says to skip."""
    if GITLEAKS is None:
        if os.environ.get(SKIP_VARIABLE) == "1":
            pytest.skip(f"gitleaks is not on PATH and {SKIP_VARIABLE}=1")
        pytest.fail(
            "gitleaks is not on PATH, so the hook tests cannot run. Install gitleaks 8.x "
            "(see CONTRIBUTING.md) and open a new shell, or set "
            f"{SKIP_VARIABLE}=1 to skip these tests knowingly.",
            pytrace=False,
        )
    return GITLEAKS


def base_env(names_file=None, path=None):
    env = {k: v for k, v in os.environ.items() if k != "PDA_PRIVATE_NAMES" and not k.startswith("GIT_")}
    env.update(GIT_ISOLATION)
    if names_file is not None:
        env["PDA_PRIVATE_NAMES"] = str(names_file)
    if path is not None:
        env["PATH"] = path
    return env


class Repo:
    def __init__(self, root: Path):
        self.root = root

    def git(self, *args, env=None, check=True):
        result = subprocess.run([GIT, *args], cwd=self.root, capture_output=True, text=True,
                                env=env or base_env())
        if check and result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        return result

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def commits(self):
        result = self.git("rev-list", "--count", "HEAD", check=False)
        return int(result.stdout.strip()) if result.returncode == 0 else 0

    def commit(self, rel, text, message="Add a file", env=None, force=False):
        self.write(rel, text)
        self.git("add", *(["-f"] if force else []), rel)
        return self.git("commit", "-q", "-m", message, env=env, check=False)

    def plant(self, rel, text, message="Plant a value"):
        """Commit without the hooks: how a value the hooks refuse gets onto a test branch."""
        self.write(rel, text)
        self.git("add", rel)
        self.git("-c", "core.hooksPath=no-hooks-here", "commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "throwaway"
    root.mkdir()
    r = Repo(root)
    r.git("init", "-q", "-b", "main")
    r.git("config", "user.name", "Test Runner")
    r.git("config", "user.email", j("runner", "@example.com"))
    r.git("config", "core.autocrlf", "false")
    for rel in TOOLING:
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, dest)
        if rel.startswith(".githooks/") and not rel.endswith(".sh"):
            dest.chmod(0o755)
    r.git("config", "core.hooksPath", ".githooks")
    return r


@pytest.fixture
def seeded(repo, gitleaks):
    """The repository with its tooling committed through the hook itself."""
    repo.git("add", *TOOLING)
    result = repo.git("commit", "-q", "-m", "Add the hooks and the privacy check", check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    return repo


def refused(repo, result, before):
    out = result.stdout + result.stderr
    assert result.returncode != 0, out
    assert repo.commits() == before, out
    return out


def real_looking_email():
    return j("dana.whitfield", "@", "gmail", ".com")


def test_clean_commit_passes(seeded):
    before = seeded.commits()
    text = j("# Notes\n\nMail ada", "@example.com, call (415) 555-0142,\n",
             "serve on 192.0.2.10, keep files in C:\\Users\\<name>\\ark.\n")
    result = seeded.commit("docs/notes.md", text)
    assert result.returncode == 0, result.stdout + result.stderr
    assert seeded.commits() == before + 1
    assert "the patterns alone ran" in result.stdout + result.stderr


def test_made_up_secret_is_refused_by_gitleaks(seeded):
    rng = random.Random(20261111)
    body = "".join(rng.choice(string.ascii_letters + string.digits) for _ in range(32))
    secret = j("sk", "_live_", body)  # a payment-provider key shape the privacy check does not know
    before = seeded.commits()
    out = refused(seeded, seeded.commit("config.py", f'PAYMENTS_KEY = "{secret}"\n'), before)
    assert "gitleaks found a secret" in out
    assert secret not in out  # --redact


def test_real_looking_email_is_refused(seeded):
    before = seeded.commits()
    out = refused(seeded, seeded.commit("docs/team.md", f"Ask {real_looking_email()}\n"), before)
    assert "real-looking email address" in out


def test_staged_local_settings_are_refused(seeded):
    before = seeded.commits()
    result = seeded.commit(".claude/settings.local.json", '{"permissions": {}}\n', force=True)
    out = refused(seeded, result, before)
    assert ".claude/settings.local.json: this file is local settings" in out


def test_staged_local_settings_in_another_case_and_name_are_refused(seeded):
    before = seeded.commits()
    result = seeded.commit("sub/.Claude/Settings.Local.json.bak", "{}\n", force=True)
    out = refused(seeded, result, before)
    assert "this file is local settings" in out


def test_private_term_is_refused_and_never_printed(seeded, names_file):
    before = seeded.commits()
    result = seeded.commit("docs/plan.md", "Weekend at marrowby hall.\n", env=base_env(names_file))
    out = refused(seeded, result, before)
    assert "(2 terms)" in out
    assert "docs/plan.md:1: private term (#4 in the names file)" in out
    assert "marrowby" not in out.lower()


def test_private_term_inside_an_identifier_is_refused(seeded, names_file):
    before = seeded.commits()
    result = seeded.commit("app.py", "quillfeather_client = QuillfeatherClient()\n", env=base_env(names_file))
    out = refused(seeded, result, before)
    assert "app.py:1: private term (#3 in the names file)" in out
    assert "quillfeather" not in out.lower()


def test_private_term_in_the_message_is_refused(seeded, names_file):
    before = seeded.commits()
    result = seeded.commit("docs/ok.md", "Nothing personal.\n", message="Notes from Quillfeather",
                           env=base_env(names_file))
    out = refused(seeded, result, before)
    assert "commit-msg" in out and "quillfeather" not in out.lower()


def test_comment_line_of_a_message_is_checked(seeded, names_file):
    before = seeded.commits()
    result = seeded.commit("docs/ok.md", "Nothing personal.\n", message="Add notes\n\n# for Quillfeather",
                           env=base_env(names_file))
    out = refused(seeded, result, before)
    assert "(commit message):3: private term" in out


def test_email_in_a_message_is_refused_except_on_trailers(seeded):
    before = seeded.commits()
    trailer = j("Co-Authored-By: A Bot <bot", "@", "vendor", ".com>")
    result = seeded.commit("docs/a.md", "a\n", message=f"Add a\n\nThanks to {real_looking_email()}\n\n{trailer}")
    out = refused(seeded, result, before)
    assert "(commit message):3: real-looking email address" in out
    result = seeded.commit("docs/b.md", "b\n", message=f"Add b\n\n{trailer}")
    assert result.returncode == 0, result.stdout + result.stderr
    assert seeded.commits() == before + 1


def test_the_staged_blob_is_checked_not_the_working_file(seeded):
    before = seeded.commits()
    # a clean file staged, then the working copy dirtied: the commit holds the clean one
    seeded.write("docs/a.md", "clean\n")
    seeded.git("add", "docs/a.md")
    seeded.write("docs/a.md", f"dirty {real_looking_email()}\n")
    result = seeded.git("commit", "-q", "-m", "Add a", check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert seeded.commits() == before + 1
    # a dirty file staged, then the working copy cleaned: refused
    seeded.write("docs/b.md", f"dirty {real_looking_email()}\n")
    seeded.git("add", "docs/b.md")
    seeded.write("docs/b.md", "clean\n")
    out = refused(seeded, seeded.git("commit", "-q", "-m", "Add b", check=False), before + 1)
    assert "docs/b.md:1: real-looking email address" in out


def test_a_merge_runs_the_checks(seeded):
    before = seeded.commits()
    seeded.git("checkout", "-q", "-b", "side")
    seeded.plant("docs/team.md", f"Ask {real_looking_email()}\n")
    seeded.git("checkout", "-q", "main")
    seeded.plant("docs/other.md", "unrelated\n", message="Another change")
    result = seeded.git("merge", "--no-ff", "-q", "-m", "Merge side", "side", check=False)
    out = result.stdout + result.stderr
    assert result.returncode != 0, out
    assert "docs/team.md:1: real-looking email address" in out
    assert seeded.commits() == before + 1  # only the planted commit on main; no merge commit


def test_a_clean_merge_passes(seeded):
    before = seeded.commits()
    seeded.git("checkout", "-q", "-b", "side")
    seeded.plant("docs/side.md", "side notes\n")
    seeded.git("checkout", "-q", "main")
    seeded.plant("docs/other.md", "unrelated\n", message="Another change")
    result = seeded.git("merge", "--no-ff", "-q", "-m", "Merge side", "side", check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert seeded.commits() == before + 3


def path_without(*tool_names):
    """A PATH holding the folders of git, sh, Python and gitleaks, less those of the named tools."""
    dirs = []
    for tool in ("git", "sh", "python", "python3", "gitleaks"):
        found = shutil.which(tool)
        if found:
            d = str(Path(found).parent)
            if d not in dirs:
                dirs.append(d)
    drop = {str(Path(shutil.which(t)).parent) for t in tool_names if shutil.which(t)}
    kept = [d for d in dirs if d not in drop]
    return os.pathsep.join(kept), kept


def test_missing_gitleaks_fails_closed(repo):
    path, kept = path_without("gitleaks")
    if any(shutil.which("gitleaks", path=d) for d in kept):
        pytest.skip("gitleaks shares a folder with git or Python here")
    result = repo.commit("a.md", "hello\n", env=base_env(path=path))
    out = refused(repo, result, 0)
    assert "gitleaks was not found" in out and "Install" in out


def test_missing_python_fails_closed(repo, gitleaks):
    path, kept = path_without("python", "python3")
    if any(shutil.which(p, path=d) for d in kept for p in ("python", "python3", "py")):
        pytest.skip("Python shares a folder with git or gitleaks here")
    result = repo.commit("a.md", "hello\n", env=base_env(path=path))
    out = refused(repo, result, 0)
    assert "Python 3.9 or newer was not found" in out
