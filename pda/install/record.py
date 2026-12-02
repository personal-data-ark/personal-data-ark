"""The install record and the tie: how the engine knows an `ark-demo` is its own (docs/designs/install.md, section 5.5;
DR-178).

The installer runs the Ark in a compose project of its own, `ark-demo` (an Ark of the user's own runs in `ark`, or in
the `pda` it was made in before DR-311), and still never assumes an `ark-demo` is its own: it proves it. Before compose creates anything, the first `start`
writes `build/install/project.json` (locked to the user): the project, this clone's folder, an install id and
the time; after the start, each of the project's volumes with the creation time Docker reports, and the pulled images
(by their digest reference) that were not on this computer before a start and were after it (`images`: what
`remove --everything` may take, DR-279), and the folders a start made that were not there before it (`made`: the
page's default mount, `build/model-quality`, which `remove --everything` removes only then, DR-292). `ark-demo` is this
install's only when all of these hold:

- the record exists and names `ark-demo` and this clone's folder;
- `docker compose ls --all` lists `ark-demo` with every compose file under this clone's `deploy/` (or under
  `assistant/tests/` for the stand-in's file), or lists no `ark-demo` at all;
- every volume labelled `com.docker.compose.project=ark-demo` is in the record with the same creation time.

After `reset` (Part 9.3, DR-278) the record is gone and the two volumes it keeps (the model's download and the Funnel
node's identity) are named in `build/install/kept.json` in the record's place, with their creation times (and the
record's pulled images and the folders it made, which the next first start takes back with them): an `ark-demo`
that compose does not list and whose every labelled volume is in kept.json, for this clone, with the same creation
time, is this install's, and the next first start takes those volumes into its new record (`taken_back`).

Anything else is not this install's, and "cannot tell" (no Docker to ask, an answer that does not parse) is a
refusal (DR-129). `ark-test` is refused by name. Reading the tie makes three kinds of Docker call alone:
`compose ls`, `volume ls` and `volume inspect`.

Docker is `docker`; the tests' stand-in (PDA_INSTALL_DOCKER) only when a test also sets PDA_INSTALL_TEST=1, as
pda.upgrade's. Standard library alone.
"""

from __future__ import annotations

import datetime
import json
import os
import secrets
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

FORMAT = "personal-data-ark/install-record/1"
KEPT_FORMAT = "personal-data-ark/install-kept/1"
PROJECT = "ark-demo"
# The project the installer made its demo in before the rename (DR-311, DR-361): an install record or kept.json that
# names it, for this clone, is an old demo, which the removals still take whole and `start` never runs beside a new
# one. Known for one release.
OLD_PROJECT = "pda"
LABEL = "com.docker.compose.project"
# The compose files a start line may name, relative to the clone: only these may hold the installer's `ark-demo`.
FILE_FOLDERS = ("deploy", "assistant/tests")


class Unknown(Exception):
    """Docker's view cannot be read: the tie cannot be told (DR-129)."""


def docker_command() -> list[str]:
    if os.environ.get("PDA_INSTALL_TEST") == "1" and os.environ.get("PDA_INSTALL_DOCKER"):
        return shlex.split(os.environ["PDA_INSTALL_DOCKER"])
    return ["docker"]


