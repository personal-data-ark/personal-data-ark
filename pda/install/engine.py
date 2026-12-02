"""The answers' settings, their check, the render and the read-back (docs/designs/install.md, sections 5.2 and
5.4; Part 1.3).

- `would_be(answers)`: the settings mapping the answers make (the asked questions' keys alone, each the
  answer or the question's default), over nothing: what `pda.settings.validate` checks over the example.
- `check(answers)`: every answer given, asked or not, checked for its kind; an answer to a question its
  condition does not ask is refused; then `pda.settings.validate` and the install's own rule (the made-up
  life alone); a settings error is mapped back to the question that sets its key.
- `render(answers)`: `settings.yaml`'s text, in the engine's form: a fixed header, then every key whose value
  differs from the example's, in the example's order. None when nothing differs: a clone whose every answer is
  the default gets no file, and the example's values are the settings. Same answers, same bytes.
- `read_back(text)`: the answers a rendered (or hand-edited) file holds, for the questions that set keys, with
  the condition's answer that asks a conditional one it holds (`connect.funnel`), and the manifest version its
  header names: what it gives renders the same bytes.
"""

from __future__ import annotations

import copy
import dataclasses
import difflib
import json
import os
import re
import time
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from pathlib import Path

from pda import lazy_yaml
from pda.lazy_yaml import yaml

from pda import settings
from pda.install import manifest
from pda.install.manifest import Facts

HEADER = (
    "# Written by python -m ark.install (manifest {version}): the demo, on the made-up life.\n"
    "# Change a value with: python -m ark.install change ID.\n"
    "# After a hand edit, python -m ark.install check shows the difference and offers adopt or restore.\n"
)
_HEADER_VERSION = re.compile(r"^# Written by python -m (?:ark|pda)\.install \(manifest (\d+)\)")
# The header's command before the rename (DR-362): a file the engine wrote then is still in its form.
_OLD_COMMAND, _COMMAND = "python -m pda.install", "python -m ark.install"


def _as_now(text: str | None) -> str | None:
    """A settings file the engine wrote before the rename, its three header lines read with the command's new
    name: the same file, in the engine's form (DR-362)."""
    if text is None or not text.startswith("# Written by " + _OLD_COMMAND):
        return text
    lines = text.split("\n")
    return "\n".join([line.replace(_OLD_COMMAND, _COMMAND) for line in lines[:3]] + lines[3:])


class AnswerError(ValueError):
    """An answer the engine cannot take: names the question."""

    def __init__(self, qid: str, message: str):
        super().__init__(f"{qid}: {message}")
        self.qid, self.message = qid, message


def _example() -> dict:
    return settings._read(settings.EXAMPLE_FILE)


def _get(data: dict, key: str):
    node = data
    for part in key.split("."):
        node = node[part]
    return node


def _put(data: dict, key: str, value) -> None:
    *parents, last = key.split(".")
    node = data
    for part in parents:
        node = node.setdefault(part, {})
    node[last] = value


def values(answers: dict, facts: Facts = Facts()) -> dict:
    """Every question's value: the answer, else its default on this machine, for the questions asked given
    the earlier answers (in the manifest's order, so a condition reads what came before)."""
    out: dict = {}
    for q in manifest.QUESTIONS:
        if q.kind == "check" or not manifest.asked(q, out):
            continue
        out[q.id] = answers[q.id] if q.id in answers else manifest.default_of(q, facts)[0]
    return out


def would_be(answers: dict, facts: Facts = Facts(), kept: dict | None = None) -> dict:
    """The settings mapping the answers make: each asked question's keys, set to its value, over the keys an
    `adopt` kept as written (`kept`, DR-256), which an answer outranks (a question's default does not: a key kept
    while its question was not asked stays as written once it is)."""
    raw: dict = {}
    kept = {k: v for k, v in (kept or {}).items() if k in ADOPT_KEEPS}     # never a key adopt does not keep
    for key, value in kept.items():
        _put(raw, key, copy.deepcopy(value))
    for qid, value in values(answers, facts).items():
        for key in manifest.BY_ID[qid].keys:
            if qid in answers or key not in kept:
                _put(raw, key, value)
    return raw


def _kind_problem(q: manifest.Question, value) -> str | None:
    if q.kind == "bool" and not isinstance(value, bool):
        return "must be true or false"
    if q.kind == "choice" and value not in q.choices:
        return f"must be one of {', '.join(q.choices)}"
    if q.kind == "list" and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
        return "must be a list of names"
    if q.kind == "int" and value is not None and (isinstance(value, bool) or not isinstance(value, int)):
        return "must be a whole number, or null"
    if q.kind == "text" and value is not None and not isinstance(value, str):
        return "must be text, or null"
    if q.kind == "check":
        return "is a check the engine runs, not a question"
    return None


def _question_of_error(message: str) -> str | None:
    """The question a SettingsError is about: the key it names, else a question's key it mentions."""
    named = message.removeprefix("settings: ").split(" ", 1)[0]
    found = manifest.question_for_key(named)
    if found is None:
        found = next((q for q in manifest.QUESTIONS for k in q.keys if k in message), None)
    return found.id if found else None


