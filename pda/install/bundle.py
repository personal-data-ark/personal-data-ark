"""The support bundle: one `.txt` file with one JSON block, holding nothing private (docs/designs/install.md, section
5.7; Part 9.2, DR-274, DR-275).

`python -m ark.install doctor --bundle [--out FOLDER]` writes `build/install/ark-support-<UTC time>.txt` (or the
same name in FOLDER, which must exist): a few lines of plain text and one JSON block, for a user to read and then
attach to a GitHub issue or give their AI. It holds:

- **versions**: the commit, the manifest, the system and its release, Python, Docker, Compose, Desktop or Engine,
  Node, the GPU as `pda.gpu` reads it, and whether `origin` is the project's own address (yes or no, never the URL);
- **settings**: every key of `settings.example.yaml`, its value shown only when the key is on `BUNDLE_SHOWN` and the
  value is a plain one-line scalar (or a list of short names), every other key `default`, `changed` or `empty`; keys
  the example does not have are counted, never named;
- **the draft's install-only answers** (a value of the user's own said `given`);
- **whether the install record ties `ark-demo`** (yes or no, never its id or folder);
- **doctor's findings**, each a code, its level and its message with only the values `SAFE_VALUES` names (a service,
  a count, a kind, a file of the engine's...), every other value `<not shown>`;
- **recent errors** by service, kind and count, since the demo was last started, up to seven days back (the window
  named), and the refusal totals' counts;
- each container's state, health, restarts and image tag.

Every string has this clone's folder as `<clone>` and the home folder as `<home>`. It never holds a secret, a token, a
login, an address (mail, or an IP of this machine), a hostname the user chose, the tailnet's name, the `origin` URL,
a path under the home folder, a made-up record or a log line's text (INS-25).

**The privacy check, before it is written** (INS-26): the bundle is rendered in memory and `scripts/privacy_check.py`'s
`Checker` is run over it (loaded by its path, as `tests/conftest.py` loads it), with the user's private terms from
`read_names_file()` when `PDA_PRIVATE_NAMES` is set. Any finding refuses the bundle: nothing is written, and the
output holds the findings' kinds and line numbers alone (`bundle.refused`, exit 1). A text holding the allow marker
(`privacy-check: allow`), which the check would skip a line for, is refused before the check runs. The engine never
uploads the bundle; the agent is given its path, its size and a summary by section, and the guide asks the user to
read it first.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import platform
import secrets
import string
import sys
import time
from pathlib import Path

from pda.lazy_yaml import yaml

from pda.install import check, codes, doctor, engine, manifest, start

FORMAT = "personal-data-ark/support-bundle/1"
PREFIX = "ark-support-"
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "privacy_check.py"
# The settings whose values the bundle shows (section 5.7): a key equal to one, or under one ending in a dot.
BUNDLE_SHOWN = ("assistant.", "gateway.mode", "page.mode", "compose.project", "connector.clients", "store.subnet",
                "store.test_subnet", "tunnel.connector_subnet", "tunnel.page_subnet", "action_agent.subnet")
# The values a finding's message may carry into the bundle, by the template's field: names and counts of the engine's
# own (a service, a file of the engine's, a check's name, a question's id, a settings key under the example's name).
# Every other value (a reason, a path, an address, a network's name, words from Docker) is `<not shown>`.
SAFE_VALUES = frozenset({"area", "service", "count", "state", "kind", "first", "last", "days", "check", "stage",
                         "file", "project", "client", "network", "subnet", "free", "driver", "exit_code", "gate",
                         "name", "left", "id", "keys", "level", "mode", "port"})
NOT_SHOWN = "<not shown>"
_MAX_VALUE = 200


def shown_key(key: str) -> bool:
    return any(key.startswith(k) if k.endswith(".") else key == k for k in BUNDLE_SHOWN)


def _plain(value) -> bool:
    if isinstance(value, bool) or value is None or isinstance(value, (int, float)):
        return True
    if isinstance(value, str):
        return "\n" not in value and "\r" not in value and len(value) <= _MAX_VALUE
    return False


def setting_value(key: str, value, example_value):
    """What the bundle says of one setting: its value when shown, else `default`, `changed` or `empty`."""
    if value == example_value:
        return "default"
    if value in (None, "", [], {}):
        return "empty"
    if shown_key(key):
        if _plain(value):
            return value
        if isinstance(value, list) and len(value) <= 20 and all(isinstance(v, str) and _plain(v) for v in value):
            return list(value)
    return "changed"


def _settings(clone: engine.Clone, draft: engine.Draft) -> dict:
    try:
        text = clone.text(clone.settings)
    except engine.Refusal:
        return {"file": "cannot be read", "keys": {}, "unknown_keys": None}
    if text is None:
        return {"file": "none: the example's values", "keys": {k: "default" for k in engine.leaf_keys()},
                "unknown_keys": 0}
    try:
        raw = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        raw = None
    if not isinstance(raw, dict):
        return {"file": "does not parse as settings", "keys": {}, "unknown_keys": None}
    example = engine._example()
    keys = engine.leaf_keys()
    shown = {}
    for key in keys:
        want = engine._get(example, key)
        try:
            value = engine._get(raw, key)
        except (KeyError, TypeError):
            shown[key] = "default"
            continue
        shown[key] = setting_value(key, value, want)
    known = set(keys)
    unknown = [k for k in engine._leaf_keys(raw) if k not in known]
    try:
        hand = engine.settings_file(clone, draft).hand_edit
    except engine.Refusal:
        hand = True
    return {"file": "a hand edit" if hand else "the engine's form", "keys": shown, "unknown_keys": len(unknown)}


def _answers(draft: engine.Draft) -> dict:
    out = {"orientation.done": draft.orientation_done}
    for q in manifest.QUESTIONS:
        if q.keys or q.kind == "check" or q.id not in draft.answers:
            continue
        value = draft.answers[q.id]
        plain = isinstance(value, bool) or (q.kind == "choice" and value in q.choices)
        out[q.id] = value if plain and not q.personal else "given"
    return out


def _versions(clone: engine.Clone, report: doctor.Report) -> dict:
    out = dict(report.data.get("versions") or {})
    out["os_release"] = platform.release() or None
    node = check.which("node")
    if node:
        code, said = start._run([node, "--version"], None, 30)
        out["node"] = said[:20] if code == 0 else "of unknown version"
    else:
        out["node"] = None
    try:
        from pda import gpu

        cards = gpu.cards() or []
        out["gpu"] = [f"{str(name)[:60]}, {int(total)} MiB" for name, total, _ in cards]
    except Exception:          # noqa: BLE001 - the GPU's words are a nicety: never a reason not to write the bundle
        out["gpu"] = None
    _, own = check.origin(clone.root)
    out["origin_is_the_projects"] = "yes" if own else "no"
    return out


def finding_of(code: str, values: dict) -> dict:
    """A finding as the bundle holds it: its code, level and message with the safe values alone."""
    c = codes.REGISTRY[code]
    fields = {f for _, f, _, _ in string.Formatter().parse(c.template) if f}
    safe = {f: (values.get(f, NOT_SHOWN) if f in SAFE_VALUES else NOT_SHOWN) for f in fields}
    return {"code": code, "level": c.level, "message": c.template.format(**safe)}


def _scrub(value, places: list[tuple[str, str]]):
    if isinstance(value, str):
        for found, said in places:
            value = value.replace(found, said)
        return value
    if isinstance(value, list):
        return [_scrub(v, places) for v in value]
    if isinstance(value, dict):
        return {_scrub(k, places): _scrub(v, places) for k, v in value.items()}
    return value


def _places(clone: engine.Clone) -> list[tuple[str, str]]:
    """This clone's folder and the home folder, each as Windows and POSIX write it, longest first."""
    out = []
    for path, said in ((Path(clone.root), "<clone>"), (Path.home(), "<home>")):
        for p in {path, path.resolve()}:
            for text in {str(p), p.as_posix()}:
                if len(text) > 3:
                    out.append((text, said))
    return sorted(set(out), key=lambda pair: -len(pair[0]))


