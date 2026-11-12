"""`python -m store migrate` brings a store made by an earlier stage up to date without touching
its data: columns added since (here the calendar's start_tzid and exdates, dropped to stand for
an older store) come back in both databases, and a durable errand survives."""

from __future__ import annotations

from store.__main__ import main


def columns(conn) -> set[str]:
    return {r[0] for r in conn.execute("select column_name from information_schema.columns "
                                       "where table_schema = 'bronze' and table_name = 'calendar_events'")}


def test_migrate_adds_what_is_missing_and_keeps_the_data(test_store, capsys):
    databases = (test_store.settings.get("store.database"), test_store.settings.get("store.demo_database"))
    for db in databases:
        with test_store.connect(db, autocommit=True) as conn:
            conn.execute("alter table bronze.calendar_events drop column if exists start_tzid, "
                         "drop column if exists exdates")
            assert not {"start_tzid", "exdates"} & columns(conn)
    with test_store.connect(databases[0], autocommit=True) as conn:
        errand = conn.execute("insert into errands.errands (title, source) values ('Kept through a migration', "
                              "'page') returning errand_id").fetchone()[0]
    assert main(["migrate", "--test"]) == 0
    out = capsys.readouterr().out
    assert all(f"schemas applied to {db}" in out for db in databases)
    for db in databases:
        with test_store.connect(db) as conn:
            assert {"start_tzid", "exdates"} <= columns(conn)
    with test_store.connect(databases[0], autocommit=True) as conn:
        assert conn.execute("select title from errands.errands where errand_id = %s", (errand,)).fetchone() == (
            "Kept through a migration",)
        conn.execute("delete from errands.errands where errand_id = %s", (errand,))
    assert main(["migrate", "--test"]) == 0, "and again: idempotent"