def check(answers: dict, facts: Facts = Facts(), kept: dict | None = None) -> settings.Settings:
    """The settings the answers make, validated by `pda.settings` (section 5.2) and held to the made-up life
    alone; AnswerError names the question (or `settings` for a key no question sets). Every answer given is
    checked, asked or not, and one to a question the other answers do not ask is refused (install-1 review,
    L2): it would be dropped from the settings without a word."""
    for qid, value in answers.items():
        q = manifest.BY_ID.get(qid)
        if q is None:
            raise AnswerError(qid, "is not one of the installer's questions")
        if q.secrets and value not in (True, False):
            raise AnswerError(qid, "takes yes or no; a secret is typed into the Ark's own prompt, never an answer")
        problem = _kind_problem(q, value)
        if problem:
            raise AnswerError(qid, problem)
    asked = values(answers, facts)
    for qid in answers:
        if qid not in asked:
            q = manifest.BY_ID[qid]
            gate, wanted = manifest.CONDITION_ANSWERS[q.ask_if]
            shown = str(wanted).lower() if isinstance(wanted, bool) else wanted
            raise AnswerError(qid, f"is not asked with these answers: it is asked only when {gate} is {shown}")
    try:
        made = settings.validate(would_be(answers, facts, kept), "the installer's answers")
    except settings.SettingsError as exc:
        raise AnswerError(_question_of_error(str(exc)) or "settings", str(exc)) from None
    own = settings.own_data(made)
    if own:
        raise AnswerError("settings", f"these answers would serve your own data ({', '.join(own)}); this "
                                      "installer runs the demo alone")
    return made


def _differs(example: dict, raw: dict) -> dict:
    """The keys of `raw` whose value differs from the example's, in the example's order."""
    out: dict = {}
    for key in _leaf_keys(example):
        try:
            mine = _get(raw, key)
        except (KeyError, TypeError):
            continue
        if mine != _get(example, key):
            _put(out, key, mine)
    return out


def _leaf_keys(data: dict, prefix: str = "") -> list[str]:
    """The settings' keys down to their values (a caller's mapping, the named organisations: one each)."""
    keys = []
    for key, value in data.items():
        name = prefix + key
        if isinstance(value, dict) and not any(name.startswith(w) if w.endswith(".") else name == w
                                               for w in manifest.WHOLE):
            keys += _leaf_keys(value, name + ".")
        else:
            keys.append(name)
    return keys


def leaf_keys() -> list[str]:
    """Every setting of `settings.example.yaml`, as INS-3 counts them."""
    return _leaf_keys(_example())


def render(answers: dict, facts: Facts = Facts(), kept: dict | None = None) -> str | None:
    """`settings.yaml` in the engine's form, or None when every value is the example's (no file); with the keys an
    `adopt` kept as written (DR-256)."""
    check(answers, facts, kept)           # nothing is rendered that pda.settings would refuse
    changed = _differs(_example(), would_be(answers, facts, kept))
    if not changed:
        return None
    body = yaml.safe_dump(changed, sort_keys=False, default_flow_style=False, allow_unicode=True, width=100)
    return HEADER.format(version=manifest.MANIFEST_VERSION) + body


def read_back(text: str | None) -> tuple[int | None, dict]:
    """The manifest version a file's header names (None: not the engine's header) and the answers it holds,
    for each question that sets keys and whose key the file sets. None or empty: the example's values."""
    if not text:
        return None, {}
    first = text.splitlines()[0] if text.splitlines() else ""
    found = _HEADER_VERSION.match(first)
    raw = yaml.safe_load(text) or {}
    if not isinstance(raw, dict):
        raise settings.SettingsError("settings: settings.yaml must be a mapping of keys")
    answers = {}
    for q in manifest.QUESTIONS:
        for key in q.keys:
            try:
                answers[q.id] = _get(raw, key)
            except (KeyError, TypeError):
                continue
            if q.ask_if:                   # the file was written with the answer that asks it
                gate, wanted = manifest.CONDITION_ANSWERS[q.ask_if]
                answers.setdefault(gate, wanted)
    return (int(found.group(1)) if found else None), answers


# --- the clone's files, the draft and apply (sections 5.4 and 5.8; Part 2.1, DR-177) --------------------------

DRAFT_FORMAT = "personal-data-ark/install-draft/1"
# The user's own values (section 6.3) are never in the draft, which an agent may read while it diagnoses: they are
# kept in this owner-only file of the secrets folder (rule 4's, and the deny list's), and the draft says `given`
# (DR-290). A draft from before, holding them in plain text, has them moved here on its next write.
PERSONAL_FILE = "install-personal.yaml"
PERSONAL_FORMAT = "personal-data-ark/install-personal/1"
GIVEN = "given"
# The secrets' names: never a key of the draft, never an answer's id (section 6).
SECRET_NAMES = frozenset(settings.OTHER_SECRETS) | frozenset(s for q in manifest.QUESTIONS for s in q.secrets)
SECRET_SHAPES = ("tskey-",)        # a value of this shape is a secret's, whatever id it is given as
# A key whose value check and every output show as `changed`, never the value (section 5.7).
_HIDDEN = re.compile(r"(password|secret|token|key)$")
# A line `check` may show: a plain key, a colon, and a value on the same line (DR-186).
_PLAIN_LINE = re.compile(r"^( *)([A-Za-z_][A-Za-z0-9_-]*):(?:[ ]+(\S.*?))?[ ]*$")
LINE_NOT_SHOWN = "(a line not shown: it may hold a secret or a personal value)"
KEY_NOT_KNOWN = "(a key settings.example.yaml does not have)"
_MISSING = object()


