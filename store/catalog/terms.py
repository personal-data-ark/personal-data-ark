"""The catalog's semantic layer: the words a result uses, read from store/catalog/terms.yaml (G2, GF7; DR-260).

`load` reads and checks the file (each term once, its keys known, its domain one of the domains, its meaning
given, its gold columns named as `table.column`); `check` holds each column to a field the catalog describes
(store/tests/test_terms.py). `described` is the terms in plain lines, as get_details's description and the
assistant's doors give them; `full_line` is the one line a mail result at full adds after its counts, saying
which "replied" is which (GF6, DR-98, DR-104). The gateway reads this from its own mounted code at start, never
from the store (DR-13 as DR-244 amends it). PyYAML alone: nothing here touches a database.

`copy_of` is the stdlib-readable copy the code also ships, pda/terms.json (`described`'s text): the internet-facing
connector mounts no catalog and has no YAML reader, so it reads that copy (`pda.tools.shipped_terms`) to give the
same terms (DR-261). `python -m store.catalog.terms` writes it again after an edit of terms.yaml; a test holds it
equal, and the gateway refuses to start when it is not.
"""

from __future__ import annotations

import functools
import json
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

FILE = Path(__file__).resolve().parent / "terms.yaml"
COPY = Path(__file__).resolve().parents[2] / "pda" / "terms.json"
# The terms the code itself reads by name (`full_line`): a file without them is refused at start.
NEEDED = {"no reply yet": "at_full", "replied": "at_full"}
DOMAINS = ("mail", "calendar", "errands", "every")
KEYS = {"term", "domain", "means", "from", "at_full", "at_full_from"}
COLUMN = re.compile(r"^gold\.[a-z_]+\.[a-z_]+$")


class TermsError(ValueError):
    """terms.yaml is not as this module reads it (what is wrong, never a record's words: there are none)."""


@dataclass(frozen=True)
class Term:
    term: str
    domain: str
    means: str
    columns: tuple[str, ...]
    at_full: str | None = None
    at_full_columns: tuple[str, ...] = ()


def _plain(text) -> str:
    return " ".join(str(text or "").split())


def read(path: Path = FILE) -> tuple[Term, ...]:
    """The terms of a file, checked; TermsError naming what is wrong (a file that is no YAML, or not UTF-8, too:
    by the error's kind and place alone)."""
    try:
        doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except UnicodeDecodeError:
        raise TermsError("terms: the file is not UTF-8") from None
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark is not None else ""
        raise TermsError(f"terms: the file is not YAML{where}") from None
    items = doc.get("terms") if isinstance(doc, dict) else None
    if not isinstance(items, list) or not items:
        raise TermsError("terms: the file holds a list `terms`")
    out, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            raise TermsError("terms: each term is a mapping")
        name = item.get("term")
        if not isinstance(name, str) or not name.strip():
            raise TermsError("terms: each term has its words (`term`)")
        if unknown := set(item) - KEYS:
            raise TermsError(f"terms: {name}: unknown keys {sorted(unknown)}")
        if key(name) in seen:
            raise TermsError(f"terms: {name} is defined more than once")
        seen.add(key(name))
        if item.get("domain") not in DOMAINS:
            raise TermsError(f"terms: {name}: domain is one of {', '.join(DOMAINS)}")
        if not _plain(item.get("means")):
            raise TermsError(f"terms: {name} says what it means (`means`)")
        columns = item.get("from")
        if not isinstance(columns, list) or not columns or not all(isinstance(c, str) and COLUMN.match(c)
                                                                   for c in columns):
            raise TermsError(f"terms: {name}: from is a list of gold columns, each gold.table.column")
        full_columns = item.get("at_full_from") or []
        if ("at_full" in item) != ("at_full_from" in item) or not all(
                isinstance(c, str) and COLUMN.match(c) for c in full_columns):
            raise TermsError(f"terms: {name}: at_full and at_full_from come together, from gold columns")
        out.append(Term(name.strip(), item["domain"], _plain(item["means"]), tuple(columns),
                        _plain(item.get("at_full")) or None, tuple(full_columns)))
    return tuple(out)


def needs(terms: tuple[Term, ...]) -> tuple[Term, ...]:
    """The terms, once each the code reads by name (`NEEDED`) is there, with its full meaning where it needs one."""
    named = by_name(terms)
    for name, part in NEEDED.items():
        if name not in named:
            raise TermsError(f"terms: \"{name}\" is not defined, and the results use it")
        if part == "at_full" and not named[name].at_full:
            raise TermsError(f"terms: \"{name}\" has no at_full, and a mail result at full uses it")
    return terms


@functools.lru_cache(maxsize=1)
def load() -> tuple[Term, ...]:
    """The terms the code ships with (read once, at the first call: the gateway calls it at start), with every
    term the code reads by name."""
    return needs(read(FILE))


def copy_of(terms: tuple[Term, ...] | None = None) -> str:
    """pda/terms.json's text: the terms in plain lines (`described`), as JSON the standard library reads."""
    doc = {"note": "Generated from store/catalog/terms.yaml by `python -m store.catalog.terms`; do not edit (DR-261).",
           "described": described(terms)}
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def key(words: str) -> str:
    """A term's words as the tests and a result compare them: lower case, letters alone, one space apart (so
    "by week (from Monday)" and "due in the next 7 days" read as a result writes them, numbers left out)."""
    return " ".join(re.findall(r"[a-z_]+", words.lower()))


def by_name(terms: tuple[Term, ...] | None = None) -> dict[str, Term]:
    return {key(t.term): t for t in (terms if terms is not None else load())}


def check(terms: tuple[Term, ...], datasets: list[dict]) -> list[str]:
    """Each term's gold columns against the catalog: each names a field a gold entry describes."""
    fields = {f"{d['id']}.{f['name']}" for d in datasets if str(d.get("id", "")).startswith("gold.")
              for f in d.get("fields") or []}
    return [f"terms: {t.term} comes from {c}, which no gold entry of the catalog describes"
            for t in terms for c in (*t.columns, *t.at_full_columns) if c not in fields]


def described(terms: tuple[Term, ...] | None = None) -> str:
    """The terms in plain lines, for a tool's description: each term, its domain and what it means."""
    lines = ["The words a result uses (the user's catalog of terms; every count is worked out by code over all of "
             "the records of the period, the same at every level):"]
    for t in terms if terms is not None else load():
        where = "" if t.domain == "every" else f" ({t.domain})"
        lines.append(f'- "{t.term}"{where}: {t.means}'
                     + (f" In a message's own line at full: {t.at_full}" if t.at_full else ""))
    return "\n".join(lines)


def full_line(terms: tuple[Term, ...] | None = None) -> str:
    """The line a mail result at full gives after its counts, saying which "replied" is which (GF6): the counts'
    "no reply yet" is the account's flag, as at every level; a message's own state at full is its thread's."""
    named = by_name(terms)
    flag, replied = named["no reply yet"], named["replied"]
    return ("Terms: in the counts, \"no reply yet\" is " + _lower_first(flag.means)
            + " In each message's line here (at full), \"replied\" is " + replied.at_full.rstrip(".")
            + ", and \"no reply yet\" is " + flag.at_full)


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


if __name__ == "__main__":       # python -m store.catalog.terms: write pda/terms.json again from terms.yaml
    found = needs(read(FILE))
    COPY.write_text(copy_of(found), encoding="utf-8", newline="\n")
    print(f"terms: wrote pda/{COPY.name} ({len(found)} terms)")
