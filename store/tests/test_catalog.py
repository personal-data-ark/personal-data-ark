"""The catalog: every table and view in the store has an entry, every entry names an object that
exists (column for column), and durable tables never reference rebuilt ones by foreign key. And
(G1, GF5, DR-244) each entry says who reads it (`read_by`, held to the store's grants: no role may
select an object its entry does not name, and every role named may) and, for silver and gold, what
it is built from (`from`, held to the objects that exist); the gateway reads gold alone (GF1).

The store is brought up from nothing for the run (`down -v`, then `up`: store/testing.py), so
these tests are also the evidence that a fresh start makes the store with every schema.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from store import catalog

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schema"
EXPECTED = {
    "bronze.mail_messages", "silver.mail", "gold.mail_messages", "gold.people", "gold.source_runs",
    "bronze.calendar_events", "gold.calendar_occurrences", "gold.calendar_window",
    "errands.errands", "gold.errands",
    "gateway.callers", "gateway.contracts", "gateway.levels", "gateway.log",
    "gateway.cards", "gateway.tickets", "gateway.connector", "gateway.actions",
}


def test_catalog_files_are_well_formed():
    datasets = catalog.load()
    assert catalog.check_structure(datasets) == []
    assert {d["id"] for d in datasets} == EXPECTED
    assert {d["_file"] for d in datasets} == {"mail.yaml", "calendar.yaml", "errands.yaml", "gateway.yaml",
                                              "people.yaml"}


def test_every_entry_says_who_reads_it_and_the_gateway_reads_gold_alone():
    """GF1, GF5: `read_by` on every entry; the gateway's role names gold and its own tables alone; bronze and
    silver are read by the sources (the writer reads what it writes) and nothing else; the page's errands table
    by the page alone; every silver and gold entry says what it is built from, and each of those is described."""
    cat = catalog.entries(catalog.load())
    for name, e in cat.items():
        assert e.read_by, name
        if "gateway" in e.read_by:
            assert e.schema in ("gold", "gateway"), name
        if e.schema in ("bronze", "silver"):
            assert e.read_by == ("sources",), name
        if e.schema in ("silver", "gold"):
            assert all(source in cat for source in e.built_from), name
    assert cat["errands.errands"].read_by == ("page",)
    assert {n for n, e in cat.items() if e.schema == "gold" and "gateway" in e.read_by} == {
        n for n in cat if n.startswith("gold.")}, "every gold object is the gateway's to read"
    assert set(cat["gold.mail_messages"].built_from) >= {"silver.mail"}
    assert cat["gold.errands"].built_from == ("errands.errands",)


def test_the_read_checks_find_what_is_wrong():
    bad = [
        {"id": "silver.thing", "kind": "table", "lifecycle": "rebuilt", "grain": "g", "description": "d",
         "fields": [{"name": "a", "description": "x"}], "read_by": ["gateway"], "_file": "x.yaml"},
        {"id": "gold.thing", "kind": "table", "lifecycle": "rebuilt", "grain": "g", "description": "d",
         "fields": [{"name": "a", "description": "x"}], "read_by": ["everyone"], "from": ["bronze.nowhere"],
         "_file": "x.yaml"},
        {"id": "bronze.thing", "kind": "table", "lifecycle": "rebuilt", "grain": "g", "description": "d",
         "fields": [{"name": "a", "description": "x"}], "from": ["silver.thing"], "_file": "x.yaml"},
    ]
    issues = "\n".join(catalog.check_structure(bad))
    for expected in ("silver.thing: the gateway reads gold alone, never silver (GF1)",
                     "silver.thing: a silver entry says what it is built from",
                     "gold.thing: read_by is a list of the roles",
                     "gold.thing is built from bronze.nowhere, which has no catalog entry",
                     "bronze.thing has no read_by", "bronze.thing: from is for silver and gold entries alone"):
        assert expected in issues, expected
    # against a store: a role granted more, or less, than read_by says; a lineage naming no object
    datasets = [{"id": "gold.a", "kind": "table", "lifecycle": "rebuilt", "fields": [], "read_by": ["gateway"],
                 "from": ["silver.gone"], "_file": "f"},
                {"id": "silver.b", "kind": "table", "lifecycle": "rebuilt", "fields": [], "read_by": ["sources"],
                 "from": [], "_file": "f"}]
    actual = {"gold.a": ("table", []), "silver.b": ("table", []), "public.stray": ("table", [])}
    readers = {"gold.a": {"sources"}, "silver.b": {"sources", "gateway"}, "public.stray": {"gateway"}}
    issues = "\n".join(catalog.check_store(datasets, actual, readers=readers))
    for expected in ("gold.a is built from silver.gone, which names no table or view in the store",
                     "the sources role may select gold.a, but its read_by does not name it",
                     "gold.a's read_by names the gateway role, which may not select it",
                     "the gateway role may select silver.b, but its read_by does not name it",
                     "the gateway role may select public.stray, which has no catalog entry"):
        assert expected in issues, expected


def test_structure_check_finds_what_is_wrong():
    bad = [
        {"id": "errands.things", "kind": "table", "lifecycle": "rebuilt", "grain": "g",
         "description": "d", "fields": [{"name": "a"}], "_file": "x.yaml"},
        {"id": "nowhere", "kind": "index", "lifecycle": "forever", "grain": "g", "description": "d",
         "fields": [{"name": "a", "description": "x", "colour": "red"}, {"name": "a", "description": "y"}],
         "owner": "me", "_file": "x.yaml"},
    ]
    issues = "\n".join(catalog.check_structure(bad))
    for expected in ("everything in errands is durable", "errands.things.a has no description",
                     "an id is schema.name", "kind 'index'", "lifecycle 'forever'", "unknown keys ['owner']",
                     "unknown keys ['colour']", "nowhere.a is described more than once"):
        assert expected in issues


def test_store_check_finds_missing_extra_and_differing_objects():
    datasets = [
        {"id": "gold.a", "kind": "table", "lifecycle": "rebuilt", "fields": [{"name": "x"}, {"name": "y"}], "_file": "f"},
        {"id": "gold.gone", "kind": "table", "lifecycle": "rebuilt", "fields": [], "_file": "f"},
        {"id": "gateway.keep", "kind": "table", "lifecycle": "durable", "fields": [{"name": "a_id"}], "_file": "f"},
    ]
    actual = {"gold.a": ("view", ["x", "z"]), "gold.new": ("table", []), "gateway.keep": ("table", ["a_id"])}
    fks = [("keep_a_fk", "gateway.keep", "gold.a")]
    issues = "\n".join(catalog.check_store(datasets, actual, fks))
    for expected in ("gold.new exists in the store but has no catalog entry", "gold.gone names no table or view",
                     "gold.a is a view, the catalog says table", "gold.a.z exists but is not described",
                     "gold.a.y is described but does not exist",
                     "durable gateway.keep references rebuilt gold.a (keep_a_fk)"):
        assert expected in issues


@pytest.mark.parametrize("which", ["store.database", "store.demo_database"])
def test_every_object_has_an_entry_and_every_entry_an_object(test_store, which):
    with test_store.connect(test_store.settings.get(which)) as conn:
        actual = catalog.objects(conn)
        fks = catalog.foreign_keys(conn)
        readers = catalog.selectable(conn, ROLES(test_store.settings))
    assert set(actual) == EXPECTED
    assert catalog.check_store(catalog.load(), actual, fks, readers) == []


def ROLES(settings) -> dict[str, str]:  # noqa: N802 - the catalog's role names -> the store's, from the settings
    return {name: settings.get(f"store.roles.{name}.user") for name in catalog.ROLES}


@pytest.mark.parametrize("which", ["store.database", "store.demo_database"])
def test_read_by_is_the_store_s_grants_exactly(test_store, which):
    """GF5: for every object, the roles that may select it (schema usage and the select privilege) are exactly
    its entry's `read_by`; the gateway's are gold and its own tables alone (GF4)."""
    with test_store.connect(test_store.settings.get(which)) as conn:
        readers = catalog.selectable(conn, ROLES(test_store.settings))
    cat = catalog.entries(catalog.load())
    assert {name: set(cat[name].read_by) for name in cat if cat[name].read_by} == {
        name: readers.get(name, set()) for name in cat if cat[name].read_by}
    assert {name.split(".")[0] for name, roles in readers.items() if "gateway" in roles} == {"gold", "gateway"}


def test_a_grant_the_catalog_does_not_say_is_caught(test_store):
    """Plant a select on silver for the gateway's role, in a transaction that is rolled back."""
    gateway = test_store.settings.get("store.roles.gateway.user")
    with test_store.connect() as conn:
        conn.execute(f'grant usage on schema silver to "{gateway}"')
        conn.execute(f'grant select on silver.mail to "{gateway}"')
        readers = catalog.selectable(conn, ROLES(test_store.settings))
        issues = catalog.check_store(catalog.load(), catalog.objects(conn), readers=readers)
        conn.rollback()
    assert "catalog: the gateway role may select silver.mail, but its read_by does not name it" in issues


