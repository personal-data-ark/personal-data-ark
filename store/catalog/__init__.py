"""The data store's catalog: one entry for every table and view, read from store/catalog/*.yaml.

The YAML files are the source of truth for what each table holds, its grain, whether it is
rebuilt from a source or durable (the user's own, never rebuilt), and what each column means.
The checks here need no database: `check_structure` reads the files alone, and `check_store`
compares them with what a store holds (`objects` and `foreign_keys` read that from a
connection). Every table and view must have an entry, and every entry must name an object that
exists, column for column; a durable table never references a rebuilt one by foreign key.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent

KINDS = {"table", "view"}
LIFECYCLES = {"rebuilt", "durable"}
# What a schema holds: the layers are rebuilt from the sources; errands and the gateway's own
# tables are durable.
SCHEMA_LIFECYCLE = {"bronze": "rebuilt", "silver": "rebuilt", "gold": "rebuilt",
                    "errands": "durable", "gateway": "durable"}
DATASET_KEYS = {"id", "kind", "lifecycle", "grain", "description", "refresh", "fields"}
REQUIRED = ("id", "kind", "lifecycle", "grain", "description", "fields")
FIELD_KEYS = {"name", "description", "null_means", "values", "example", "personal"}


@dataclass(frozen=True)
class Entry:
    id: str          # schema.name, the object's qualified name
    kind: str
    lifecycle: str
    fields: tuple[str, ...]
    file: str
    raw: dict

    @property
    def schema(self) -> str:
        return self.id.split(".", 1)[0]


def load(paths: list[Path] | None = None) -> list[dict]:
    """Every dataset of every catalog file, each marked with the file it came from."""
    out = []
    for path in sorted(paths or HERE.glob("*.yaml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for d in doc.get("datasets") or []:
            out.append({**d, "_file": path.name})
    return out


def check_structure(datasets: list[dict]) -> list[str]:
    """What is wrong in the files themselves: missing or unknown keys, unknown kinds, a
    lifecycle its schema does not allow, duplicated entries or columns."""
    issues: list[str] = []
    seen: set[str] = set()
    for d in datasets:
        did = d.get("id", "?")
        where = f"catalog: {d.get('_file', '?')}: {did}"
        for key in REQUIRED:
            if not d.get(key):
                issues.append(f"{where} has no {key}")
        if unknown := set(d) - DATASET_KEYS - {"_file"}:
            issues.append(f"{where} has unknown keys {sorted(unknown)}")
        if did in seen:
            issues.append(f"{where} is described more than once")
        seen.add(did)
        if not isinstance(did, str) or did.count(".") != 1:
            issues.append(f"{where}: an id is schema.name")
        elif did.split(".")[0] not in SCHEMA_LIFECYCLE:
            issues.append(f"{where}: schema {did.split('.')[0]} is not one of {sorted(SCHEMA_LIFECYCLE)}")
        elif d.get("lifecycle") != SCHEMA_LIFECYCLE[did.split(".")[0]]:
            issues.append(f"{where}: everything in {did.split('.')[0]} is {SCHEMA_LIFECYCLE[did.split('.')[0]]}")
        if d.get("kind") not in KINDS:
            issues.append(f"{where}: kind {d.get('kind')!r} is not one of {sorted(KINDS)}")
        if d.get("lifecycle") not in LIFECYCLES:
            issues.append(f"{where}: lifecycle {d.get('lifecycle')!r} is not one of {sorted(LIFECYCLES)}")
        names = []
        for f in d.get("fields") or []:
            fname = f.get("name", "?")
            names.append(fname)
            if not f.get("description"):
                issues.append(f"{where}.{fname} has no description")
            if unknown := set(f) - FIELD_KEYS:
                issues.append(f"{where}.{fname} has unknown keys {sorted(unknown)}")
            if "values" in f and not isinstance(f["values"], list):
                issues.append(f"{where}.{fname}: values is a list")
            if "personal" in f and not isinstance(f["personal"], bool):
                issues.append(f"{where}.{fname}: personal is true or false")
        for dup in sorted({n for n in names if names.count(n) > 1}):
            issues.append(f"{where}.{dup} is described more than once")
    return issues


def entries(datasets: list[dict]) -> dict[str, Entry]:
    return {
        d["id"]: Entry(d["id"], d["kind"], d["lifecycle"],
                       tuple(f["name"] for f in d.get("fields") or []), d["_file"], d)
        for d in datasets
    }


# The objects a store holds: tables, views, materialized views, partitioned and foreign tables,
# in every schema but Postgres's own, with their columns in order.
OBJECTS_SQL = """
select n.nspname, c.relname,
       case when c.relkind in ('v', 'm') then 'view' else 'table' end,
       coalesce(array_agg(a.attname::text order by a.attnum)
                filter (where a.attnum > 0 and not a.attisdropped), '{}')
from pg_class c
join pg_namespace n on n.oid = c.relnamespace
left join pg_attribute a on a.attrelid = c.oid
where c.relkind in ('r', 'v', 'm', 'p', 'f')
  and n.nspname not in ('pg_catalog', 'information_schema')
  and n.nspname not like 'pg\\_toast%' and n.nspname not like 'pg\\_temp%'
group by n.nspname, c.relname, c.relkind
order by 1, 2
"""

FOREIGN_KEYS_SQL = """
select k.conname, rn.nspname || '.' || r.relname, fn.nspname || '.' || f.relname
from pg_constraint k
join pg_class r on r.oid = k.conrelid
join pg_namespace rn on rn.oid = r.relnamespace
join pg_class f on f.oid = k.confrelid
join pg_namespace fn on fn.oid = f.relnamespace
where k.contype = 'f'
order by 1, 2
"""


def objects(conn) -> dict[str, tuple[str, list[str]]]:
    """qualified name -> (kind, [columns]) for every table and view in the store."""
    return {f"{s}.{n}": (kind, list(cols)) for s, n, kind, cols in conn.execute(OBJECTS_SQL).fetchall()}


def foreign_keys(conn) -> list[tuple[str, str, str]]:
    """(constraint, referencing table, referenced table) for every foreign key in the store."""
    return [tuple(row) for row in conn.execute(FOREIGN_KEYS_SQL).fetchall()]


def check_store(datasets: list[dict], actual: dict[str, tuple[str, list[str]]],
                fks: list[tuple[str, str, str]] = ()) -> list[str]:
    """What differs between the catalog and a store: an object with no entry, an entry naming
    no object, a kind or a column that differs, a durable table referencing a rebuilt one."""
    issues: list[str] = []
    cat = entries(datasets)
    for name in sorted(set(actual) - set(cat)):
        issues.append(f"catalog: {name} exists in the store but has no catalog entry")
    for name in sorted(set(cat) - set(actual)):
        issues.append(f"catalog: {cat[name].file}: {name} names no table or view in the store")
    for name in sorted(set(cat) & set(actual)):
        kind, columns = actual[name]
        e = cat[name]
        if kind != e.kind:
            issues.append(f"catalog: {name} is a {kind}, the catalog says {e.kind}")
        for col in columns:
            if col not in e.fields:
                issues.append(f"catalog: {name}.{col} exists but is not described")
        for col in e.fields:
            if col not in columns:
                issues.append(f"catalog: {name}.{col} is described but does not exist")
    for conname, table, referenced in fks:
        a, b = cat.get(table), cat.get(referenced)
        if a is not None and b is not None and a.lifecycle == "durable" and b.lifecycle != "durable":
            issues.append(f"catalog: durable {table} references rebuilt {referenced} ({conname})")
    return issues
