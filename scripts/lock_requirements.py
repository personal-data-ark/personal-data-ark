#!/usr/bin/env python3
"""Writes a hash-pinned lock of an image's packages (the security review): every package the image
installs, pinned to its version, with the SHA-256 of every file PyPI holds for that version (wheels
for every platform and the source), so `pip install --require-hashes -r <lock>` installs exactly
those files whatever machine builds the image.

    python scripts/lock_requirements.py connector/requirements.txt connector/requirements.lock
    python scripts/lock_requirements.py requirements.txt requirements.lock

The versions are those pip chooses inside the images' own pinned Python image (a throwaway
container, `docker run --rm`, which reaches PyPI to resolve them), or, with `--freeze FILE`, the
lines of a `pip freeze` taken from an image already built. The hashes are read from PyPI's JSON
API. Standard library alone. See deploy/README.md, "The images' packages".
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

# The images' pinned base (deploy/*.Dockerfile's FROM line).
BASE = "python:3.12.16-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b"
PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;]+)$")
SKIP = {"pip", "setuptools", "wheel"}


def resolved(requirements: Path) -> list[tuple[str, str]]:
    """The packages pip installs for these requirements inside the images' base, as (name, version)."""
    found = subprocess.run(["docker", "run", "--rm", "-i", BASE, "sh", "-c",
                            "pip install -q --disable-pip-version-check -r /dev/stdin >&2 && pip freeze"],
                           input=requirements.read_text(encoding="utf-8"), capture_output=True, text=True, check=True)
    return pins(found.stdout)


def pins(text: str) -> list[tuple[str, str]]:
    out = []
    for line in text.splitlines():
        m = PIN.match(line.strip())
        if m and m.group(1).lower() not in SKIP:
            out.append((m.group(1), m.group(2)))
    return sorted(out, key=lambda p: p[0].lower())


def hashes(name: str, version: str) -> list[str]:
    """The SHA-256 of every file PyPI holds for this version."""
    request = urllib.request.Request(f"https://pypi.org/pypi/{name}/{version}/json",
                                     headers={"User-Agent": "pda-lock/1", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as resp:
        data = json.load(resp)
    found = sorted({u["digests"]["sha256"] for u in data.get("urls", []) if u.get("digests", {}).get("sha256")})
    if not found:
        raise SystemExit(f"lock: PyPI holds no file for {name}=={version}")
    return found


def render(source: Path, packages: list[tuple[str, str]]) -> str:
    lines = [f"# The hash-pinned lock of {source.as_posix()} for the images (scripts/lock_requirements.py;",
             "# deploy/README.md, \"The images' packages\"). Installed with --require-hashes. Do not edit by hand.", ""]
    for name, version in packages:
        each = hashes(name, version)
        lines.append(f"{name}=={version} \\")
        lines += [f"    --hash=sha256:{h}" + (" \\" if i < len(each) - 1 else "") for i, h in enumerate(each)]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python scripts/lock_requirements.py", description=__doc__.split("\n")[0])
    parser.add_argument("requirements", type=Path)
    parser.add_argument("lock", type=Path)
    parser.add_argument("--freeze", type=Path, help="a `pip freeze` of an image already built, instead of resolving")
    args = parser.parse_args(argv)
    packages = pins(args.freeze.read_text(encoding="utf-8")) if args.freeze else resolved(args.requirements)
    wanted = pins(args.requirements.read_text(encoding="utf-8"))
    have = {n.lower().replace("_", "-"): v for n, v in packages}
    for name, version in wanted:
        if have.get(name.lower().replace("_", "-").split("[")[0]) != version:
            raise SystemExit(f"lock: {name}=={version} is not what was resolved")
    args.lock.write_text(render(args.requirements, packages), encoding="utf-8", newline="\n")
    print(f"lock: {len(packages)} packages written to {args.lock.as_posix()}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