class Refusal(Exception):
    """The engine will not go on: a registered code, its values, and the exit (2 refused, 1 not done)."""

    def __init__(self, code: str, exit: int = 2, **values):
        super().__init__(code)
        self.code, self.exit, self.values = code, exit, values


def looks_secret(value) -> bool:
    return isinstance(value, str) and any(shape in value.lower() for shape in SECRET_SHAPES)


def hidden_key(key: str) -> bool:
    """A key shown as `changed`, never with its value: the store's passwords and any key ending in password,
    secret, token or key."""
    return bool(_HIDDEN.search(key.rsplit(".", 1)[-1]))


class Clone:
    """The clone's files the engine reads and writes (section 5.4), under `root` (the repository by default)."""

    def __init__(self, root: Path | None = None):
        self.root = Path(settings.REPO if root is None else root)
        self.settings = self.root / "settings.yaml"
        self.env = self.root / "deploy" / ".env"
        self.services = self.root / "deploy" / settings.SERVICE_SETTINGS_FILE.name
        self.install = self.root / "build" / "install"
        self.draft = self.install / "draft.yaml"
        self.secrets = self.root / "secrets"
        self.personal = self.secrets / PERSONAL_FILE

    def text(self, path: Path) -> str | None:
        try:
            return path.read_bytes().decode("utf-8")
        except FileNotFoundError:
            return None
        except (OSError, UnicodeDecodeError) as exc:
            raise Refusal("settings.invalid", error=f"{path.name} cannot be read ({type(exc).__name__})") from None


@dataclass
class Draft:
    manifest: int
    answers: dict
    applied: dict | None = None       # every asked question's value at the last apply (None: never applied)
    orientation_done: bool = False    # the user said ready after the orientation (section 4.00, INS-35)
    said: list = dataclass_field(default_factory=list)   # the migrations applied on read: (old id, what)
    # what `explain` handed out for an option that needs its ack, in this draft: {id: the nonce its ack was made
    # with} (INS-21, DR-232); `answer --ack` holds the digest to it
    explained: dict = dataclass_field(default_factory=dict)
    funnel_off_asked: bool = False    # `connect --off funnel` began and has not finished (DR-227)
    # the settings keys an `adopt` took as written, that no question asked with these answers sets: {key: value}
    # (DR-256); never a password, secret, token or key, a value of the user's own, or a source (kept_problem)
    kept: dict = dataclass_field(default_factory=dict)


_NONCE = re.compile(r"[0-9a-f]{32}")


def _draft_key_problem(key) -> str | None:
    if not isinstance(key, str):
        return "a key that is not a question's id"
    if key in SECRET_NAMES or key.split(".")[-1] in SECRET_NAMES:
        return f"it holds {key}, a secret's kind: the engine reads no draft holding one"
    return None


def _draft_data(text: str):
    """The draft's text parsed: with PyYAML, as YAML; before `.venv` exists, as the JSON `write_draft` writes then
    (DR-308). A draft only PyYAML can read, in a Python without it: lazy_yaml.Missing (`preflight.no-venv`)."""
    if not lazy_yaml.available():
        try:
            return json.loads(text)
        except ValueError:
            raise lazy_yaml.Missing("the draft is YAML, and PyYAML is not installed in this Python",
                                    name="yaml") from None
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError:
        raise Refusal("draft.unreadable", why="it is not YAML") from None


def read_draft(clone: Clone) -> Draft:
    """The draft, its older manifest's renames and removals applied and said; Refusal when it cannot be used."""
    text = clone.text(clone.draft)
    if text is None:
        return Draft(manifest.MANIFEST_VERSION, {})
    data = _draft_data(text)
    if not (isinstance(data, dict) and data.get("format") == DRAFT_FORMAT and isinstance(data.get("manifest"), int)
            and isinstance(data.get("answers") or {}, dict)
            and (data.get("applied") is None or isinstance(data.get("applied"), dict))):
        raise Refusal("draft.unreadable", why="it is not the installer's draft")
    if data["manifest"] > manifest.MANIFEST_VERSION:
        raise Refusal("draft.newer", found=data["manifest"], mine=manifest.MANIFEST_VERSION)
    out = Draft(data["manifest"], {}, None if data.get("applied") is None else {})
    out.orientation_done = isinstance(data.get("orientation"), dict) and data["orientation"].get("done") is True
    explained = data.get("explained") or {}
    if not (isinstance(explained, dict) and all(isinstance(k, str) and k in manifest.BY_ID and isinstance(v, str)
                                                and _NONCE.fullmatch(v) for k, v in explained.items())):
        raise Refusal("draft.unreadable", why="its explained part is not the engine's")
    out.explained = dict(explained)
    out.funnel_off_asked = data.get("funnel_off_asked") is True
    _merge_personal(clone, data)
    kept = data.get("kept") or {}
    if not isinstance(kept, dict):
        raise Refusal("draft.unreadable", why="its kept part is not the engine's")
    for key, value in kept.items():
        problem = _kept_never(key, value)
        if problem:
            raise Refusal("draft.unreadable", why=f"its kept part holds a key it may not: {problem}")
        if key not in ADOPT_KEEPS:
            # an adopt before the allow-list kept it (install-8 review, M1): dropped and said, never rendered
            out.said.append((f"the kept key {_key_name(key, _known()[1])}",
                             "dropped: adopt keeps no key that may change who sees what or what is served"))
            continue
        out.kept[key] = value
    for name, target in (("answers", out.answers), ("applied", out.applied)):
        for key, value in (data.get(name) or {}).items():
            problem = _draft_key_problem(key)
            if problem is None and looks_secret(value):
                problem = f"its {key} holds a value of a secret's shape: the engine reads no draft holding one"
            if problem:
                raise Refusal("draft.unreadable", why=problem)
            if key in manifest.REMOVED:
                if name == "answers":
                    out.said.append((key, f"removed: {manifest.REMOVED[key]}"))
                continue
            if key in manifest.RENAMED:
                if name == "answers":
                    out.said.append((key, f"renamed {manifest.RENAMED[key]}; its answer carried"))
                key = manifest.RENAMED[key]
            if key not in manifest.BY_ID:
                raise Refusal("draft.unreadable", why=f"it holds {key}, which no question has")
            target[key] = value
    return out


