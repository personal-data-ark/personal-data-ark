#!/usr/bin/env python3
"""npm audit for the page, in CI (stage L, DR-73):

    python scripts/npm_audit.py [web/app]

Runs `npm audit --json` in the page's folder and fails on any advisory of high or critical severity that
web/app/audit-allow.json does not name. That file lists each advisory kept, by its GHSA id, with the
reason it does not reach the page as served (DR-73 records each one); an entry naming an advisory that no
longer appears is reported, so the list shrinks when a fix lands. Exit status 0 clean, 1 a finding, 2 the
audit could not run. Standard library only.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FAIL_AT = {"high", "critical"}
GHSA = re.compile(r"GHSA-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4}")


def advisories(report: dict) -> dict[str, dict]:
    """Every advisory in the report: GHSA id -> {severity, title, packages}."""
    found: dict[str, dict] = {}
    for name, vuln in (report.get("vulnerabilities") or {}).items():
        for via in vuln.get("via") or []:
            if not isinstance(via, dict):
                continue                                  # a package that only depends on a vulnerable one
            m = GHSA.search(str(via.get("url", "")))
            key = m.group(0) if m else f"npm-{via.get('source')}"
            entry = found.setdefault(key, {"severity": via.get("severity", "unknown"), "title": via.get("title", ""),
                                           "packages": set()})
            entry["packages"].add(name)
    return found


def judge(found: dict[str, dict], allowed: dict[str, str]) -> tuple[list[str], list[str]]:
    failing = [k for k, v in sorted(found.items()) if v["severity"] in FAIL_AT and k not in allowed]
    stale = [k for k in sorted(allowed) if k not in found]
    return failing, stale


def report_problem(report, returncode: int) -> str | None:
    """Why npm's answer is not an audit report, or None. npm exits 1 when it found vulnerabilities (at any
    severity) and still writes the report; any other failure (the registry unreachable, no lock file) writes
    an `error` object, or no counts: that is no audit, and must not read as a clean one."""
    if not isinstance(report, dict):
        return "npm audit's output is not a report"
    if "error" in report:
        error = report["error"] if isinstance(report["error"], dict) else {}
        return f"npm audit failed ({str(error.get('code', ''))[:40]}: {str(error.get('summary', ''))[:200]})"
    counts = (report.get("metadata") or {}).get("vulnerabilities") if isinstance(report.get("metadata"), dict) else None
    if not isinstance(counts, dict):
        return "npm audit's report holds no counts (metadata.vulnerabilities): no audit ran"
    if returncode not in (0, 1) or (returncode == 1 and not any(v for k, v in counts.items() if k != "total"
                                                                  and isinstance(v, int))):
        return f"npm audit exited {returncode} without reporting a vulnerability"
    return None


def main(argv: list[str] | None = None) -> int:
    folder = REPO / (argv or sys.argv[1:] or ["web/app"])[0]
    npm = shutil.which("npm")
    if npm is None:
        print("npm_audit: npm was not found", file=sys.stderr)
        return 2
    done = subprocess.run([npm, "audit", "--json"], cwd=folder, capture_output=True, text=True)
    try:
        report = json.loads(done.stdout)
    except ValueError:
        print(f"npm_audit: npm audit gave no report ({done.stderr.strip()[:200]})", file=sys.stderr)
        return 2
    problem = report_problem(report, done.returncode)
    if problem:
        print(f"npm_audit: {problem}", file=sys.stderr)
        return 2
    allowed = {a["id"]: a["reason"] for a in json.loads((folder / "audit-allow.json").read_text(encoding="utf-8"))}
    found = advisories(report)
    failing, stale = judge(found, allowed)
    for key, v in sorted(found.items()):
        state = "FAIL" if key in failing else ("kept (audit-allow.json)" if key in allowed else "below the threshold")
        print(f"{key} {v['severity']} {', '.join(sorted(v['packages']))}: {v['title']} -- {state}")
    for key in stale:
        print(f"{key}: listed in audit-allow.json but no longer reported; take it out")
    print(f"npm_audit: {len(found)} advisories, {len(failing)} failing at high or critical")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