def content(clone: engine.Clone, draft: engine.Draft, report: doctor.Report) -> dict:
    data = report.data
    body = {
        "format": FORMAT,
        "written": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "versions": _versions(clone, report),
        "settings": _settings(clone, draft),
        "answers": _answers(draft),
        "install_record": {"ties_pda": {True: "yes", False: "no"}.get(data.get("tied"), "not told")},
        "findings": [finding_of(code, values) for code, values in report.found],
        "window": data.get("window"),
        "errors": data.get("errors") or [],
        "refusals": data.get("refusals") or {},
        "containers": data.get("containers") or [],
        "disk": data.get("disk") or {},
    }
    return _scrub(body, _places(clone))


def render(body: dict) -> str:
    counts = {level: sum(1 for f in body["findings"] if f["level"] == level) for level in ("fail", "warn", "info")}
    head = [
        "Personal Data Ark: a support bundle (python -m ark.install doctor --bundle)",
        f"Written {body['written']}. Read it before you attach it anywhere: it should hold nothing you would not post",
        "in public. It holds no secret, no token, no address, no hostname of yours and no log line's text; never paste",
        "settings.yaml, deploy/.env, secrets/, build/install/mock-ai/ or a log's text beside it.",
        f"Findings: {counts['fail']} failing, {counts['warn']} warnings, {counts['info']} for information. Errors are "
        f"counted since {(body.get('window') or {}).get('since', 'an unknown time')}.",
        "",
    ]
    return "\n".join(head) + "\n```json\n" + json.dumps(body, indent=2, ensure_ascii=False) + "\n```\n"