def personal_ids() -> frozenset[str]:
    """The questions whose answer is the user's own (section 6.3): marked `personal`, or setting a key
    `pda.settings.PERSONAL_KEYS` names. Their values are kept out of the draft (DR-290)."""
    return frozenset(q.id for q in manifest.QUESTIONS if q.personal or any(personal_key(k) for k in q.keys))


def _split_personal(values: dict | None) -> tuple[dict | None, dict]:
    """(what the draft may hold, the user's own values given): a value of the user's own is never the draft's."""
    if values is None:
        return None, {}
    ids = personal_ids()
    own = {k: v for k, v in values.items() if k in ids and v is not None}
    return {k: v for k, v in values.items() if k not in own}, own


def _personal_problem(data) -> str | None:
    if not (isinstance(data, dict) and data.get("format") == PERSONAL_FORMAT):
        return "it is not the installer's"
    for part in ("answers", "applied"):
        held = data.get(part) or {}
        if not isinstance(held, dict):
            return f"its {part} part is not the installer's"
        for key, value in held.items():
            if not isinstance(key, str) or (key not in personal_ids() and key not in manifest.RENAMED
                                            and key not in manifest.REMOVED):
                return "it holds a key that is not a value of the user's own"
            if not _scalar(value) or looks_secret(value):
                return "it holds a value that is not the installer's"
    return None


def _merge_personal(clone: Clone, data: dict) -> None:
    """The user's own values the draft says are given, read from their owner-only file into the draft's data
    (DR-290); Refusal when the file is not there, could be changed by another account, or is not the engine's."""
    from pda import secret_files

    said = data.get("personal") or {}
    where = f"secrets/{PERSONAL_FILE}"
    if not (isinstance(said, dict) and all(isinstance(k, str) and v == GIVEN for k, v in said.items())):
        raise Refusal("draft.unreadable", why="its personal part is not the engine's")
    if not said:
        return
    try:
        secret_files.check(clone.personal)
        text = clone.personal.read_text(encoding="utf-8")
    except secret_files.Unsafe:
        raise Refusal("draft.unreadable", why=f"{where} could be changed by another account") from None
    except FileNotFoundError:
        raise Refusal("draft.unreadable", why=f"it says values of yours are given, and {where} is not there") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise Refusal("draft.unreadable", why=f"{where} cannot be read ({type(exc).__name__})") from None
    try:
        held = yaml.safe_load(text)
    except yaml.YAMLError:
        raise Refusal("draft.unreadable", why=f"{where} is not YAML") from None
    problem = _personal_problem(held)
    if problem:
        raise Refusal("draft.unreadable", why=f"{where}: {problem}")
    found = set(held.get("answers") or {}) | set(held.get("applied") or {})
    if not set(said) <= found:
        raise Refusal("draft.unreadable", why=f"{where} does not hold the values the draft says are given")
    for part in ("answers", "applied"):
        # the ids the draft names alone: the file is written first, so a draft whose write stopped after it names
        # fewer, and those it names are still there
        own = {k: v for k, v in (held.get(part) or {}).items() if k in said}
        if not own:
            continue
        if part == "applied" and data.get("applied") is None:
            raise Refusal("draft.unreadable", why=f"{where} holds applied values, and the draft was never applied")
        data[part] = {**(data.get(part) or {}), **own}


def _write_personal(clone: Clone, answers: dict, applied: dict) -> None:
    """The user's own values in their owner-only file of the secrets folder (pda.secret_files: locked from the
    start, in a locked folder, `.new` then replaced), or the file removed when none is given (DR-290)."""
    from pda import secret_files

    if not answers and not applied:
        if os.path.lexists(clone.personal):
            clone.personal.unlink()
        return
    data = {"format": PERSONAL_FORMAT, "answers": answers, "applied": applied}
    text = yaml.safe_dump(data, sort_keys=False, default_flow_style=False, allow_unicode=True, width=100)
    try:
        secret_files.write(clone.personal, text, encoding="utf-8", shared=False)
    except secret_files.Unsafe:
        raise Refusal("secrets.unsafe") from None


