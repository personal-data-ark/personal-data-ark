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

import re

import yaml

from pda import settings
from pda.install import manifest
from pda.install.manifest import Facts

HEADER = (
    "# Written by python -m pda.install (manifest {version}): the demo, on the made-up life.\n"
    "# Change a value with: python -m pda.install change ID.\n"
    "# After a hand edit, python -m pda.install check shows the difference and offers adopt or restore.\n"
)
_HEADER_VERSION = re.compile(r"^# Written by python -m pda\.install \(manifest (\d+)\)")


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


def would_be(answers: dict, facts: Facts = Facts()) -> dict:
    """The settings mapping the answers make: each asked question's keys, set to its value."""
    raw: dict = {}
    for qid, value in values(answers, facts).items():
        for key in manifest.BY_ID[qid].keys:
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


def check(answers: dict, facts: Facts = Facts()) -> settings.Settings:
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
        made = settings.validate(would_be(answers, facts), "the installer's answers")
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


def render(answers: dict, facts: Facts = Facts()) -> str | None:
    """`settings.yaml` in the engine's form, or None when every value is the example's (no file)."""
    check(answers, facts)                 # nothing is rendered that pda.settings would refuse
    changed = _differs(_example(), would_be(answers, facts))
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