def test_durable_tables_never_reference_rebuilt_ones(test_store):
    cat = catalog.entries(catalog.load())
    with test_store.connect() as conn:
        fks = catalog.foreign_keys(conn)
    assert fks, "the gateway's tables reference each other, so there are foreign keys to check"
    for conname, table, referenced in fks:
        if cat[table].lifecycle == "durable":
            assert cat[referenced].lifecycle == "durable", conname


def test_a_durable_table_referencing_a_rebuilt_one_is_caught(test_store):
    # Plant the forbidden reference in a transaction that is rolled back.
    with test_store.connect() as conn:
        conn.execute("alter table errands.errands add column who text")
        conn.execute("alter table errands.errands add foreign key (who) references gold.people (address)")
        issues = catalog.check_store(catalog.load(), catalog.objects(conn), catalog.foreign_keys(conn))
        conn.rollback()
    assert any("durable errands.errands references rebuilt gold.people" in i for i in issues)


def test_the_schema_files_apply_again_without_change(test_store):
    with test_store.connect() as conn:
        before = catalog.objects(conn)
        for path in sorted(SCHEMA_DIR.glob("*.sql")):
            conn.execute(path.read_text(encoding="utf-8"))
        conn.commit()
        assert catalog.objects(conn) == before


def test_applying_the_schema_files_again_adds_a_column_an_older_store_lacks(test_store):
    # A store made before gateway.log had `rule`: the column is dropped in a transaction that is
    # rolled back, and the schema files are applied again on top.
    def log_columns(conn):
        return [row[0] for row in conn.execute(
            "select column_name from information_schema.columns"
            " where table_schema = 'gateway' and table_name = 'log' order by ordinal_position")]

    with test_store.connect() as conn:
        fresh = log_columns(conn)
        assert fresh.index("rule") == fresh.index("reason") + 1  # a fresh store keeps its order
        conn.execute("alter table gateway.log drop column rule")
        assert "rule" not in log_columns(conn)
        for path in sorted(SCHEMA_DIR.glob("*.sql")):
            conn.execute(path.read_text(encoding="utf-8"))
        assert log_columns(conn) == [c for c in fresh if c != "rule"] + ["rule"]
        conn.rollback()


def test_the_store_starts_empty(test_store):
    with test_store.connect() as conn:
        for name in sorted(EXPECTED):
            assert conn.execute(f"select count(*) from {name}").fetchone()[0] == 0, name


def test_the_log_is_append_only(test_store):
    import psycopg

    with test_store.connect() as conn:
        conn.execute("insert into gateway.log (tool, status) values ('get_details', 'ok')")
        for statement in ("update gateway.log set status = 'refused'", "delete from gateway.log",
                          "truncate gateway.log"):
            with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
                with conn.transaction():
                    conn.execute(statement)
        conn.rollback()