def write_draft(clone: Clone, draft: Draft) -> None:
    """Plain YAML of non-secret answers and the manifest version, put in place whole; the user's own values in
    their owner-only file first, the draft saying `given` for each (DR-290)."""
    for key, value in [*draft.answers.items(), *(draft.applied or {}).items()]:
        if _draft_key_problem(key) or looks_secret(value) or key not in manifest.BY_ID:
            raise Refusal("draft.unreadable", why=f"{key} would be written into it, and may not be")
    for key, value in draft.kept.items():
        if kept_problem(key, value):
            raise Refusal("draft.unreadable", why="a kept key would be written into it, and may not be")
    answers, own_answers = _split_personal(draft.answers)
    applied, own_applied = _split_personal(draft.applied)
    _write_personal(clone, own_answers, own_applied)
    data = {"format": DRAFT_FORMAT, "manifest": manifest.MANIFEST_VERSION,
            "orientation": {"done": draft.orientation_done}, "answers": answers, "applied": applied}
    given = sorted(set(own_answers) | set(own_applied))
    if given:
        data["personal"] = {k: GIVEN for k in given}
    if draft.explained:
        data["explained"] = dict(draft.explained)
    if draft.funnel_off_asked:
        data["funnel_off_asked"] = True
    if draft.kept:
        data["kept"] = dict(draft.kept)
    if lazy_yaml.available():
        text = yaml.safe_dump(data, sort_keys=False, default_flow_style=False, allow_unicode=True, width=100)
    else:
        # before `.venv` exists (the orientation's ready): JSON, which is YAML, read back as it is (DR-308)
        text = json.dumps(data, indent=2) + "\n"
    clone.install.mkdir(parents=True, exist_ok=True)
    new = clone.draft.with_name(clone.draft.name + ".new")
    new.write_text(text, encoding="utf-8", newline="\n")
    os.replace(new, clone.draft)


def _flat(data, prefix: str = "") -> dict:
    out = {}
    if isinstance(data, dict):
        for key, value in data.items():
            name = f"{prefix}{key}"
            if isinstance(value, dict) and value:
                out.update(_flat(value, name + "."))
            else:
                out[name] = value
    return out


def personal_key(key: str) -> bool:
    """A key that is the user's own without being secret: a manifest question marked `personal` sets it, or
    `pda.settings.PERSONAL_KEYS` names it (section 6.3)."""
    marked = {k for q in manifest.QUESTIONS if q.personal for k in q.keys}
    return key in marked or any(key.startswith(p) if p.endswith(".") else key == p
                                for p in settings.PERSONAL_KEYS)


def _known() -> tuple[dict, set]:
    """The example's leaf keys with their values, and every path it has (its mappings' and its leaves')."""
    leaves = _flat(_example())
    paths = set()
    for key in leaves:
        parts = key.split(".")
        paths |= {".".join(parts[:i]) for i in range(1, len(parts) + 1)}
    return leaves, paths


def value_shown(key: str, leaves: dict | None = None) -> bool:
    """Default-deny (DR-186): a key's value may be shown only when the example has the key with a single value
    (not a list or a mapping), and it is neither secret, nor personal, nor under `sources`."""
    leaves = _known()[0] if leaves is None else leaves
    if key not in leaves or isinstance(leaves[key], (list, dict)):
        return False
    return not (hidden_key(key) or personal_key(key) or key == "sources" or key.startswith("sources."))


def _scalar(value) -> bool:
    return value is None or isinstance(value, (bool, int, float, str)) or (
        hasattr(value, "isoformat") and not isinstance(value, (list, dict)))


def _shown(key: str, value, leaves: dict):
    if not value_shown(key, leaves) or not _scalar(value):
        return "changed"
    if isinstance(value, str) and ("\n" in value or "\r" in value or len(value) > 200):
        return "changed"                  # a block of text, whatever key it is under, is not a setting's value
    return value if value is None or isinstance(value, (bool, int, float, str)) else str(value)


_ERROR_KEY = re.compile(r"^settings: (unknown key )?(\S+)")
_ERROR_KEYS = re.compile(r"has unknown keys \[[^\]]*\]")


def shown_error(message: str) -> str:
    """A settings error as an agent may see it (DR-186): the key it names under the nearest name the example has
    (a key of the user's own, a caller's or an organisation's name, never repeated), and a list of unknown keys
    not repeated."""
    paths = _known()[1]

    def key(found):
        named = re.sub(r"\[\d+\]", "", found.group(2))
        shown = _key_name(named, paths)
        if found.group(1):
            return f"settings: unknown key {'under ' + shown if shown != KEY_NOT_KNOWN else 'at the top level'}"
        if shown in (named, KEY_NOT_KNOWN):   # a key the example has, or no key at all ("settings.yaml is not ...")
            return found.group(0)
        return f"settings: {shown}"

    return _ERROR_KEYS.sub("has unknown keys (not shown)", _ERROR_KEY.sub(key, message, count=1))


def _key_name(key: str, paths: set) -> str:
    """The name a key is shown under: itself when the example has it, else the nearest path the example has (a
    caller's or an organisation's own name never shown), else that it is not a key of the settings."""
    parts = key.split(".")
    for i in range(len(parts), 0, -1):
        if ".".join(parts[:i]) in paths:
            return ".".join(parts[:i])
    return KEY_NOT_KNOWN


