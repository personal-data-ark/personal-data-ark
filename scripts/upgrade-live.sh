#!/bin/sh
# Move the live stack to a tag (DR-118, DR-125, DR-126): Linux, macOS, or Git Bash on Windows.
# scripts/upgrade-live.ps1 is the same for PowerShell. Run from the development checkout; it changes the
# release copy alone.
#
#   sh scripts/upgrade-live.sh v0.1.0 --prepare      the first move: make the release copy at the tag and
#                                                    stop (no build, migrate or restart); then move the live
#                                                    stack's private files into it (deploy/README.md)
#   sh scripts/upgrade-live.sh v0.2.0                fetch, check out the tag in the release copy (refusing
#                                                    a branch, a commit, a changed copy, or one without its
#                                                    settings.yaml and deploy/.env), build the page and the
#                                                    images, python -m store migrate, restart the live project
#                                                    from it and wait until it is healthy, print what changed;
#                                                    any failure puts the copy (and the old stack) back
#   sh scripts/upgrade-live.sh v0.2.0 --dry-run      say what it would do, run nothing
#   sh scripts/upgrade-live.sh v0.2.0 --release DIR  another release copy than the one recorded
#
# Every option: python -m pda.upgrade --help. deploy/README.md's "The live copy" says how to move a live
# stack that runs from a checkout onto its own copy, once.
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
python="$root/.venv/bin/python"
[ -x "$python" ] || python="$root/.venv/Scripts/python.exe"
[ -x "$python" ] || { echo "upgrade: no .venv in $root (sh scripts/demo.sh makes it)" >&2; exit 1; }
cd "$root"
exec "$python" -m pda.upgrade "$@"
