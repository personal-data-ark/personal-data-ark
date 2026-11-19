"""Every compose file that mounts the page's code mounts model quality's too: the page's server imports
`quality.card`, `canary` and `grade` when it starts (/api/quality, DR-155), so a page service whose volumes
are overridden without `../quality` cannot start at all. The push sender's tests overrode them so, and their
page came up unhealthy (No module named 'quality'). Read as text, every tracked compose file. No Docker."""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WEB = "/src/web:ro"
QUALITY = "../quality:/src/quality:ro"


def _compose_files() -> list[Path]:
    listed = subprocess.run(["git", "ls-files", "*.yaml", "*.yml"], cwd=REPO, capture_output=True, text=True,
                            check=True).stdout.split()
    return [REPO / name for name in listed]


def test_every_compose_file_that_mounts_the_pages_code_mounts_model_quality_too():
    mounting = [p for p in _compose_files() if WEB in p.read_text(encoding="utf-8")]
    assert mounting, "no compose file mounts the page's code: the test reads nothing"
    missing = [p.relative_to(REPO).as_posix() for p in mounting if QUALITY not in p.read_text(encoding="utf-8")]
    assert not missing, f"the page's code mounted without model quality's (the page cannot start): {missing}"