def _shown_lines(text: str | None, leaves: dict) -> list[bool]:
    """For each line of `text`: whether it may be shown. Only a plain one-line `key: scalar` (no comment) whose key,
    read from its indentation, is one whose value may be shown and holds that very value in the parsed file;
    never a line inside a block or flow scalar, a list item, a continuation, a quoted key, a comment, or any line
    of a file that does not parse (DR-186)."""
    lines = (text or "").splitlines()
    out = [False] * len(lines)
    try:
        parsed = yaml.safe_load(text) if text else None
    except yaml.YAMLError:
        return out
    if not isinstance(parsed, dict):
        return out
    stack: list[tuple[int, str]] = []     # (indent, key) of the mappings the lines are in
    skip: int | None = None               # lines deeper than this continue the line before: never shown
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if skip is not None:
            if indent > skip:
                continue
            skip = None
        found = _PLAIN_LINE.match(line)
        if not found:
            skip = indent                 # a list item, a quoted key, a flow or a stray line: and what it holds
            continue
        while stack and stack[-1][0] >= indent:
            stack.pop()
        key, value = found.group(2), found.group(3)
        path = ".".join([k for _, k in stack] + [key])
        if value is None:
            stack.append((indent, key))   # a mapping, or a value on the next line (never shown: not plain)
            continue
        skip = indent                     # whatever is deeper continues this value
        if "#" in line or value[0] in "|>[{&*!@`%":
            continue
        try:
            one = yaml.safe_load(line.strip())
        except yaml.YAMLError:
            continue
        if not (isinstance(one, dict) and list(one) == [key] and _scalar(one[key])):
            continue
        try:
            held = _get(parsed, path)
        except (KeyError, TypeError):
            continue
        out[i] = value_shown(path, leaves) and held == one[key] and _scalar(held)
    return out


@dataclass
class SettingsFile:
    """settings.yaml as it stands: its text, whether it is a hand edit, its settings, or why it cannot be used."""
    text: str | None
    hand_edit: bool
    loaded: settings.Settings | None
    error: str | None
    own: list
    expected: str | None               # what the engine last wrote (None: no file)


def settings_file(clone: Clone, draft: Draft) -> SettingsFile:
    """A hand edit is a file that is not what the engine last wrote (the draft's `applied`); before any apply,
    one that is not in the engine's form (its own read-back renders other bytes)."""
    text = clone.text(clone.settings)
    if draft.applied is not None:
        try:
            expected = render(draft.applied, kept=draft.kept)
        except (AnswerError, settings.SettingsError):
            expected = None
        hand = _as_now(text) != expected
    else:
        expected, hand = text, False
        if text is not None:
            try:
                expected = render(read_back(text)[1], kept=draft.kept)
                hand = expected != _as_now(text)
            except (AnswerError, settings.SettingsError, yaml.YAMLError):
                hand = True
    loaded, error, own = None, None, []
    try:
        loaded = settings.load(clone.settings) if text is not None else settings.validate({}, "the example values")
        own = settings.own_data(loaded)
    except settings.SettingsError as exc:
        error = str(exc)
    return SettingsFile(text, hand, loaded, error, own, expected)


def difference(expected: str | None, text: str | None) -> dict:
    """A hand edit as the keys that differ and the lines added and removed, default-deny (DR-186): a key's value
    only when the key is known to be neither secret nor personal (`value_shown`), else `changed`; a key the
    example does not have under the nearest name it does; a line's text only when it is a plain one-line
    `key: scalar` of such a key, else LINE_NOT_SHOWN."""
    def raw(t):
        try:
            got = yaml.safe_load(t) if t else {}
        except yaml.YAMLError:
            return {}
        return got if isinstance(got, dict) else {}

    leaves, paths = _known()
    before, after = _flat(raw(expected)), _flat(raw(text))
    grouped: dict[str, dict] = {}
    for key in sorted(set(before) | set(after)):
        if before.get(key, _MISSING) == after.get(key, _MISSING):
            continue
        name = _key_name(key, paths)
        entry = grouped.setdefault(name, {"key": name, "was": None, "now": None})
        for side, data in (("was", before), ("now", after)):
            if key in data:
                entry[side] = _shown(key, data[key], leaves) if name == key else "changed"
    lines: dict = {"added": [], "removed": []}
    a, b = (expected or "").splitlines(), (text or "").splitlines()
    shown_a, shown_b = _shown_lines(expected, leaves), _shown_lines(text, leaves)
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag in ("replace", "delete"):
            lines["removed"] += [a[i] if shown_a[i] else LINE_NOT_SHOWN for i in range(i1, i2)]
        if tag in ("replace", "insert"):
            lines["added"] += [b[j] if shown_b[j] else LINE_NOT_SHOWN for j in range(j1, j2)]
    return {"keys": list(grouped.values()), "lines": lines}


def _env_values(text: str | None) -> dict:
    out = {}
    for line in (text or "").splitlines():
        if "=" in line and not line.startswith("#"):
            name, value = line.split("=", 1)
            out[name] = value
    return out


def derived(loaded: settings.Settings, raw: dict | None = None) -> dict[str, str]:
    """deploy/.env and deploy/services.local.yaml as pda.settings's own `env --write` would write them now; `raw`, the
    settings file's values when it is not written yet (the dry run, DR-342)."""
    return {"env": settings.env_text(loaded), "services": settings.service_settings_text(loaded, raw)}