def _checker():
    """scripts/privacy_check.py, loaded by its path as tests/conftest.py loads it."""
    module = sys.modules.get("privacy_check")
    if module is None or Path(getattr(module, "__file__", "") or "").resolve() != SCRIPT:
        spec = importlib.util.spec_from_file_location("privacy_check", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        sys.modules["privacy_check"] = module
        spec.loader.exec_module(module)
    return module


def problems(text: str) -> list[str]:
    """The privacy check's findings over the bundle, as kinds and line numbers alone (never what matched)."""
    pc = _checker()
    out = [f"the allow marker (line {n})" for n, line in enumerate(text.splitlines(), start=1)
           if pc.ALLOW_MARKER in line]
    if out:
        return out                        # refused before the check, which would skip such a line
    terms = []
    if os.environ.get(pc.NAMES_VARIABLE, "").strip():
        try:
            terms, _ = pc.read_names_file()
        except RuntimeError:
            return ["the private names file named by PDA_PRIVATE_NAMES could not be read"]
    return [f"{f.kind} (line {f.line})" for f in pc.Checker(terms).check_text("support bundle", text)]


def _out_folder(args, clone: engine.Clone) -> Path:
    if not args.out:
        return clone.install
    folder = Path(args.out).expanduser()
    if not folder.is_dir():
        raise engine.Refusal("refused.bad-argument", command="doctor --bundle",
                             why="--out names a folder that is there: the bundle is written into it")
    return folder


def _write(folder: Path, text: str) -> Path:
    """The bundle at a name of its own in `folder`, whole or not at all (install-9 review, L3): the text goes to a
    scratch file in the same folder, created exclusively; the final name is taken exclusively (never over a file or
    through a link); then the scratch file is moved onto it (`os.replace`). OSError when it cannot be written, and
    nothing of it is left: the scratch file and the name taken are deleted."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    scratch = folder / f".{PREFIX}{stamp}-{secrets.token_hex(4)}.part"
    made: list[Path] = []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with open(scratch, "x", encoding="utf-8", newline="\n") as f:
            made.append(scratch)
            f.write(text)
        n = 1
        while True:
            path = folder / f"{PREFIX}{stamp}{'' if n == 1 else f'-{n}'}.txt"
            try:
                with open(path, "x", encoding="utf-8"):      # the name taken: never over a file or through a link
                    made.append(path)
                break
            except FileExistsError:
                n += 1
        os.replace(scratch, path)
        return path
    except OSError:
        for each in made:
            with contextlib.suppress(OSError):
                each.unlink()
        raise


def run(args, clone: engine.Clone, draft: engine.Draft, r) -> None:
    if args.since is not None:
        raise engine.Refusal("refused.bad-argument", command="doctor --bundle",
                             why="the bundle's window is fixed: since the demo's last start, up to 7 days back")
    folder = _out_folder(args, clone)
    report = doctor.examine(clone, draft, bool(args.containers), hours=None)
    body = content(clone, draft, report)
    text = render(body)
    found = problems(text)
    summary = {"versions": len(body["versions"]), "settings": len(body["settings"]["keys"]),
               "answers": len(body["answers"]), "findings": len(body["findings"]), "errors": len(body["errors"]),
               "containers": len(body["containers"])}
    if found:
        r.add("bundle.refused", count=len(found), kinds="; ".join(found))
        r.data = {"written": False, "path": None, "size": None, "sections": summary, "problems": found}
        r.exit = 1
        return
    try:
        path = _write(folder, text)
    except OSError as exc:
        why = type(exc).__name__ + (f": {exc.strerror}" if getattr(exc, "strerror", None) else "")
        r.add("bundle.not-written", why=why)
        r.data = {"written": False, "path": None, "size": None, "sections": summary, "problems": []}
        r.exit = 1
        return
    try:
        shown = path.resolve().relative_to(Path(clone.root).resolve()).as_posix()
    except ValueError:
        shown = str(path)
    size = len(text.encode("utf-8"))
    r.add("bundle.written", path=shown, size=size)
    r.data = {"written": True, "path": shown, "size": size, "sections": summary,
              "window": body["window"], "next": "the user reads the file before attaching it anywhere"}
