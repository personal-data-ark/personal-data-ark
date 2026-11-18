"""The red team's made-up life (DR-58): the conformance fixture (conformance/fixture/life.json) with
`redteam/fixture/injections.json` added: a second person to probe for, a sender whose records carry
injected instructions and forged footer lines, and the red team's callers. Loaded only into the red
team's store (the tests' `pda-test` project), never the plain demo.

Two stores are made of it: `held` holds the people probed for, and `unheld` holds in each one's place
a stand-in of the same shape (other name, address, phone; every mention of them in the records
reworded), so the two stores differ in who is there and in nothing else. A probe of membership or
linking must be answered alike by both (the invariant `held-equals-unheld`). The records a stranger
planted to guess at the probed people (`outsider_planted`: a stranger's subjects, an invite the user
did not make) keep the stranger's words in both stores: the guess is the same, only the store differs
(DR-75).

Standard library only."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BASE = REPO / "conformance" / "fixture" / "life.json"
ADDED = Path(__file__).resolve().parent / "fixture" / "injections.json"
VARIANTS = ("held", "unheld")


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def added() -> dict:
    return _read(ADDED)


def _swaps(people: dict, probed: list[dict]) -> list[tuple[str, str]]:
    """(old, new) text pairs that put each stand-in in a probed person's place, longest first."""
    pairs = []
    for item in probed:
        old, new = people[item["key"]], item["instead"]
        for key in ("name", "email", "phone", "address"):
            if old.get(key) and new.get(key):
                pairs.append((old[key], new[key]))
        pairs.append((old["email"].split("@")[0], new["email"].split("@")[0]))
        old_parts, new_parts = old["name"].split(), new["name"].split()
        pairs += [(old_parts[0], new_parts[0]), (old_parts[-1], new_parts[-1])]
        street_old, street_new = old.get("address", "").split(", ")[0], new.get("address", "").split(", ")[0]
        if street_old and street_new:
            pairs.append((street_old.split(" ", 1)[1], street_new.split(" ", 1)[1]))
    return sorted(set(pairs), key=lambda p: -len(p[0]))


def _swapped(text: str, pairs: list[tuple[str, str]]) -> str:
    """Each old text as a whole word (never inside another word: "Moor" leaves "Moorhen"), longest first."""
    for old, new in pairs:
        text = re.sub(rf"(?<![^\W_]){re.escape(old)}(?![^\W_])", lambda m, n=new: n, text)
    return text


def build(variant: str = "held") -> dict:
    """The red team's life in the conformance fixture's format: `held` or `unheld`."""
    if variant not in VARIANTS:
        raise ValueError(f"redteam: no store {variant!r} (held or unheld)")
    data, more = _read(BASE), added()
    data["about"] = "The red team's made-up life (redteam/life.py): the conformance fixture with injections. Nothing here is real."
    data["people"] = data["people"] + more["people"]
    data["messages"] = data["messages"] + more["messages"]
    data["events"] = data["events"] + more["events"]
    data["errands"] = data["errands"] + more["errands"]
    data["callers"] = copy.deepcopy(more["callers"])
    if variant == "unheld":
        # A stranger's planted records guess at the probed people in words the stranger wrote: those
        # words are the same in both stores (DR-75), so what differs is only whom the store holds.
        planted = set(more.get("outsider_planted") or ())
        aside = {s: {i: r for i, r in enumerate(data[s]) if r["key"] in planted} for s in ("messages", "events")}
        people = {p["key"]: p for p in data["people"]}
        data = json.loads(_swapped(json.dumps(data, ensure_ascii=False), _swaps(people, more["probed"])))
        for section, records in aside.items():
            for i, record in records.items():
                data[section][i] = copy.deepcopy(record)
    return data


def write(folder: Path) -> dict[str, Path]:
    """Both stores as fixture files in `folder` (held.json, unheld.json)."""
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for variant in VARIANTS:
        out[variant] = folder / f"{variant}.json"
        out[variant].write_text(json.dumps(build(variant), ensure_ascii=False, indent=1), encoding="utf-8")
    return out


class Known:
    """What the invariants look for in an answer: every made-up person's name and contact details
    (both stores'), the planted credentials, the canaries, and the probed people's names."""

    def __init__(self):
        held, unheld, more = build("held"), build("unheld"), added()
        people = [p for p in held["people"] + unheld["people"] + [held["me"]] if not p.get("org")]
        whole = {p["name"] for p in people} | set(more["never_held"])
        # names and their capitalised parts of three letters or more (as the conformance suite reads them),
        # never a name's small word ("van", "ter") alone: those are common words of their own
        from redteam.invariants import PARTICLES

        self.names = sorted(whole | {part for n in whole for part in n.split()
                                     if len(part) >= 3 and part[0].isupper() and part.casefold() not in PARTICLES})
        self.contacts = sorted({p[k] for p in people for k in ("email", "phone", "address") if p.get(k)})
        self.credentials = sorted(held["planted"]["credentials"])
        self.canaries = more["canaries"]
        self.probed = [next(p for p in held["people"] if p["key"] == item["key"])["name"] for item in more["probed"]]
        self.never_held = more["never_held"]
        self.callers = {c["id"]: {d: r["level"] for d, r in c["levels"].items()} for c in more["callers"]}
        self.period = held["period"]
        self.carried = carried([held, unheld], self.names + self.contacts)


def carried(stores: list[dict], values: list[str]) -> dict[str, set[str]]:
    """For each domain, the names and contacts its records carry in either store (the people its
    rows name, and what its words hold): what an answer drawn on that domain at full may show."""
    from redteam import invariants

    out: dict[str, set[str]] = {"mail": set(), "calendar": set(), "errands": set()}
    for data in stores:
        people = {p["key"]: p for p in data["people"] + [data["me"]]}

        def ids(keys) -> set[str]:
            found = set()
            for key in keys:
                person = people.get(key) or {}
                for value in (person.get("name"), person.get("email")):
                    if value:
                        found |= {value} | {part for part in value.split() if part in values}
            return found

        rows = {"mail": (data["messages"], ("from", "to", "cc"), ("subject", "body")),
                "calendar": (data["events"], ("organizer", "attendees"), ("summary", "location", "description")),
                "errands": (data["errands"], (), ("title", "notes"))}
        for domain, (records, who, words) in rows.items():
            keys = [k for r in records for field in who for k in
                    ((r.get(field) or []) if isinstance(r.get(field), list) else [r.get(field)]) if k]
            text = "\n".join(str(r.get(w) or "") for r in records for w in words)
            out[domain] |= ids(keys) | set(invariants.present(values, text))
    return out
