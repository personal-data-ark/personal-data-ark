"""The demo page's build in Docker, for a machine without Node.js (DR-389).

The page's server always runs in Docker (deploy/compose.yaml's `page`); only its build, `npm ci` and `npm run build`
in web/app, ran on this machine, and without Node.js the page was not built at all: a first-time user met a server
that said how to build it. Docker is there already (the install refuses without it), so with no `npm` here the same
two commands run once in a throwaway Node.js container, and the built page lands where the host build puts it
(web/app/dist). Nothing else changes: the same page, at the same address.

The container (`docker run --rm`):
- the pinned Node.js image (IMAGE, by its digest, as every pulled image of the Ark's), in web/app/package.json's
  range; the first build downloads it (about 80 MB), and `remove --everything` takes it when the install pulled it
  (DR-279, `remove.images_of`);
- web/app mounted read-only at /src, and web/app/dist alone writable, at /out: the build runs in a copy in the
  container's own /tmp, so no node_modules of Linux's lands in the clone, and nothing else of the clone is seen;
- npm's scripts never run (`--ignore-scripts`, as the host build); no privilege is gained (`no-new-privileges`);
- as this user on Linux and macOS (their uid and gid, so the built files are the user's own, never root's), as the
  container's root under rootless Docker (which maps it to this user; any other uid there maps to a subuid that
  cannot write the user's folder), and as the image's `node` user on Windows, where Docker Desktop's mounts carry
  no owner;
- with this window's proxy settings when it has them (`--env NAME`, the value from the environment, never in the
  command line), so `npm ci` gets out where the host build would;
- on Docker's default network, for npm's registry: the same way out the host build takes, for the minute it runs;
- named (`ark-page-build-<random>`), so a build Docker does not finish in time is removed (`docker rm -f`) and
  never writes into dist after the start has gone on.

A build that fails is no refusal: the start goes on without the page, as it did without Node.js, and says why
(`start.page-not-built`); the demo scripts say so and go on.

`python -m pda.install.page_build` runs it for the demo scripts (scripts/demo.sh, scripts/demo.ps1); the installer's
`start` calls `build` itself."""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

from pda.install import record

# web/app/package.json's engines.node: ^22.22.2 || ^24.15.0 || >=26.0.0 (check.NODE). The index digest, every platform.
IMAGE = "node:24.24.0-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8"
TIMEOUT = 900                    # the host build's own (start.py): the first one downloads the image too
PROXY = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy")
# In the container: web/app copied to /tmp/app without its node_modules and dist, the build there, and its dist
# copied to /out (web/app/dist) after /out is emptied, as vite's own emptyOutDir would.
SCRIPT = ("set -e; mkdir /tmp/app; cd /src; "
          "for f in * .[!.]*; do case \"$f\" in node_modules|dist|'.[!.]*') ;; *) cp -R \"$f\" /tmp/app/ ;; esac; "
          "done; cd /tmp/app; npm ci --no-audit --no-fund --ignore-scripts; npm run build; "
          "find /out -mindepth 1 -delete; cp -R dist/. /out/")


def _mount(src: Path, dst: str, readonly: bool) -> str:
    """One `--mount` value: the source field quoted as CSV, so a comma or a quote in the clone's path is the path's."""
    field = '"' + f"src={src}".replace('"', '""') + '"'
    return f"type=bind,{field},dst={dst}" + (",readonly" if readonly else "")


def rootless(env: dict | None = None) -> bool:
    """Whether Docker runs rootless (`docker info`'s security options name it). Docker that cannot be asked: no."""
    try:
        done = record.docker("info", "--format", "{{json .SecurityOptions}}", env=env, check=False)
    except record.Unknown:
        return False
    return done.returncode == 0 and "rootless" in (done.stdout or "")


def user(env: dict | None = None) -> str:
    """Who the build runs as: the container's root under rootless Docker (it is this user there), this user on Linux
    and macOS (the built files are theirs), the image's `node` on Windows."""
    if not hasattr(os, "getuid"):
        return "node"
    if rootless(env):
        return "0:0"
    return f"{os.getuid()}:{os.getgid()}"


def argv(app: Path, env: dict | None = None, name: str = "ark-page-build") -> list[str]:
    """The `docker run` arguments of the build of web/app (`app`), without `docker` itself. A proxy setting of
    `env` (this window's when None) goes in by its name alone: its value never stands in the command line."""
    where = os.environ if env is None else env
    proxies = [a for n in PROXY if where.get(n) for a in ("--env", n)]
    return ["run", "--rm", "--name", name, "--pull", "missing", "--security-opt", "no-new-privileges",
            "--user", user(env), "--env", "HOME=/tmp", "--env", "npm_config_cache=/tmp/npm-cache",
            "--env", "npm_config_update_notifier=false", *proxies,
            "--mount", _mount(app, "/src", True), "--mount", _mount(app / "dist", "/out", False),
            "--workdir", "/tmp", "--entrypoint", "sh", IMAGE, "-c", SCRIPT]  # nosec B108  # the build container's own /tmp, not this machine's


def build(app: Path, env: dict | None = None) -> str | None:
    """Build the page of web/app (`app`) in Docker. None when built; else the last line Docker or npm said (or that
    Docker could not run). web/app/dist is made first, as this user: the mount's folder is never Docker's own."""
    try:
        (app / "dist").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return f"web/app/dist could not be made ({type(exc).__name__})"
    name = f"ark-page-build-{secrets.token_hex(4)}"
    try:
        done = record.docker(*argv(app, env, name), timeout=TIMEOUT, env=env, check=False)
    except record.Unknown as exc:
        try:                         # a build Docker did not finish in time never writes into dist afterwards
            record.docker("rm", "-f", name, env=env, check=False)
        except record.Unknown:
            pass
        return str(exc)
    if done.returncode == 0:
        return None
    said = (done.stderr or done.stdout or "").strip().splitlines()
    return said[-1][:200] if said else f"exit {done.returncode}"


def main(args: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pda.install.page_build",
                                     description="Build the demo page in Docker, for a machine without Node.js.")
    parser.add_argument("--root", default=".", help="the clone (default: this folder)")
    root = Path(parser.parse_args(args).root).resolve()
    print("page_build: Node.js was not found, so the page is built in Docker (the first time downloads Node.js's "
          "image, about 80 MB): a minute or two", flush=True)
    why = build(root / "web" / "app")
    if why is not None:
        print(f"page_build: the page's build in Docker failed: {why}", file=sys.stderr)
        print("page_build: the demo goes on without the page; its server says how to build it (Node.js, then "
              "npm ci and npm run build in web/app)", file=sys.stderr)
        return 1
    print("page_build: the page is built (web/app/dist)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