def apply(clone: Clone, draft: Draft, facts: Facts = Facts(), dry_run: bool = False) -> dict:
    """Write the files whose bytes differ (section 5.4): settings.yaml (left as it is when hand-edited), then
    deploy/.env and deploy/services.local.yaml through pda.settings's own writers. Refusal when the file on disk,
    or the draft's answers, cannot be used, or serve anything but the made-up life."""
    from pda import secret_files

    current = settings_file(clone, draft)
    if current.error:
        raise Refusal("settings.invalid", error=current.error)
    if current.own:
        raise Refusal("demo.not-demo", keys=", ".join(current.own))
    try:
        target = render(draft.answers, facts, draft.kept)
        full = values(draft.answers, facts)
    except AnswerError as exc:
        raise Refusal("answer.invalid", id=exc.qid, error=exc.message) from None
    files, keys, findings = [], [], []
    unwritten = None                       # the dry run's settings values, not on disk yet (DR-342)
    if current.hand_edit:
        found = [k["key"] for k in difference(current.expected, current.text)["keys"]]
        findings.append(("files.hand-edit", {"keys": ", ".join(found) or "comments or layout"}))
        files.append({"path": "settings.yaml", "state": "left: a hand edit"})
        loaded = current.loaded
    else:
        state = "unchanged"
        if target != current.text:
            keys = [k["key"] for k in difference(current.text, target)["keys"]]
            if target is None:
                state = "would remove" if dry_run else "removed: every value is the example's"
            else:
                state = "would write" if dry_run else "written"
            if not dry_run:
                if target is None:
                    clone.settings.unlink()
                else:
                    secret_files.write(clone.settings, target, own_folder=False, encoding="utf-8")
        files.append({"path": "settings.yaml", "state": state})
        try:
            if target is None:
                loaded = settings.validate({}, "the example values")
            elif dry_run:
                # as `settings.load` will read it once written, its path included: deploy/.env names the file the
                # services mount, so a dry run that left it out said "would write" for files the apply then left
                # unchanged (DR-342)
                unwritten = yaml.safe_load(target) or {}
                checked = settings.validate(unwritten, clone.settings.name)
                loaded = dataclasses.replace(checked, path_read=settings.read_as(clone.settings))
            else:
                loaded = settings.load(clone.settings)
        except settings.SettingsError as exc:
            raise Refusal("settings.invalid", error=str(exc)) from None
    try:
        made = derived(loaded, unwritten)
    except settings.SettingsError as exc:
        raise Refusal("settings.invalid", error=str(exc)) from None
    env_before = _env_values(clone.text(clone.env))
    changed_env = sorted(n for n, v in _env_values(made["env"]).items() if env_before.get(n) != v)
    for name, path, text in (("deploy/.env", clone.env, made["env"]),
                             (f"deploy/{clone.services.name}", clone.services, made["services"])):
        if clone.text(path) == text:
            files.append({"path": name, "state": "unchanged"})
            continue
        files.append({"path": name, "state": "would write" if dry_run else "written"})
        if dry_run:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        if path == clone.env:
            secret_files.write(path, text, own_folder=False, encoding="utf-8")   # it holds the store's passwords
        else:
            path.write_text(text, encoding="utf-8", newline="\n")
    if not dry_run:
        problem = settings.cards_folder_made(loaded)
        if problem:
            findings.append(("files.cards-folder", {"said": problem}))
        if not current.hand_edit and draft.applied != full:
            draft.applied = full
            write_draft(clone, draft)
        if full.get("connect.funnel") and (clone.secrets / "connector_ts_authkey").exists():
            # with the secret in place, secure-secrets after the files (section 5.4; DR-218)
            from pda.install import secrets as install_secrets
            findings += install_secrets.secure(clone)
    return {"files": files, "keys": keys, "env": changed_env, "findings": findings}


# --- adopt and restore: a hand edit taken as the answers, or the engine's version put back (section 5.7; Part 8.1,
# DR-256, DR-257) --------------------------------------------------------------------------------------------------

