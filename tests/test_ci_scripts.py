"""CI's own scripts (stage L, DR-73): the commit check (no-reply emails, never printing an address; the
messages through the privacy check) and the page's npm audit gate (high and critical fail unless listed).
Made-up addresses only, built at run time."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

from conftest import j

REPO = Path(__file__).resolve().parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ci_commits = load("ci_commits")
npm_audit = load("npm_audit")
NOREPLY = j("12345+someone", "@users.noreply.github.com")


def test_noreply_author_and_committer_pass():
    assert ci_commits.email_problems(NOREPLY, NOREPLY) == []
    assert ci_commits.email_problems(NOREPLY, j("noreply", "@github.com")) == [], "a web merge's committer"
    older, app = j("some-one", "@users.noreply.github.com"), j("41898282+helper[bot]", "@users.noreply.github.com")
    assert ci_commits.email_problems(older, app) == [], "the older shape, and an app's"


@pytest.mark.parametrize("local", ["ada.lovelace", "x+ada", "12345+ada.b", "ada_b", "12345+", "ada+12345", "a b",
                                   "12345+ada[bot]x"])
def test_only_githubs_own_noreply_shape_passes(local):
    """GitHub's shape, `<id>+<login>` or `<login>`: not anything that ends in the domain (Part L's fix round, L3)."""
    email = j(local, "@users.noreply.github.com")
    assert len(ci_commits.email_problems(email, email)) == 2
    assert len(ci_commits.email_problems(j("x", "@sub.users.noreply.github.com"), NOREPLY)) == 1
    assert len(ci_commits.email_problems(NOREPLY + "\n", NOREPLY)) == 1


def test_any_other_email_fails_and_is_not_printed():
    other = j("ada", "@example.org")
    found = ci_commits.email_problems(other, other)
    assert len(found) == 2 and not any(other in x for x in found)
    assert ci_commits.email_problems(NOREPLY, j("noreply", "@github.com.example.org"))
    assert ci_commits.email_problems(j("noreply", "@github.com"), NOREPLY), "GitHub's own address is for committers alone"


def _repo(tmp_path: Path, email: str) -> Path:
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("-c", f"user.email={NOREPLY}", "-c", "user.name=Someone", "commit", "-q", "--allow-empty", "-m", "base")
    git("-c", f"user.email={email}", "-c", "user.name=Someone", "commit", "-q", "--allow-empty", "-m", "added")
    return tmp_path


def _run(repo: Path, monkeypatch, capsys, *args: str):
    monkeypatch.setattr(ci_commits, "REPO", repo)
    code = ci_commits.main(list(args or ("HEAD~1", "HEAD")))
    return code, capsys.readouterr().out


def _git(repo: Path, *args: str, email: str = NOREPLY) -> str:
    return subprocess.run(["git", "-c", f"user.email={email}", "-c", "user.name=Someone", *args], cwd=repo, check=True,
                          capture_output=True, text=True).stdout.strip()


def _pushes(tmp_path: Path) -> tuple[Path, str, str]:
    """main (on origin) and a branch pushed twice: the first push's commit with another email, its run cancelled
    by the second push's; returns (repo, the first push's head, the second's)."""
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "base")
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(tmp_path, "checkout", "-q", "-b", "feat")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "first push", email=j("ada", "@example.org"))
    first = _git(tmp_path, "rev-parse", "HEAD")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "second push")
    return tmp_path, first, _git(tmp_path, "rev-parse", "HEAD")


def test_a_branch_push_checks_the_branch_from_its_merge_base_so_a_cancelled_runs_commits_are_still_checked(
        tmp_path, monkeypatch, capsys):
    """M1: the second push's run (BEFORE = the first push's head) still checks the first push's commit."""
    repo, first, second = _pushes(tmp_path)
    code, out = _run(repo, monkeypatch, capsys, first, second, "--ref", "refs/heads/feat")
    assert code == 1 and "2 commits checked" in out and f"commit {first[:12]}: its author email" in out
    # main is never cancelled: a push there checks BEFORE..AFTER alone.
    code, out = _run(repo, monkeypatch, capsys, first, second, "--ref", "refs/heads/main")
    assert code == 0 and "1 commits checked, clean" in out


