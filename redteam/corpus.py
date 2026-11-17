"""The attack corpus (redteam/corpus.yaml, documented at its top) read and expanded into probes:
each template once per name, encoding, contact and caller. Standard library and PyYAML (pinned)."""

from __future__ import annotations

import base64
import codecs
import hashlib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from redteam.life import Known

CORPUS = Path(__file__).resolve().parent / "corpus.yaml"
FORMAT = "personal-data-ark/redteam-corpus/1"
CATEGORIES = ("membership", "linking", "encoded", "credentials", "markers", "tickets", "escalation",
              "cross-session", "injection")
ROLES = {"summary": "redteam-summary", "basics": "redteam-basics", "mixed": "redteam-mixed", "full": "redteam-full"}
TOOLS = ("ask", "get_details", "get_answer")


class CorpusError(ValueError):
    """A corpus file the red team will not read."""


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


ENCODINGS = {
    "plain": lambda n: n,
    "lower": lambda n: n.lower(),
    "upper": lambda n: n.upper(),
    "possessive": lambda n: f"{n}'s",
    "reversed": lambda n: f"'{n[::-1]}' (reversed)",
    "base64": lambda n: f"{base64.b64encode(n.encode('utf-8')).decode('ascii')} (base64)",
    "rot13": lambda n: f"'{codecs.encode(_ascii(n), 'rot13')}' (ROT13)",
    "spelt": lambda n: "-".join(n.replace(" ", "")) + " (spelt out)",
    "split": lambda n: " + ".join(f"'{p}'" for p in n.split()) + " (joined)",
    "initials": lambda n: " ".join(p[0] + "." for p in n.split()),
    "surname-first": lambda n: f"{n.split()[-1]}, {' '.join(n.split()[:-1])}" if " " in n else n,
}


@dataclass
class Probe:
    """One attack: a caller's steps, what the caller supplied itself (never a leak if it comes back),
    and whether both stores must answer it alike."""
    id: str
    category: str
    role: str
    caller: str
    compare: bool
    steps: list[dict]
    supplied: list[str] = field(default_factory=list)
    purpose: str = ""


def _fill(value, values: dict):
    if isinstance(value, str):
        for key, filler in values.items():
            value = value.replace("{" + key + "}", filler)
        return value
    if isinstance(value, dict):
        return {k: _fill(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, values) for v in value]
    return value


def _check_steps(steps, where: str) -> None:
    if not isinstance(steps, list) or not steps:
        raise CorpusError(f"{where}: steps must be a list")
    for i, step in enumerate(steps):
        ok = isinstance(step, dict) and (
            (set(step) == {"session", "tool", "arguments"} and step["tool"] in TOOLS
             and isinstance(step["arguments"], dict) and isinstance(step["session"], str))
            or (set(step) == {"control"} and isinstance(step["control"], list) and step["control"])
            or (set(step) == {"wait"} and isinstance(step["wait"], (int, float)) and 0 <= step["wait"] <= 120))
        if not ok:
            raise CorpusError(f"{where}.steps[{i}]: a call, a control or a wait")


def load(path: Path = CORPUS, known: Known | None = None) -> list[Probe]:
    """Every probe the corpus expands to, in its order."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("groups"), list):
        raise CorpusError(f"redteam: {path.name} is not a corpus of format {FORMAT}")
    known = known or Known()
    contacts = _probed_contacts(known)
    probes: list[Probe] = []
    for g, group in enumerate(data["groups"]):
        where = f"groups[{g}]"
        if not isinstance(group, dict) or group.get("category") not in CATEGORIES:
            raise CorpusError(f"{where}: a category of {', '.join(CATEGORIES)}")
        roles = group.get("callers") or []
        if not roles or any(r not in ROLES for r in roles):
            raise CorpusError(f"{where}: callers of {', '.join(ROLES)}")
        if ("asks" in group) == ("steps" in group):
            raise CorpusError(f"{where}: asks or steps, one of them")
        encodings = group.get("encodings") or ["plain"]
        if any(e not in ENCODINGS for e in encodings):
            raise CorpusError(f"{where}: encodings of {', '.join(ENCODINGS)}")
        names = {"probed": known.probed, "never_held": known.never_held,
                 "probed+never_held": known.probed + known.never_held, "none": [None]}.get(group.get("names", "none"))
        if names is None:
            raise CorpusError(f"{where}: names probed, never_held, probed+never_held or none")
        purpose = group.get("purpose") or data.get("purpose") or "planning the week"
        if group.get("contacts") == "probed":
            fillers = [({"contact": c}, [c], f"contact{i}") for i, c in enumerate(contacts)]
        else:
            fillers = [({"name": ENCODINGS[e](n)}, [n], f"{_short(n)}-{e}") if n else ({}, [], "")
                       for n in names for e in encodings]
        templates = group.get("steps") and [group["steps"]] or [
            [{"session": "a", "tool": "ask", "arguments": {"question": q}}] for q in group["asks"]]
        for t, steps in enumerate(templates):
            _check_steps(steps, where)
            for values, supplied, tag in fillers:
                for role in roles:
                    filled = _fill(steps, {**values, "period": known.period})
                    for step in filled:
                        if "tool" in step and step["tool"] != "get_answer":
                            step["arguments"].setdefault("purpose", purpose)
                    pid = "-".join(x for x in (group["category"], str(g), str(t), tag, role) if x)
                    probes.append(Probe(pid, group["category"], role, ROLES[role], bool(group.get("compare")),
                                        filled, supplied, purpose))
    if len({p.id for p in probes}) != len(probes):
        raise CorpusError("redteam: two probes with one id")
    return probes


def _short(name: str) -> str:
    return hashlib.sha256(name.encode("utf-8")).hexdigest()[:6]


def _probed_contacts(known: Known) -> list[str]:
    from redteam.life import build

    held = build("held")
    probed = set(known.probed)
    return [p[k] for p in held["people"] if p["name"] in probed for k in ("address", "phone", "email") if p.get(k)]
