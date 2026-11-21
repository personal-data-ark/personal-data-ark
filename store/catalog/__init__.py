"""The data store's catalog: one entry for every table and view, read from store/catalog/*.yaml.

The YAML files are the source of truth for what each table holds, its grain, whether it is
rebuilt from a source or durable (the user's own, never rebuilt), what each column means, and
(G1, GF5, DR-244) who reads it and where it comes from: `read_by` names the services' roles that
may select it (the role names of store/initdb/20_roles.sh: sources, page, gateway), and `from`, on
every silver and gold entry, the objects it is built from (its lineage; an empty list for the
runner's own record). The checks here need no database: `check_structure` reads the files alone
(and holds the wall of GF1: the gateway reads gold and its own tables alone), and `check_store`
compares them with what a store holds (`objects`, `foreign_keys` and `selectable` read that from a
connection). Every table and view must have an entry, and every entry must name an object that
exists, column for column; a durable table never references a rebuilt one by foreign key; each
`from` names an object that exists; and `read_by` is exactly the roles the store's grants let select
it (schema usage and the select privilege both), no more and no fewer. The development page's role
(page_dev) is left out: it reads the page's errands table in the made-up life's database alone, which
store/tests/test_roles.py holds.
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
DATASET_KEYS = {"id", "kind", "lifecycle", "grain", "description", "refresh", "fields", "read_by", "from"}
REQUIRED = ("id", "kind", "lifecycle", "grain", "description", "fields", "read_by")
# The services' roles a catalog entry may name as its readers (store/initdb/20_roles.sh, DR-32).
ROLES = ("sources", "page", "gateway")
# The layers whose entries say what they are built from (GF5).
LINEAGE_SCHEMAS = {"silver", "gold"}
# What the gateway may read (GF1, GF4): gold, and its own tables. Bronze, silver and the page's errands table never.
GATEWAY_READS = {"gold", "gateway"}
FIELD_KEYS = {"name", "description", "null_means", "values", "example", "personal"}


@dataclass(frozen=True)
class Entry:
    id: str          # schema.name, the object's qualified name
    kind: str
    lifecycle: str
    fields: tuple[str, ...]
    file: str
    raw: dict
    read_by: tuple[str, ...] = ()
    built_from: tuple[str, ...] = ()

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
        issues += _check_reads(d, where)
    ids = {d.get("id") for d in datasets}
    for d in datasets:
        for source in d.get("from") or []:
            if source not in ids:
                issues.append(f"catalog: {d.get('_file', '?')}: {d.get('id', '?')} is built from {source}, "
                              "which has no catalog entry")
    return issues


def _check_reads(d: dict, where: str) -> list[str]:
    """`read_by` and `from` in the files themselves: known roles, lineage on silver and gold alone, and the wall
    (GF1): the gateway's role reads gold and its own tables, never bronze, silver or the errands table."""
    issues = []
    schema = d["id"].split(".")[0] if isinstance(d.get("id"), str) else ""
    readers = d.get("read_by")
    if readers is not None:
        if not isinstance(readers, list) or any(r not in ROLES for r in readers) or len(set(readers)) != len(readers):
            issues.append(f"{where}: read_by is a list of the roles {list(ROLES)}, each once")
        elif "gateway" in readers and schema not in GATEWAY_READS:
            issues.append(f"{where}: the gateway reads gold alone, never {schema} (GF1)")
    if schema in LINEAGE_SCHEMAS:
        if not isinstance(d.get("from"), list):
            issues.append(f"{where}: a {schema} entry says what it is built from (from: a list)")
    elif "from" in d:
        issues.append(f"{where}: from is for silver and gold entries alone")
    return issues


def entries(datasets: list[dict]) -> dict[str, Entry]:
    return {
        d["id"]: Entry(d["id"], d["kind"], d["lifecycle"],
                       tuple(f["name"] for f in d.get("fields") or []), d["_file"], d,
                       tuple(d.get("read_by") or ()), tuple(d.get("from") or ()))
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


# Which tables and views a role may select: the select privilege on it and usage on its schema, both (without
# either, a select is refused). The role is a bound parameter.
SELECTABLE_SQL = """
select n.nspname || '.' || c.relname
from pg_class c
join pg_namespace n on n.oid = c.relnamespace
where c.relkind in ('r', 'v', 'm', 'p', 'f')
  and n.nspname not in ('pg_catalog', 'information_schema')
  and n.nspname not like 'pg\\_toast%%' and n.nspname not like 'pg\\_temp%%'
  and has_schema_privilege(%s, n.oid, 'USAGE') and has_table_privilege(%s, c.oid, 'SELECT')
order by 1
"""


def selectable(conn, roles: dict[str, str]) -> dict[str, set[str]]:
    """qualified name -> the catalog's names of the roles (`roles`: catalog name -> the store's role name) that may
    select it, for every table and view in the store some role may select."""
    out: dict[str, set[str]] = {}
    for name, role in roles.items():
        for (obj,) in conn.execute(SELECTABLE_SQL, (role, role)).fetchall():
            out.setdefault(obj, set()).add(name)
    return out


def objects(conn) -> dict[str, tuple[str, list[str]]]:
    """qualified name -> (kind, [columns]) for every table and view in the store."""
    return {f"{s}.{n}": (kind, list(cols)) for s, n, kind, cols in conn.execute(OBJECTS_SQL).fetchall()}


def foreign_keys(conn) -> list[tuple[str, str, str]]:
    """(constraint, referencing table, referenced table) for every foreign key in the store."""
    return [tuple(row) for row in conn.execute(FOREIGN_KEYS_SQL).fetchall()]


def check_store(datasets: list[dict], actual: dict[str, tuple[str, list[str]]],
                fks: list[tuple[str, str, str]] = (), readers: dict[str, set[str]] | None = None) -> list[str]:
    """What differs between the catalog and a store: an object with no entry, an entry naming
    no object, a kind or a column that differs, a durable table referencing a rebuilt one, a
    `from` naming no object, and (given `readers`, from `selectable`) a role that may select an
    object its `read_by` does not name, or one it names that may not."""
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
    for name in sorted(cat):
        for source in cat[name].built_from:
            if source not in actual:
                issues.append(f"catalog: {name} is built from {source}, which names no table or view in the store")
    if readers is not None:
        for name in sorted(set(actual) - set(cat)):
            for role in sorted(readers.get(name, set())):
                issues.append(f"catalog: the {role} role may select {name}, which has no catalog entry")
        for name in sorted(set(cat) & set(actual)):
            granted, said = readers.get(name, set()), set(cat[name].read_by)
            for role in sorted(granted - said):
                issues.append(f"catalog: the {role} role may select {name}, but its read_by does not name it")
            for role in sorted(said - granted):
                issues.append(f"catalog: {name}'s read_by names the {role} role, which may not select it")
    return issues