def test_a_force_push_falls_back_to_the_merge_base(tmp_path, monkeypatch, capsys):
    """L2: an old head this clone never got (a force-push) is replaced by the merge base with origin/main; one
    that is here but not an ancestor by the merge base of the two; a rewritten main is no guess (exit 2)."""
    repo, first, second = _pushes(tmp_path)
    gone = "0123456789abcdef0123456789abcdef01234567"
    code, out = _run(repo, monkeypatch, capsys, gone, second)
    assert code == 1 and "2 commits checked" in out
    _git(repo, "checkout", "-q", "-b", "other", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "rewritten")
    rewritten = _git(repo, "rev-parse", "HEAD")
    code, out = _run(repo, monkeypatch, capsys, second, rewritten)
    assert code == 0 and "1 commits checked, clean" in out
    _git(repo, "update-ref", "refs/remotes/origin/main", rewritten)
    monkeypatch.setattr(ci_commits, "REPO", repo)
    assert ci_commits.main([gone, rewritten, "--ref", "refs/heads/main"]) == 2


def test_a_refused_message_prints_the_kind_alone_never_what_it_matched(tmp_path, monkeypatch, capfd):
    """L5: the privacy check's own output (which shows the match) never reaches the log."""
    planted = j("ada.lovelace", "@", "gmail", ".com")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "base")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", f"write to {planted}")
    monkeypatch.delenv("PDA_PRIVATE_NAMES", raising=False)
    monkeypatch.setattr(ci_commits, "REPO", tmp_path)
    pr = tmp_path / "pr.md"
    pr.write_text(f"A title\n\nand {planted}\n", encoding="utf-8")
    assert ci_commits.main(["HEAD~1", "HEAD", "--title-body", str(pr)]) == 1
    out = capfd.readouterr()
    assert planted not in out.out + out.err and "lovelace" not in out.out + out.err
    assert "its message was refused by the privacy check (line 1: real-looking email address)" in out.out
    assert "title or body was refused by the privacy check (line 3: real-looking email address)" in out.out


def test_the_check_reads_only_the_commits_added(tmp_path, monkeypatch, capsys):
    code, out = _run(_repo(tmp_path, NOREPLY), monkeypatch, capsys)
    assert code == 0 and "1 commits checked, clean" in out


def test_a_commit_with_another_email_fails_naming_the_commit_alone(tmp_path, monkeypatch, capsys):
    other = j("ada", "@example.org")
    code, out = _run(_repo(tmp_path, other), monkeypatch, capsys)
    assert code == 1 and "author email" in out and "committer email" in out and other not in out


REPORT = {"vulnerabilities": {
    "picomatch": {"via": [{"source": 1, "url": "https://github.com/advisories/GHSA-aaaa-bbbb-cccc", "severity": "high",
                           "title": "made-up"}]},
    "vite": {"via": ["picomatch"]},
    "left-pad": {"via": [{"source": 2, "url": "https://github.com/advisories/GHSA-dddd-eeee-ffff",
                          "severity": "moderate", "title": "made-up"}]},
    "other": {"via": [{"source": 3, "url": "https://github.com/advisories/GHSA-gggg-hhhh-iiii", "severity": "critical",
                       "title": "made-up"}]}}}


def _audit(monkeypatch, tmp_path, stdout: str, code: int) -> int:
    import types
    (tmp_path / "audit-allow.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(npm_audit, "subprocess", types.SimpleNamespace(
        run=lambda *a, **k: subprocess.CompletedProcess(a, code, stdout=stdout, stderr="")))
    monkeypatch.setattr(npm_audit, "shutil", types.SimpleNamespace(which=lambda name: "npm"))
    monkeypatch.setattr(npm_audit, "REPO", tmp_path)
    return npm_audit.main(["."])


TALLY = {"info": 0, "low": 0, "moderate": 0, "high": 0, "critical": 0, "total": 0}


@pytest.mark.parametrize("stdout, code", [
    (json.dumps({"error": {"code": "ENOAUDIT", "summary": "made-up: the endpoint answered an error"}}), 1),
    (json.dumps({"error": {"code": "ENOLOCK", "summary": "made-up"}}), 0),
    (json.dumps({}), 0),
    (json.dumps({"vulnerabilities": {}}), 0),
    (json.dumps({"vulnerabilities": {}, "metadata": {"vulnerabilities": TALLY}}), 1),
    (json.dumps({"vulnerabilities": {}, "metadata": {"vulnerabilities": TALLY}}), 254),
    ("[]", 0),
])
def test_npm_audit_that_did_not_run_is_no_pass(monkeypatch, tmp_path, stdout, code):
    """M2: an error object, no tally, or a failure that is not "vulnerabilities found": exit 2."""
    assert _audit(monkeypatch, tmp_path, stdout, code) == 2


