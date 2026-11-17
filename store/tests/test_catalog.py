"""The catalog: every table and view in the store has an entry, every entry names an object that
exists (column for column), and durable tables never reference rebuilt ones by foreign key.

The store is brought up from nothing for the run (`down -v`, then `up`: store/testing.py), so
these tests are also the evidence that a fresh start makes the store with every schema.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from store import catalog

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schema"
EXPECTED = {
    "bronze.mail_messages", "silver.mail", "gold.mail_patterns",
    "bronze.calendar_events", "gold.calendar_days",
    "errands.errands",
    "gateway.callers", "gateway.contracts", "gateway.levels", "gateway.log",
    "gateway.cards", "gateway.tickets", "gateway.connector", "gateway.actions",
}


def test_catalog_files_are_well_formed():
    datasets = catalog.load()
    assert catalog.check_structure(datasets) == []
    assert {d["id"] for d in datasets} == EXPECTED
    assert {d["_file"] for d in datasets} == {"mail.yaml", "calendar.yaml", "errands.yaml", "gateway.yaml"}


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
    assert set(actual) == EXPECTED
    assert catalog.check_store(catalog.load(), actual, fks) == []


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
        conn.execute("alter table errands.errands add column day date")
        conn.execute("alter table errands.errands add foreign key (day) references gold.calendar_days (day)")
        issues = catalog.check_store(catalog.load(), catalog.objects(conn), catalog.foreign_keys(conn))
        conn.rollback()
    assert any("durable errands.errands references rebuilt gold.calendar_days" in i for i in issues)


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