def docker(*args: str, timeout: float = 60, cwd: Path | None = None, env: dict | None = None,
           check: bool = True) -> subprocess.CompletedProcess:
    """One Docker call, never reading stdin; Unknown when it cannot run, or (with `check`) fails."""
    try:
        done = subprocess.run([*docker_command(), *args], capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, cwd=cwd, env=env, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as exc:
        raise Unknown(f"docker {args[0] if args else ''} could not run ({type(exc).__name__})") from None
    if check and done.returncode != 0:
        said = (done.stderr or done.stdout or "").strip().splitlines()
        raise Unknown(f"docker {' '.join(args[:2])} failed ({said[-1][:200] if said else done.returncode})")
    return done


def _json_lines(text: str) -> list:
    """Docker's `--format json`: one JSON array, or one object per line."""
    text = text.strip()
    if not text:
        return []
    try:
        if text.startswith("["):
            return json.loads(text)
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    except json.JSONDecodeError:
        raise Unknown("Docker's answer did not parse") from None


@dataclass
class Record:
    project: str
    folder: str
    install_id: str
    first_start: str
    last_start: str
    volumes: dict[str, str] = field(default_factory=dict)
    images: list[str] = field(default_factory=list)      # the pulled images the install pulled, by digest reference
    made: list[str] = field(default_factory=list)        # the folders a start made (relative, with /), DR-292

    def as_json(self) -> str:
        return json.dumps({"format": FORMAT, "project": self.project, "folder": self.folder,
                           "install_id": self.install_id, "first_start": self.first_start,
                           "last_start": self.last_start, "volumes": dict(sorted(self.volumes.items())),
                           "images": sorted(set(self.images)), "made": sorted(set(self.made))}, indent=2) + "\n"


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def _images(data: dict, key: str = "images") -> list[str]:
    """The `images` (or `made`) list of a record or kept.json: absent in one written before it was kept (an empty
    list)."""
    images = data.get(key) or []
    if not (isinstance(images, list) and all(isinstance(i, str) for i in images)):
        raise ValueError
    return list(images)


def path_of(root: Path) -> Path:
    return Path(root) / "build" / "install" / "project.json"


def read(root: Path) -> Record | None:
    """The record, or None when there is none; Unknown when one is there and cannot be read."""
    path = path_of(root)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("format") != FORMAT:
            raise ValueError
        volumes = data.get("volumes") or {}
        if not (isinstance(volumes, dict) and all(isinstance(k, str) and isinstance(v, str)
                                                  for k, v in volumes.items())):
            raise ValueError
        return Record(str(data["project"]), str(data["folder"]), str(data["install_id"]), str(data["first_start"]),
                      str(data["last_start"]), volumes, _images(data), _images(data, "made"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise Unknown("build/install/project.json cannot be read") from None


def kept_path(root: Path) -> Path:
    return Path(root) / "build" / "install" / "kept.json"


@dataclass
class Kept:
    """The volumes a `reset` kept, in the record's place (DR-278): the project, this clone's folder, each volume's
    creation time; and the record's pulled images (`Record.images`) and the folders it made (`Record.made`), which a
    reset keeps too."""
    project: str
    folder: str
    volumes: dict[str, str]
    images: list[str] = field(default_factory=list)
    made: list[str] = field(default_factory=list)

    def as_json(self) -> str:
        return json.dumps({"format": KEPT_FORMAT, "project": self.project, "folder": self.folder,
                           "volumes": dict(sorted(self.volumes.items())), "images": sorted(set(self.images)),
                           "made": sorted(set(self.made))}, indent=2) + "\n"


def read_kept(root: Path) -> Kept | None:
    """kept.json, or None when there is none; Unknown when one is there and cannot be read."""
    path = kept_path(root)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        volumes = data.get("volumes") or {}
        if data.get("format") != KEPT_FORMAT or not (isinstance(volumes, dict) and all(
                isinstance(k, str) and isinstance(v, str) for k, v in volumes.items())):
            raise ValueError
        return Kept(str(data["project"]), str(data["folder"]), volumes, _images(data), _images(data, "made"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise Unknown("build/install/kept.json cannot be read") from None


def write_kept(root: Path, kept: Kept) -> None:
    """kept.json, locked to the user as the record is: it is what the tie trusts after a reset."""
    from pda import secret_files

    path = kept_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    secret_files.write(path, kept.as_json(), own_folder=False, encoding="utf-8")


def project_of(root: Path) -> str:
    """The project this clone's install record (or, after a reset, kept.json) names when it is the old one
    (`OLD_PROJECT`, for this clone's folder), else `PROJECT`. A record that cannot be read is `PROJECT`: the tie
    then says it cannot tell."""
    try:
        rec = read(root)
        named = rec if rec is not None else read_kept(root)
    except Unknown:
        return PROJECT
    if named is not None and named.project == OLD_PROJECT and _same(named.folder, root):
        return OLD_PROJECT
    return PROJECT


def renamed(root: Path) -> bool:
    """Whether this clone's demo was installed under the old name (`project_of`)."""
    return project_of(root) == OLD_PROJECT


def _kept_ties(kept: Kept | None, root: Path, project: str, found: View) -> bool:
    """Whether what Docker shows of `project` is exactly volumes a reset kept for this clone: compose lists nothing,
    and every labelled volume is in kept.json with the same creation time."""
    return (kept is not None and not found.listed and bool(found.volumes) and kept.project == project
            and _same(kept.folder, root)
            and all(kept.volumes.get(name) == created for name, created in found.volumes.items()))


def taken_back(root: Path, found: View | None, project: str = PROJECT) -> dict[str, str]:
    """The volumes kept.json names that Docker still shows with the same creation time: what the next first start
    takes into its new record (DR-278). Unknown when kept.json cannot be read."""
    kept = read_kept(root)
    if kept is None or found is None or kept.project != project or not _same(kept.folder, root):
        return {}
    return {name: created for name, created in found.volumes.items() if kept.volumes.get(name) == created}


def taken_back_images(root: Path, project: str = PROJECT) -> list[str]:
    """The pulled images kept.json carries for this clone and project: what the next first start takes into its new
    record with the volumes (DR-279). Unknown when kept.json cannot be read."""
    kept = read_kept(root)
    if kept is None or kept.project != project or not _same(kept.folder, root):
        return []
    return list(kept.images)


def taken_back_made(root: Path, project: str = PROJECT) -> list[str]:
    """The folders kept.json says a start of this clone made: the next first start takes them into its new record
    with the volumes (DR-292). Unknown when kept.json cannot be read."""
    kept = read_kept(root)
    if kept is None or kept.project != project or not _same(kept.folder, root):
        return []
    return list(kept.made)


def write(root: Path, record: Record) -> None:
    """The record, locked to the user (pda.secret_files.write): it holds no secret, but it is what the tie
    trusts."""
    from pda import secret_files

    path = path_of(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    secret_files.write(path, record.as_json(), own_folder=False, encoding="utf-8")


def new(root: Path, project: str = PROJECT) -> Record:
    now = _now()
    return Record(project, str(Path(root).resolve()), secrets.token_hex(16), now, now, {})


@dataclass
class View:
    """Docker's view of the project: its compose entry (or None) and its labelled volumes' creation times."""
    listed: dict | None
    volumes: dict[str, str]

    @property
    def running(self) -> bool:
        return bool(self.listed) and "running" in str(self.listed.get("Status", "")).lower()

    @property
    def exists(self) -> bool:
        return bool(self.listed) or bool(self.volumes)


def view(project: str = PROJECT) -> View:
    """`compose ls --all`, `volume ls` by the project's label, and `volume inspect` of those: reads alone."""
    listed = [p for p in _json_lines(docker("compose", "ls", "--all", "--format", "json").stdout)
              if isinstance(p, dict) and p.get("Name") == project]
    names = [v.get("Name") for v in _json_lines(docker("volume", "ls", "--filter", f"label={LABEL}={project}",
                                                       "--format", "json").stdout) if isinstance(v, dict)]
    names = [n for n in names if isinstance(n, str) and n]
    volumes: dict[str, str] = {}
    if names:
        for v in _json_lines(docker("volume", "inspect", *names).stdout):
            if not isinstance(v, dict) or not isinstance(v.get("Name"), str):
                raise Unknown("Docker's volume answer did not parse")
            if (v.get("Labels") or {}).get(LABEL) != project:
                continue
            volumes[v["Name"]] = str(v.get("CreatedAt", ""))
    return View(listed[0] if listed else None, volumes)


def _config_files(listed: dict) -> list[str]:
    return [f.strip() for f in str(listed.get("ConfigFiles") or "").split(",") if f.strip()]


def _ours_file(path: str, root: Path) -> bool:
    try:
        found = Path(path).resolve()
    except (OSError, ValueError):
        return False
    return any(found.parent == (Path(root) / folder).resolve() for folder in FILE_FOLDERS)


def tie(root: Path, project: str = PROJECT, test_project: str = "ark-test",
        seen: View | None = None) -> tuple[bool, str, View | None]:
    """(this install's, why, Docker's view). Never raises: "cannot tell" is (False, why, None) with why starting
    "cannot tell"."""
    if project == test_project or project in ("ark-test", "pda-test"):
        return False, "the tests' project", None
    try:
        rec = read(root)
        found = seen or view(project)
        kept = read_kept(root) if rec is None else None
    except Unknown as exc:
        return False, f"cannot tell: {exc}", None
    if not found.exists:
        if rec is None:
            return True, "nothing of it exists yet: the first start makes it and its record", found
        if rec.project != project or not _same(rec.folder, root):
            return False, "the install record was not made by this clone for this project", found
        return True, "this install's record, and nothing of it is running or kept", found
    if rec is None and _kept_ties(kept, root, project, found):
        return True, "the volumes a reset kept for this clone, and nothing else: the first start takes them", found
    if rec is None:
        what = []
        if found.listed:
            what.append("containers")
        if found.volumes:
            what.append(f"{len(found.volumes)} volume(s)")
        return False, f"it holds {' and '.join(what)} and no install record ties it to this clone's install", found
    if rec.project != project or not _same(rec.folder, root):
        return False, "the install record was not made by this clone for this project", found
    if found.listed:
        files = _config_files(found.listed)
        if not files or not all(_ours_file(f, root) for f in files):
            return False, "compose lists it from compose files outside this clone's deploy/", found
    for name, created in found.volumes.items():
        if name not in rec.volumes:
            return False, f"the volume {name} is not in the install record", found
        if rec.volumes[name] != created:
            return False, f"the volume {name} was made again since the install recorded it", found
    return True, "this install's: its record, its compose files and its volumes agree", found


def _same(folder: str, root: Path) -> bool:
    try:
        return Path(folder).resolve() == Path(root).resolve()
    except (OSError, ValueError):
        return False