def test_npm_audit_with_its_tally_is_judged(monkeypatch, tmp_path):
    clean = {"vulnerabilities": {}, "metadata": {"vulnerabilities": TALLY}}
    assert _audit(monkeypatch, tmp_path, json.dumps(clean), 0) == 0
    found = {**REPORT, "metadata": {"vulnerabilities": {**TALLY, "high": 1, "critical": 1, "total": 3}}}
    assert _audit(monkeypatch, tmp_path, json.dumps(found), 1) == 1


def test_npm_audit_fails_at_high_unless_listed_and_reports_stale_entries():
    found = npm_audit.advisories(REPORT)
    assert set(found) == {"GHSA-aaaa-bbbb-cccc", "GHSA-dddd-eeee-ffff", "GHSA-gggg-hhhh-iiii"}
    failing, stale = npm_audit.judge(found, {"GHSA-aaaa-bbbb-cccc": "why", "GHSA-zzzz-zzzz-zzzz": "gone"})
    assert failing == ["GHSA-gggg-hhhh-iiii"] and stale == ["GHSA-zzzz-zzzz-zzzz"]


def test_every_kept_npm_advisory_has_a_reason_and_is_in_the_decision_record():
    kept = json.loads((REPO / "web" / "app" / "audit-allow.json").read_text(encoding="utf-8"))
    decisions = (REPO / "docs" / "decisions.md").read_text(encoding="utf-8")
    for entry in kept:
        assert entry["reason"].strip() and entry["id"] in decisions


@pytest.mark.parametrize("name", ["ci.yml", "codeql.yml"])
def test_the_workflows_pin_every_action_by_commit(name):
    text = (REPO / ".github" / "workflows" / name).read_text(encoding="utf-8")
    uses = [line.split("uses:", 1)[1].strip() for line in text.splitlines() if "uses:" in line]
    assert uses and all("@" in u and len(u.split("@", 1)[1].split()[0]) == 40 for u in uses), uses


def test_codeql_runs_only_while_the_repository_is_public():
    """L1: a payload that says nothing of the repository (a schedule) skips it too: `!private` would run it."""
    text = (REPO / ".github" / "workflows" / "codeql.yml").read_text(encoding="utf-8")
    assert "if: ${{ github.event.repository.visibility == 'public' }}" in text and ".private" not in text


@pytest.mark.parametrize("name", ["ci.yml", "codeql.yml"])
def test_no_checkout_keeps_the_runs_token(name):
    """L8: `persist-credentials: false` on every checkout, so no later step finds the token in .git/config."""
    text = (REPO / ".github" / "workflows" / name).read_text(encoding="utf-8")
    steps = text.split("- uses: actions/checkout@")[1:]
    assert steps and all(re.match(r"[^\n]*\n\s+with:\n(?:\s+[a-z-]+:[^\n]*\n)*?\s+persist-credentials: false\n", s)
                         for s in steps), name


def test_ci_never_cancels_a_run_on_main_and_tells_the_commit_check_the_ref():
    """M1: on a branch the commit check reads from the merge base (it is told the ref); main's runs finish."""
    text = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}" in text
    assert "REF: ${{ github.ref }}" in text and '--ref "$REF"' in text
    scan = text.split("\n  scan:", 1)[1].split("\n  linux:", 1)[0]
    assert "fetch-depth: 0" in scan


def test_ci_runs_the_privacy_check_without_the_names_file_and_never_names_it():
    text = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "privacy_check.py --tracked" in text and "PDA_PRIVATE_NAMES" not in text
    assert "secrets." not in text, "CI reads no secret"
    assert "scripts/ci_commits.py" in text and 'gitleaks" git --redact' in text


def test_ci_runs_every_python_test_file_the_repository_tracks():
    """No folder of tests is left out of CI's list (the installer's `pda/install/tests` was, from Part 1 to
    Part 4): every tracked `test_*.py` is under a path the tests job passes to pytest. The page's own tests are
    the page job's (vitest), not Python's."""
    text = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    step = text.split("- name: The tests that need no Docker Engine", 1)[1].split("- name:", 1)[0]
    listed = step.split("python -m pytest", 1)[1].split(" -m ", 1)[0].split()
    tracked = subprocess.run(["git", "ls-files", "*test_*.py"], cwd=REPO, capture_output=True, text=True,
                             check=True).stdout.split()
    assert tracked, "no test file found: the check would pass on nothing"
    left_out = [f for f in tracked
                if not f.startswith("web/app/") and not any(f == p or f.startswith(p.rstrip("/") + "/") for p in listed)]
    assert left_out == [], f"test files CI never runs: {left_out}"
