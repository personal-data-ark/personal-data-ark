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
API. `--python X.Y` keeps only the files that Python can install (the source, and wheels for that
CPython or for any Python 3), not those for other versions. Standard library alone. See
deploy/README.md, "The images' packages".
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
BASE = "python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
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


def usable(filename: str, packagetype: str, python: str | None) -> bool:
    """Whether CPython `python` (X.Y) can install this file: its source, a wheel built for that CPython
    (or the stable ABI of an earlier one), or a pure Python 3 wheel. Every file when `python` is None."""
    if python is None or packagetype == "sdist":
        return True
    if not filename.endswith(".whl"):
        return False
    major, minor = python.split(".")
    parts = filename[:-4].split("-")
    if len(parts) < 5:
        return False
    pys, abis = parts[-3].split("."), parts[-2].split(".")
    exact = f"cp{major}{minor}"
    if exact in pys and exact in abis:
        return True
    if "abi3" in abis and any(t.startswith(f"cp{major}") and t[2 + len(major):].isdigit()
                              and int(t[2 + len(major):]) <= int(minor) for t in pys):
        return True
    return "none" in abis and any(t in (f"py{major}", f"py{major}{minor}") for t in pys)


def hashes(name: str, version: str, python: str | None = None) -> list[str]:
    """The SHA-256 of every file PyPI holds for this version (with `python`, those that Python can install)."""
    request = urllib.request.Request(f"https://pypi.org/pypi/{name}/{version}/json",
                                     headers={"User-Agent": "pda-lock/1", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as resp:  # nosec B310  # a fixed https://pypi.org address
        data = json.load(resp)
    found = sorted({u["digests"]["sha256"] for u in data.get("urls", []) if u.get("digests", {}).get("sha256")
                    and usable(u.get("filename", ""), u.get("packagetype", ""), python)})
    if not found:
        raise SystemExit(f"lock: PyPI holds no file for {name}=={version}")
    return found


def render(source: Path, packages: list[tuple[str, str]], python: str | None = None) -> str:
    lines = [f"# The hash-pinned lock of {source.as_posix()} for the images (scripts/lock_requirements.py;",
             "# deploy/README.md, \"The images' packages\"). Installed with --require-hashes. Do not edit by hand.", ""]
    for name, version in packages:
        each = hashes(name, version, python)
        lines.append(f"{name}=={version} \\")
        lines += [f"    --hash=sha256:{h}" + (" \\" if i < len(each) - 1 else "") for i, h in enumerate(each)]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python scripts/lock_requirements.py", description=__doc__.split("\n")[0])
    parser.add_argument("requirements", type=Path)
    parser.add_argument("lock", type=Path)
    parser.add_argument("--freeze", type=Path, help="a `pip freeze` of an image already built, instead of resolving")
    parser.add_argument("--python", help="X.Y: only the files that CPython can install (the images': 3.12)")
    args = parser.parse_args(argv)
    if args.python and not re.fullmatch(r"3\.\d{1,2}", args.python):
        parser.error("--python X.Y, a Python 3 version")
    packages = pins(args.freeze.read_text(encoding="utf-8")) if args.freeze else resolved(args.requirements)
    wanted = pins(args.requirements.read_text(encoding="utf-8"))
    have = {n.lower().replace("_", "-"): v for n, v in packages}
    for name, version in wanted:
        if have.get(name.lower().replace("_", "-").split("[")[0]) != version:
            raise SystemExit(f"lock: {name}=={version} is not what was resolved")
    args.lock.write_text(render(args.requirements, packages, args.python), encoding="utf-8", newline="\n")
    print(f"lock: {len(packages)} packages written to {args.lock.as_posix()}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
