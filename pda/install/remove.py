"""Stop, remove, reset: the engine's undo (docs/designs/install.md, section 5.9; Part 9.3, DR-276 to DR-280).

An install the engine made, it can take apart, in four levels, each printing what it will remove and what it keeps
before it does anything:

| Level | Removes | Keeps |
|---|---|---|
| `stop` | nothing: every container of `ark-demo` stopped (`compose ... --profile demo stop`) | everything; `start` brings it back |
| `remove` | the mock AI's sign-in (`demo.narrate`'s sign-out), the project's containers and networks (`down --remove-orphans`, with the line's `--profile demo`), the Ark's own built images at this clone's tag (`ark-*:<PDA_IMAGE_TAG>`) that no container outside the project uses | every volume, `settings.yaml`, the draft, the record, the secret, the pulled images |
| `reset` | what `remove` removes; the configuration the engine wrote (`settings.yaml` in the engine's form, `deploy/.env`, `deploy/services.local.yaml`, `build/install/`, the install record last); every volume of `ark-demo` but two | `ark-demo_ollama-models` and `ark-demo_connector-tailscale`, named in `build/install/kept.json` in the record's place (record.py), the secret, the pulled images, the clone |
| `remove --everything` | what `reset` removes, every volume of `ark-demo`, `secrets/connector_ts_authkey`, the page's mount when it is the default under `build/` and the install record says a start made it, and the pulled images the install record shows the install pulled (by their digest reference) that no container outside the project uses; after a `reset`, exactly what `build/install/kept.json` names (its two volumes, its pulled images, the mount when it says a start made it), without a start | the clone's folder; a pulled image that was here before the install; every `repo:tag` reference; `build/model-quality` when no start made it; anything outside Docker and the engine's own files |

**What it removes, and only that** (INS-29):
- `ark-demo` must be this install's (`start.tied`: the record, compose's files, every labelled volume); an `ark-demo` it did not
  make is refused whole, `ark-test` by name, and the settings must serve the made-up life (`check.settings_refusals`).
- Before a level removes a volume (`reset`, `--everything`) the gateway's health, read now, must say demo: a demo that
  is stopped or gone is `remove.needs-start`, any other answer `demo.health`; nothing is removed. After a `reset`
  (no record, `kept.json` for this clone, nothing listed), `--everything` removes the volumes kept.json names, of the
  two a reset keeps, without that health: neither holds the store (DR-294).
- Before a level removes the store's volume (`ark-demo_store-data`), the store's own-data mark (`pda.own_data`, DR-125) is
  read from the store itself, through its running container, as its init script reads it: set, and the level is
  refused (`demo.store-own`); not read, and it is refused too (`remove.mark-unread`): "cannot tell" is a refusal
  (DR-293).
- A volume is removed only when it is labelled for `ark-demo`, the record holds it with its creation time (the tie), and
  its name is `ark-demo_<volume>` for a volume the installer's compose files declare (read from the files themselves);
  any other is listed, left and named (`remove.left`).
- Every compose call that names the line passes the profiles the line's `up` passed (`start.compose_of`): a `stop`
  or `down` without `--profile demo` leaves `sources` and the made-up life's services running (DR-291).
- An image is removed only when the install record exists and no container outside `ark-demo` was made from it (`docker
  ps --all --filter ancestor=`); a pulled one only by its digest reference and only when the record shows the install
  pulled it (`Record.images`: absent before a start, present after it), never a `repo:tag` reference (DR-279).
- A file or folder only from the fixed list, inside the clone: a link, junction or any other reparse point on the way,
  or inside a folder to be removed, that leads out of the clone refuses the whole level (`remove.link-out`); a link
  inside is removed itself, never followed, on every Python (a junction is told by its reparse point, not by
  `os.path.isjunction`, which 3.10 and 3.11 lack).

**The yes** (DR-280): `--dry-run` lists what it would remove (`data.remove`, each step as it would run) and what it
keeps (`data.keep`), and changes nothing; the same steps, call for call, are what `--yes` runs. An agent runs a level
with `--agent ... --yes` once the user has seen that list and typed yes; with `--agent` and no `--yes` nothing is
removed (`remove.needs-yes`, exit 1). A person is asked in their own terminal (a console indeed, DR-270), `reset` and
`--everything` by typing `yes`; `--yes` is an agent's, and never stands for a person's answer. Without a terminal a
person is refused (`refused.yes-in-terminal`). After the yes and before the first step, the plan is made again from
the same reads (the tie, the health, the links): if it differs from the one the yes was given to, nothing is run
(`remove.changed`). A step that fails after another has run is not done (exit 1; `data.removed` the steps taken,
`data.failed` the one that failed), and a rerun picks up where it stopped (DR-230).

The Tailscale node, its tag and policy, the connector in an AI's settings and a Claude Code entry are the user's,
named (`remove.user-side`) and never touched. It never runs `tailscale`, `docker system prune` or `down -v`.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

from pda.lazy_yaml import yaml

from pda import settings
from pda.install import check, engine, page_build, record, start

LEVELS = ("stop", "remove", "reset", "everything")
NAMES = {"stop": "stop", "remove": "remove", "reset": "reset", "everything": "remove --everything"}
AGENT = "python -m ark.install --agent"
# Every compose file a start line of the installer may name: their volumes and images are the install's.
COMPOSE_FILES = (*start.BASE, start.ASSISTANT, start.STANDIN, start.PAGE_DEMO, start.CONNECTOR_DEV, start.FUNNEL)
# The two volumes `reset` keeps (the model's download, the Funnel node's identity), by their compose names.
KEPT_AT_RESET = ("ollama-models", "connector-tailscale")
DEFAULT_TAG = "0.1-dev"
HEADER = ("# Written by python -m ark.install", "# Written by python -m pda.install")   # and before DR-362
COPIES = "settings.yaml.before-*: the copies adopt and restore kept (yours to delete)"
KEEPS = {
    "stop": ("everything: python -m ark.install start brings it back",),
    "remove": ("every volume of ark-demo (the made-up life, the model's download, the Funnel node's identity)",
               "settings.yaml, deploy/.env, deploy/services.local.yaml, the draft and the install record",
               "secrets/connector_ts_authkey", "the images pulled from registries (postgres, python, ollama/ollama, "
               "tailscale/tailscale), which another project may share", COPIES),
    "reset": ("the volumes ark-demo_ollama-models (the model's download) and ark-demo_connector-tailscale (the Funnel node's "
              "identity), named in build/install/kept.json so the next first start takes them",
              "secrets/connector_ts_authkey", "the images pulled from registries", "this clone", COPIES),
    "everything": ("this clone's folder: the engine runs from it, and it is yours to delete",
                   "a pulled image that was on this computer before the install (the install record does not show "
                   "the install pulled it)",
                   "every image's repo:tag reference (postgres:17.11-alpine and the like): the install pulls by "
                   "digest, so a tag is a pull of your own",
                   "anything outside Docker and the engine's own files", COPIES),
}
_VAR = re.compile(r"\$\{(\w+)(?::?-([^}]*))?\}")


@dataclass
class Step:
    kind: str                  # "sign-out", "docker", "file", "folder", "kept"
    what: str
    argv: tuple = ()
    path: str = ""             # relative to the clone, with /

    def shown(self) -> dict:
        out = {"kind": self.kind, "what": self.what}
        if self.argv:
            out["run"] = "docker " + " ".join(self.argv)
        if self.path:
            out["path"] = self.path
        return out


@dataclass
class Plan:
    level: str
    steps: list = field(default_factory=list)
    left: list = field(default_factory=list)       # (what, why): seen, not the install's to remove
    kept: list = field(default_factory=list)       # (what, why): the install's, kept on purpose
    kept_volumes: dict = field(default_factory=dict)
    kept_images: list = field(default_factory=list)  # the record's pulled images, carried into kept.json by reset
    kept_made: list = field(default_factory=list)    # the folders the record says a start made, carried the same
    project: str = record.PROJECT                    # `pda` for a demo installed before the rename (DR-361)
    carried: dict = field(default_factory=dict)      # the old demo's model volume -> the new one it is copied into

    def same(self, other: Plan) -> bool:
        """Whether `other`, made again from the same reads, is this plan: the same steps, left, kept."""
        return ([s.shown() for s in self.steps], self.left, self.kept, self.kept_volumes, self.kept_images,
                self.kept_made, self.project, self.carried) == (
            [s.shown() for s in other.steps], other.left, other.kept, other.kept_volumes, other.kept_images,
            other.kept_made, other.project, other.carried)


# --- what the compose files declare ----------------------------------------------------------------------------------

def _compose(root: Path | None, name: str) -> dict:
    try:
        data = yaml.safe_load((Path(settings.REPO if root is None else root) / name).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def declared_volumes(root: Path | None = None, project: str = record.PROJECT) -> set[str]:
    """`<project>_<volume>` for each volume the installer's compose files declare without a name or external of its
    own (read from the files, this code's own: compose names such a volume so)."""
    out = set()
    for name in COMPOSE_FILES:
        for key, spec in (_compose(root, name).get("volumes") or {}).items():
            if isinstance(spec, dict) and (spec.get("name") or spec.get("external")):
                continue
            out.add(f"{project}_{key}")
    return out


def images_of(env: dict, root: Path | None = None) -> tuple[list[str], list[str]]:
    """The images the installer's compose files name, each `${VAR:-default}` read from deploy/.env's values (`env`)
    as compose reads it, and the page's build image (page_build.py): (the Ark's own built images, `ark-*`; the
    images pulled from registries)."""
    built, pulled = set(), set()
    for name in COMPOSE_FILES:
        for spec in (_compose(root, name).get("services") or {}).values():
            image = spec.get("image") if isinstance(spec, dict) else None
            if not isinstance(image, str):
                continue
            image = _VAR.sub(lambda m: env.get(m.group(1)) or (m.group(2) or ""), image)
            (built if image.startswith("ark-") else pulled).add(image)
    pulled.add(page_build.IMAGE)             # the page's build in Docker, without Node.js here (DR-389)
    return sorted(built), sorted(pulled)


def digest_ref(image: str) -> str | None:
    """A pulled image's digest reference, `repo@digest`, by which the install pulls it (compose's `repo:tag@digest`
    pulls by the digest alone); None for an image not pinned by digest, which the engine never removes. A `repo:tag`
    reference is never the install's: a local tag is most likely the user's own pull (DR-279)."""
    name, _, digest = image.partition("@")
    if not digest:
        return None
    repo = name.rsplit(":", 1)[0] if ":" in name.rsplit("/", 1)[-1] else name
    return f"{repo}@{digest}"


def pulled_refs(root: Path | None = None) -> list[str]:
    """The digest references of the images the installer's compose files pull: what a start records as pulled when
    it was absent before the start and present after it (start.py, `Record.images`)."""
    return sorted({ref for ref in map(digest_ref, images_of({}, root)[1]) if ref})


# --- links ---------------------------------------------------------------------------------------------------------

def _is_link(path: Path) -> bool:
    """A symbolic link, a junction, or any other reparse point (Windows), on every Python: the reparse point is read
    from `lstat` itself, as `os.path.isjunction` (3.12 on) is missing on 3.10 and 3.11 (install-9 review, H1)."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _target_out(path: Path, root: Path) -> bool:
    try:
        return not _within(path.resolve(), root)
    except (OSError, RuntimeError):
        return True


def leads_out(root: Path, path: Path) -> bool:
    """Whether `path`, or a folder between the clone and it, or anything inside it (a folder), is a link or junction
    that leads out of the clone."""
    root = Path(root)
    real = root.resolve()
    cur = path
    while cur != root and cur.parent != cur:
        if _is_link(cur) and _target_out(cur, real):
            return True
        cur = cur.parent
    if path.is_dir() and not _is_link(path):
        for folder, dirs, files in os.walk(path, followlinks=False):
            for name in [*dirs, *files]:
                each = Path(folder) / name
                if _is_link(each) and _target_out(each, real):
                    return True
            # never into a link or reparse point, wherever it leads (os.walk goes into a junction on 3.10 and 3.11)
            dirs[:] = [d for d in dirs if not _is_link(Path(folder) / d)]
    return False


def _remove_tree(path: Path) -> None:
    """A folder and what it holds, bottom up; a link or junction inside is removed itself, never followed."""
    if _is_link(path):
        _unlink(path)
        return
    with os.scandir(path) as entries:
        for entry in entries:
            each = Path(entry.path)
            if _is_link(each):
                _unlink(each)
            elif entry.is_dir(follow_symlinks=False):
                _remove_tree(each)
            else:
                each.unlink()
    path.rmdir()


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except (IsADirectoryError, PermissionError):
        os.rmdir(path)                  # a junction, or a link to a folder on Windows: the link alone


# --- the plan ------------------------------------------------------------------------------------------------------

STORE = "store-data"
STORE_VOLUME = f"{record.PROJECT}_{STORE}"
MODEL = "ollama-models"
# The model's carry-over (DR-361): copied with the Ollama image the old demo's start pulled, run with no network and
# `sh` for its entrypoint, the old volume mounted read-only.
COPY = "cp -a /from/. /to/"
# The store's own-data mark, read as store/initdb/20_roles.sh reads it (the database's own setting, never a
# session's; PGOPTIONS unset so a session cannot hide it): `t` or `f`, a read alone (DR-293).
MARK_READ = ('unset PGOPTIONS; psql -v ON_ERROR_STOP=1 -qtA -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select exists '
             '(select from pg_db_role_setting s join pg_database d on d.oid = s.setdatabase where d.datname = '
             "current_database() and s.setrole = 0 and 'pda.own_data=on' = any(s.setconfig))\"")


def store_mark(clone: engine.Clone, files: list[str], env: dict, project: str = record.PROJECT) -> str:
    """The store's own-data mark (`pda.own_data`, DR-125) read from the store itself, through its running container
    (`compose ... exec -T store`): "on", "off", or why it could not be read."""
    try:
        done = record.docker(*start.compose_of(files, project), "exec", "-T", "store", "sh", "-c", MARK_READ,
                             cwd=clone.root, env=env, check=False, timeout=60)
    except record.Unknown as exc:
        return f"Docker did not answer ({exc})"
    said = (done.stdout or "").strip().splitlines()
    if done.returncode != 0:
        return f"the store did not answer (exit {done.returncode})"
    if not said or said[-1].strip() not in ("t", "f"):
        return "the store's answer was not the mark's"
    return "on" if said[-1].strip() == "t" else "off"


def _demo_now(clone: engine.Clone, seen: record.View | None, files: list[str], env: dict, level: str,
              project: str = record.PROJECT) -> None:
    """Before any volume is removed: the gateway's health, read now, says demo (section 5.9)."""
    if seen is None or not seen.running:
        raise engine.Refusal("remove.needs-start", level=NAMES[level],
                             why=f"compose lists no running {project}" if seen is None or not seen.listed
                             else f"compose lists {project}, not running")
    mode = start.health(clone, start.Line(files, [], project=project), env)
    if mode != "demo":
        raise engine.Refusal("demo.health", project=project, mode=mode, done="nothing was removed")


def _file(clone: engine.Clone, p: Plan, rel: str, what: str, folder: bool = False) -> None:
    path = clone.root / rel
    if not os.path.lexists(path):
        return
    if leads_out(clone.root, path):
        raise engine.Refusal("remove.link-out", path=rel)
    p.steps.append(Step("folder" if folder and path.is_dir() and not _is_link(path) else "file", what, path=rel))


def image_id(clone: engine.Clone, ref: str, env: dict | None) -> str | None:
    """The id Docker holds `ref` by (`image inspect`), or None when it holds no such reference."""
    done = record.docker("image", "inspect", "--format", "{{.Id}}", ref, cwd=clone.root, env=env, check=False)
    said = (done.stdout or "").strip().splitlines()
    return said[-1].strip() if done.returncode == 0 and said else None


def _images(clone: engine.Clone, p: Plan, wanted: list[tuple[str, str | None]], env: dict) -> None:
    """Each (reference, why it is kept or None): a reference Docker holds is removed when no container outside the
    project was made from it and nothing keeps it; one Docker does not hold is passed over."""
    for ref, keep in wanted:
        found = image_id(clone, ref, env)
        if found is None:
            continue
        if keep:
            p.kept.append((f"the image {ref}", keep))
            continue
        listed = record.docker("ps", "--all", "--filter", f"ancestor={found}", "--format", "json",
                               cwd=clone.root, env=env)
        users = [c for c in record._json_lines(listed.stdout) if isinstance(c, dict)
                 and f"{record.LABEL}={p.project}" not in str(c.get("Labels") or "").split(",")]
        if users:
            p.kept.append((f"the image {ref}", "a container outside the demo's project was made from it"))
            continue
        p.steps.append(Step("docker", f"the image {ref}", ("image", "rm", ref)))


def plan(level: str, clone: engine.Clone, draft: engine.Draft, current: engine.SettingsFile) -> Plan:
    """Every step the level would take, in order, from reads alone (the tie, the health, `image inspect`, `ps
    --filter ancestor`, `volume inspect`); Refusal when it may not take any."""
    from pda.install import manifest

    seen, _ = start.tied(clone, old_ok=True)      # a demo installed as pda is taken as it was made (DR-361)
    project = record.project_of(clone.root)
    old = project == record.OLD_PROJECT
    chosen = engine.values(draft.answers, check.facts_cached() if draft.answers else manifest.Facts())
    env = start.compose_env(current.loaded, chosen)
    files = start.listed_files(seen)
    listed = bool(seen is not None and seen.listed)
    p = Plan(level, project=project)
    if level == "stop":
        if listed:
            p.steps.append(Step("docker", f"every container of {project} stopped",
                                (*start.compose_of(files, project), "stop")))
        return p
    volumes = level in ("reset", "everything")
    rec = record.read(clone.root)
    kept = record.read_kept(clone.root) if rec is None else None
    # after a reset: kept.json alone, nothing listed; --everything takes what it names without a start (DR-294)
    after_reset = level == "everything" and rec is None and kept is not None and not listed
    if volumes and not after_reset and not (old and not listed):
        # an old demo whose containers are gone: its store's volume is left to the user (`_volumes`)
        _demo_now(clone, seen, files, env, level, project)
    if (clone.install / "mock-ai").is_dir():
        if leads_out(clone.root, clone.install / "mock-ai"):
            raise engine.Refusal("remove.link-out", path="build/install/mock-ai")
        p.steps.append(Step("sign-out", "the mock AI's sign-in (python -m demo.narrate --sign-out)"))
    if listed:
        p.steps.append(Step("docker", f"the containers and networks of {project} (its volumes kept by this step)",
                            (*start.compose_of(files, project), "down", "--remove-orphans")))
    if volumes:
        _volumes(clone, p, seen, files, env, level, listed)
    if after_reset:
        # the pulled images the reset carried in kept.json for this clone: still the install's (DR-279, DR-294)
        carried = "carried for the new install with the model's download (build/install/kept.json)"
        _images(clone, p, [(ref, carried if p.carried else None)
                           for ref in sorted(record.taken_back_images(clone.root, project))], env)
    if rec is not None:
        # no install record, no image of the installer's: a clone that never started made none (install-9 review, L2)
        p.kept_images = list(rec.images)
        p.kept_made = list(rec.made)
        tag_env = engine._env_values(clone.text(clone.env))
        built, pulled = images_of({"PDA_IMAGE_TAG": tag_env.get("PDA_IMAGE_TAG") or DEFAULT_TAG})
        if old:
            built = [record.OLD_PROJECT + b[len("ark"):] for b in built]       # its images were named pda-*
        wanted: list[tuple[str, str | None]] = [(b, None) for b in built]
        if level == "everything":
            for ref in sorted({r for r in map(digest_ref, pulled) if r}):
                if ref not in rec.images:
                    keep = ("it was on this computer before the install: the install record does not show the "
                            "install pulled it")
                elif p.carried:
                    keep = "carried for the new install with the model's download (build/install/kept.json)"
                else:
                    keep = None
                wanted.append((ref, keep))
        _images(clone, p, wanted, env)
    if volumes:
        _files(clone, p, current, level)
    if p.carried:
        _carry(clone, p, env, rec)
    return p


def _ollama(clone: engine.Clone, env: dict) -> str | None:
    """The Ollama image the installer's compose files pull, by its digest reference, when Docker holds it."""
    image = next((i for i in images_of({})[1] if i.split("/")[-1].startswith("ollama")), None)
    ref = digest_ref(image) if image else None
    return ref if ref is not None and image_id(clone, ref, env) is not None else None


def _carry(clone: engine.Clone, p: Plan, env: dict, rec: record.Record | None) -> None:
    """The old demo's model volume copied into the new project's before the old one is removed, and named in
    kept.json for the new project, so the next first start takes it as it takes a reset's (DR-361): the model is not
    downloaded again, nor the pulled images. Without the Ollama image here, nothing is carried: the start downloads
    the model as a first start does."""
    ref = _ollama(clone, env)
    (old, new), = p.carried.items()
    labels = (f"{record.LABEL}={record.PROJECT}", f"com.docker.compose.volume={MODEL}")
    create = ("volume", "create", *[x for label in labels for x in ("--label", label)], new)
    copy = ("run", "--rm", "--network", "none", "--entrypoint", "sh", "-v", f"{old}:/from:ro", "-v", f"{new}:/to",
            ref, "-c", COPY)
    # after the containers are down, before the old volumes go
    at = next((i for i, s in enumerate(p.steps) if s.argv[:2] == ("volume", "rm")), len(p.steps))
    p.steps[at:at] = [Step("docker", f"the volume {new}, made for the model's download", create),
                      Step("docker", f"the model's download copied from {old} into {new}", copy)]
    p.steps.append(Step("carried", f"build/install/kept.json, naming {new} and the pulled images for the next "
                                   "first start", path="build/install/kept.json"))
    p.kept_images = list(rec.images) if rec is not None else list(record.taken_back_images(clone.root, p.project))



def _volumes(clone: engine.Clone, p: Plan, seen: record.View, files: list[str], env: dict, level: str,
             listed: bool = True) -> None:
    rec = record.read(clone.root)
    kept = record.read_kept(clone.root) if rec is None else None
    held = rec.volumes if rec is not None else (kept.volumes if kept is not None else {})
    project = p.project
    declared = declared_volumes(project=project)
    at_reset = {f"{project}_{v}" for v in KEPT_AT_RESET}
    gone = []
    for name, created in sorted(seen.volumes.items()):
        if name not in declared:
            p.left.append((f"the volume {name}", "the demo's compose files declare no volume of that name"))
        elif held.get(name) != created:
            p.left.append((f"the volume {name}", "the install record does not hold it with its creation time"))
        elif rec is None and name not in at_reset:
            p.left.append((f"the volume {name}", "kept.json may name only the two volumes a reset keeps"))
        elif level == "reset" and name in at_reset:
            p.kept_volumes[name] = created
        else:
            gone.append(name)
    for name in sorted(set(held) - set(seen.volumes)):
        done = record.docker("volume", "inspect", name, cwd=clone.root, env=env, check=False)
        if done.returncode == 0 and record._json_lines(done.stdout):
            p.left.append((f"the volume {name}", f"it is not labelled for {project} now: another project's, or made "
                                                 "again"))
    store = f"{project}_{STORE}"
    if store in gone and project == record.OLD_PROJECT and not listed:
        gone.remove(store)
        p.left.append((f"the volume {store}", "the old demo's containers are gone, so its store's own-data mark "
                                               f"cannot be read: yours to remove by hand (docker volume rm {store}) "
                                               "once you know it holds nothing of yours"))
    if store in gone:
        # the store's volume only when the store itself says it holds no data of the user's (DR-293)
        mark = store_mark(clone, files, env, project)
        if mark == "on":
            raise engine.Refusal("demo.store-own", where="pda.own_data, set in the store's own database")
        if mark != "off":
            raise engine.Refusal("remove.mark-unread", level=NAMES[level], why=mark)
    model = f"{project}_{MODEL}"
    if level == "everything" and project == record.OLD_PROJECT and model in gone:
        new = f"{record.PROJECT}_{MODEL}"
        done = record.docker("volume", "inspect", new, cwd=clone.root, env=env, check=False)
        if done.returncode == 0 and record._json_lines(done.stdout):
            p.left.append((f"the volume {new}", "it is here already, so the model's download is not carried into it"))
        elif _ollama(clone, env) is None:
            p.kept.append(("the model's download", "not carried: the Ollama image is not here to copy it with, so "
                                                   "the next start downloads it again"))
        else:
            p.carried[model] = new
    if gone:
        p.steps.append(Step("docker", f"the volumes {', '.join(gone)}", ("volume", "rm", *gone)))


def _files(clone: engine.Clone, p: Plan, current: engine.SettingsFile, level: str) -> None:
    text = None
    try:
        text = clone.text(clone.settings)
    except engine.Refusal:
        pass
    if text is not None or clone.settings.exists():
        if text is not None and text.startswith(HEADER) and not current.hand_edit:
            _file(clone, p, "settings.yaml", "settings.yaml, in the engine's form")
        else:
            p.left.append(("settings.yaml", "it is not the engine's form (a hand edit, or not written by the engine): "
                                            "yours"))
    _file(clone, p, "deploy/.env", "deploy/.env")
    _file(clone, p, f"deploy/{clone.services.name}", f"deploy/{clone.services.name}")
    if level == "everything":
        for name in ("connector_ts_authkey", "connector_ts_authkey.new"):
            _file(clone, p, f"secrets/{name}", f"secrets/{name}, the Funnel node's auth key")
        if start.default_mount(clone):
            # only when a start of this install made it: a developer's clone keeps its cards and reports (DR-292)
            rec = record.read(clone.root)
            kept = record.read_kept(clone.root) if rec is None else None
            made = rec.made if rec is not None else record.taken_back_made(clone.root) if kept is not None else []
            if start.MOUNT in made:
                _file(clone, p, start.MOUNT, f"{start.MOUNT}, the page's mount (its default), which a start made",
                      folder=True)
            elif os.path.lexists(clone.root / start.MOUNT):
                p.kept.append((start.MOUNT, "the page's mount was here before the installer's first start (the "
                                            "install record does not say a start made it): the Model quality "
                                            "nights' cards and the red team's reports there are yours"))
    # the user's own values the draft says are given go with the draft (DR-290)
    _file(clone, p, f"secrets/{engine.PERSONAL_FILE}", f"secrets/{engine.PERSONAL_FILE}, your own values the answers "
                                                       "gave (the draft's)")
    if clone.install.is_dir():
        if leads_out(clone.root, clone.install):
            raise engine.Refusal("remove.link-out", path="build/install")
        for each in sorted(clone.install.iterdir(), key=lambda q: q.name):
            if each.name not in ("project.json", "kept.json"):
                _file(clone, p, f"build/install/{each.name}", f"build/install/{each.name}", folder=True)
    if p.kept_volumes:
        p.steps.append(Step("kept", "build/install/kept.json, naming the volumes kept for the next start",
                            path="build/install/kept.json"))
    else:
        # after a reset it is what ties ark-demo to this clone: last, so a rerun still picks up (DR-294)
        _file(clone, p, "build/install/kept.json", "build/install/kept.json, the volumes a reset kept (last)")
    _file(clone, p, "build/install/project.json", "the install record (last)")


# --- running it ----------------------------------------------------------------------------------------------------

def execute(p: Plan, clone: engine.Clone, env: dict, r) -> list[str]:
    """Each step in order; the steps taken, kept in `r.data["removed"]` as each completes. Refusal (exit 1, not done)
    when one fails, `r.data["failed"]` naming it (install-9 review, L4); an image Docker will not remove is left and
    said, and the rest goes on."""
    from demo import narrate

    taken: list[str] = r.data.setdefault("removed", [])
    for step in p.steps:
        r.data["failed"] = step.what            # until it is done: a Refusal below leaves it named
        done_so_far = f"done before it: {len(taken)} step(s); a rerun picks up where it stopped"
        try:
            if step.kind == "sign-out":
                found, _, _ = narrate.sign_out(clone)
                r.found += found
            elif step.kind == "docker":
                done = record.docker(*step.argv, cwd=clone.root, env=env, check=False, timeout=600)
                if done.returncode != 0:
                    said = (done.stderr or "").strip().splitlines()
                    why = said[-1][:200] if said else f"exit {done.returncode}"
                    if step.argv[:2] == ("image", "rm"):
                        r.add("remove.left", what=step.what, why=f"Docker did not remove it ({why})")
                        continue
                    raise engine.Refusal("remove.failed", exit=1, step=step.what, why=why, done=done_so_far)
            elif step.kind == "file":
                path = clone.root / step.path
                if _is_link(path):
                    _unlink(path)
                elif path.exists():
                    path.unlink()
            elif step.kind == "folder":
                path = clone.root / step.path
                if os.path.lexists(path):
                    _remove_tree(path)
            elif step.kind == "kept":
                record.write_kept(clone.root, record.Kept(p.project, str(Path(clone.root).resolve()),
                                                          dict(p.kept_volumes), list(p.kept_images),
                                                          list(p.kept_made)))
            elif step.kind == "carried":
                # the new project's model volume, with the creation time Docker gives it, for the next first start
                (new,) = p.carried.values()
                made = record.view(record.PROJECT).volumes
                if new not in made:
                    raise engine.Refusal("remove.failed", exit=1, step=step.what, why=f"{new} is not there",
                                         done=done_so_far)
                record.write_kept(clone.root, record.Kept(record.PROJECT, str(Path(clone.root).resolve()),
                                                          {new: made[new]}, list(p.kept_images), []))
        except record.Unknown as exc:
            raise engine.Refusal("remove.failed", exit=1, step=step.what, why=str(exc), done=done_so_far) from None
        except narrate.Held as exc:
            raise engine.Refusal("narrate.running", exit=1, step=exc.step) from None
        except OSError as exc:
            raise engine.Refusal("remove.failed", exit=1, step=step.what, why=type(exc).__name__,
                                 done=done_so_far) from None
        taken.append(step.what)
    r.data.pop("failed", None)
    return taken


def confirm(term, p: Plan, data: dict) -> bool:
    """A person's yes, in their own terminal: the lists, then `y` (stop, remove) or the word yes typed (reset,
    remove --everything)."""
    term.say(f"python -m ark.install {NAMES[p.level]} would remove:")
    for step in data["remove"]:
        term.say(f"- {step['what']}", indent="  ")
    term.say("It keeps:")
    for each in data["keep"]:
        term.say(f"- {each}", indent="  ")
    if p.level in ("stop", "remove"):
        return term.yes("Go ahead?", False)
    return term.ask("Type yes to remove these, anything else to stop: ").strip().lower() == "yes"


def again(level: str, clone: engine.Clone, p: Plan) -> tuple[engine.Draft, engine.SettingsFile]:
    """Just before the first step, as start asks the tie again before each destructive call (DR-188): the draft,
    the settings' refusals, the narration's lock and the plan read again (the tie, the health, the links, the
    images). Anything other than the plan the yes was given to runs nothing (`remove.changed`, install-9 review,
    L1)."""
    from demo import narrate

    name = NAMES[level]
    try:
        draft = engine.read_draft(clone)
        current, _ = check.settings_refusals(clone, draft)
        held = narrate.running(clone) if level != "stop" else None
        if held:
            raise engine.Refusal("narrate.running", step=held)
        now = plan(level, clone, draft, current)
    except engine.Refusal as exc:
        raise engine.Refusal("remove.changed", level=name, why=f"read again, it is refused: {exc.code}") from None
    except record.Unknown as exc:
        raise engine.Refusal("remove.changed", level=name, why=f"read again, it cannot be told: {exc}") from None
    if not p.same(now):
        raise engine.Refusal("remove.changed", level=name, why="read again, the list is not the one said yes to")
    return draft, current


def run(level: str, args, clone: engine.Clone, r) -> None:
    from demo import narrate
    from pda.install import wizard

    draft = engine.read_draft(clone)
    for old, said in draft.said:
        r.add("draft.migrated", old=old, said=said)
    current, _ = check.settings_refusals(clone, draft)       # the made-up life, the mark, the copy, ark-demo not ark-test
    held = narrate.running(clone) if level != "stop" else None
    if held:
        raise engine.Refusal("narrate.running", step=held)
    p = plan(level, clone, draft, current)
    name = NAMES[level]
    r.data = {"level": name, "remove": [s.shown() for s in p.steps], "keep": list(KEEPS[level]),
              "left": [{"what": w, "why": y} for w, y in p.left], "kept": [{"what": w, "why": y} for w, y in p.kept],
              "removed": []}
    for what, why in p.left:
        r.add("remove.left", what=what, why=why)
    for what, why in p.kept:
        r.add("remove.kept", what=what, why=why)
    if not p.steps:
        r.add("remove.nothing", level=name)
        return
    yes_run = f"{AGENT} {name} --yes"
    if args.dry_run:
        r.add("remove.dry-run", level=name, run=yes_run)
        return
    if args.agent:
        if not args.yes:
            r.add("remove.needs-yes", level=name, run=yes_run)
            r.exit = 1
            return
    else:
        if not check.interactive():
            raise engine.Refusal("refused.yes-in-terminal", command=f"ark.install {name}")
        term = wizard.Terminal(__import__("sys").stderr if args.json else None)
        try:
            yes = confirm(term, p, r.data)
        except wizard.Stopped:
            r.add("remove.stopped")
            r.exit = 1
            return
        if not yes:
            r.add("remove.declined", level=name)
            r.exit = 1
            return
    draft, current = again(level, clone, p)
    chosen = engine.values(draft.answers, check.facts_cached())
    taken = execute(p, clone, start.compose_env(current.loaded, chosen), r)
    r.add("remove.done", level=name, said=f"{len(taken)} step(s) taken" if level != "stop" else "every container "
          f"of {p.project} is stopped; python -m ark.install start brings it back")
    if level != "stop":
        r.add("remove.user-side")
    if level == "everything":
        r.add("remove.clone", folder=str(Path(clone.root).resolve()))