def _holds_secret(value) -> bool:
    """A value of a secret's shape anywhere in it, or a mapping inside it with a key that is a secret's."""
    if isinstance(value, dict):
        return any(hidden_key(str(k)) or _holds_secret(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_holds_secret(v) for v in value)
    return looks_secret(value)


# The keys `adopt` keeps as written when no question asked with the answers sets them: an allow-list, of keys that
# change no trust boundary (install-8 review, M1; DR-256, amended). The assistant's tuning (a model, its window, the
# smaller card's model: the same internal networks whatever they are), the made-up life's day for the gateway and the
# page, and the two ports the demo publishes on 127.0.0.1 (still loopback alone). Never a caller's contract or level,
# a store's name or user, a compose project, `connector.clients`, `demo.*` or `action_agent.*`: those the user
# changes through the engine's questions, or by hand outside the installer once they run their own data.
ADOPT_KEEPS = ("assistant.model", "assistant.num_ctx", "assistant.small_gpu", "gateway.today", "page.today",
               "ports.page_dev", "ports.connector_dev")


def _kept_never(key, value) -> str | None:
    """Why a key may never be in the draft at all, or None: the draft is plain YAML, never locked, and holds nothing
    secret or of the user's own; nor a key the example does not have (the engine's form writes the example's keys
    alone)."""
    if not isinstance(key, str):
        return "a key that is not a setting's name"
    shown = _key_name(key, _known()[1])
    if key in SECRET_NAMES or key.split(".")[-1] in SECRET_NAMES or hidden_key(key) or _holds_secret(value):
        return f"{shown} holds a password, a secret, a token or a key"
    if personal_key(key):
        return f"{shown} holds a value of your own"
    if key == "sources" or key.startswith("sources."):
        return f"{shown} names sources of your own"
    if key not in leaf_keys():
        return f"{shown}: a key the engine's form does not write"
    return None


def kept_problem(key, value) -> str | None:
    """Why a key may not be kept as written in the draft (DR-256, amended), or None: never a password, secret, token
    or key, a value of the user's own, a source of theirs, or a key the example does not have; and only a key of
    ADOPT_KEEPS. Said under the key's nearest known name, never with its value."""
    problem = _kept_never(key, value)
    if problem:
        return problem
    if key not in ADOPT_KEEPS:
        return (f"{_key_name(key, _known()[1])}: adopt keeps no key that may change who sees what or what is served; "
                "change it through the engine's questions, or leave the edit as it is")
    return None


@dataclass
class Adoption:
    """What `adopt` would take: the answers, the keys kept as written, and what changed (names alone)."""
    answers: dict
    kept: dict
    changed: list          # the questions whose answer the edit changes, by id
    target: str | None     # settings.yaml in the engine's form, with the edit


def adoption(text: str | None, draft: Draft, facts: Facts = Facts()) -> Adoption:
    """A hand edit read into answers (DR-256): each question asked with the draft's install-only answers takes its
    keys' values from the file (the example's where the file leaves a key out); every other key the file sets to
    other than the example's value is kept as written. Refusal when a key may not be kept (`adopt.not-kept`, its
    name alone) or the result is not exactly the file's settings."""
    try:
        raw = yaml.safe_load(text) if text else {}
    except yaml.YAMLError:
        raise Refusal("settings.invalid", error="settings: settings.yaml is not valid YAML") from None
    raw = raw or {}
    if not isinstance(raw, dict):
        raise Refusal("settings.invalid", error="settings: settings.yaml must be a mapping of keys")
    example = _example()
    answers = {qid: v for qid, v in draft.answers.items() if not manifest.BY_ID[qid].keys}
    chosen = values(answers, facts)
    taken: set = set()
    for q in manifest.QUESTIONS:
        if q.kind == "check" or not q.keys or not manifest.asked(q, chosen):
            continue
        for key in q.keys:
            try:
                answers[q.id] = copy.deepcopy(_get(raw, key))
            except (KeyError, TypeError):
                answers[q.id] = copy.deepcopy(_get(example, key))
            taken.add(key)
        if isinstance(q.default, manifest.Default) and q.id not in draft.answers \
                and answers[q.id] == manifest.default_of(q, facts)[0]:
            # a value this machine's default gives, for a question not answered: left unanswered, so it follows the
            # machine (`assistant.small_gpu`), never fixed by an adopt (install-8 review, L4)
            del answers[q.id]
    kept: dict = {}
    for key in _leaf_keys(raw):
        if key in taken:
            continue
        try:
            same = _get(example, key) == _get(raw, key)
        except (KeyError, TypeError):
            same = False
        if not same:
            kept[key] = copy.deepcopy(_get(raw, key))
    for key, value in kept.items():
        problem = kept_problem(key, value)
        if problem:
            raise Refusal("adopt.not-kept", why=problem)
    try:
        target = render(answers, facts, kept)
    except AnswerError as exc:
        raise Refusal("answer.invalid", id=exc.qid, error=exc.message) from None
    # the engine's form of the edit must make exactly the file's settings, or nothing is taken
    try:
        mine = settings.validate(yaml.safe_load(target) or {} if target else {}, "settings.yaml").data
        theirs = settings.validate(raw, "settings.yaml").data
    except settings.SettingsError as exc:
        raise Refusal("settings.invalid", error=str(exc)) from None
    if mine != theirs:
        raise Refusal("adopt.not-kept", why="the engine's form of the edit would not make the same settings")
    before = values(draft.answers, facts)
    after = values(answers, facts)
    changed = [qid for qid in after if before.get(qid, _MISSING) != after[qid]]
    return Adoption(answers, kept, changed, target)


COPY_PREFIX = "settings.yaml.before-"     # the copies adopt and restore keep beside settings.yaml (gitignored)


def keep_copy(clone: Clone, why: str) -> str | None:
    """settings.yaml as it is, kept beside it before `adopt` or `restore` replaces it (DR-257, amended): byte for
    byte, written through `secret_files` locked to the user (it may hold the store's passwords), never printed. Its
    name alone is returned (None: there is no file). Refusal when it cannot be kept: then nothing is replaced."""
    from pda import secret_files

    try:
        data = clone.settings.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise Refusal("files.copy-not-kept", file="settings.yaml", why=type(exc).__name__) from None
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    name, n = f"{COPY_PREFIX}{why}-{stamp}", 2
    while (clone.root / name).exists() or (clone.root / name).is_symlink():
        name, n = f"{COPY_PREFIX}{why}-{stamp}-{n}", n + 1
    try:
        # latin-1 carries every byte through unchanged: a file that is not UTF-8 is kept as it is
        secret_files.write(clone.root / name, data.decode("latin-1"), own_folder=False, encoding="latin-1",
                           shared=False)
    except (OSError, secret_files.Unsafe) as exc:
        raise Refusal("files.copy-not-kept", file="settings.yaml", why=type(exc).__name__) from None
    return name


def put(clone: Clone, text: str | None) -> None:
    """settings.yaml written in the engine's form (locked to the user, as apply writes it), or removed when every
    value is the example's."""
    from pda import secret_files

    if text is None:
        if clone.settings.exists() or clone.settings.is_symlink():
            clone.settings.unlink()
        return
    secret_files.write(clone.settings, text, own_folder=False, encoding="utf-8")
