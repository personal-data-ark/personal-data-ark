"""Loading the made-up life into the demo database: twice with one seed gives identical rows,
the compose profile's loader gives the same rows as the command line's, and nothing loads into
any database but the demo's."""

from __future__ import annotations

import datetime as dt
import json

import psycopg
import pytest

from demo import files, life
from demo.__main__ import load_sql
from store import db

TABLES = ("bronze.mail_messages", "bronze.calendar_events", "errands.errands")


def rows_digest(conn) -> dict[str, tuple[int, str]]:
    out = {}
    for table in TABLES:
        out[table] = conn.execute(
            f"select count(*), md5(coalesce(string_agg(t::text, E'\\n' order by t::text), '')) from {table} t"
        ).fetchone()
    return out


def load_fresh(store, seed=7):
    rendered = files.render(life.make_life(seed, dt.date(2026, 10, 5)))
    with store.connect(store.settings.get("store.demo_database")) as conn:
        load_sql(conn, rendered["store_demo.sql"])
        return rows_digest(conn), rendered


def test_two_loads_with_one_seed_give_identical_rows(test_store):
    first, rendered = load_fresh(test_store)
    second, _ = load_fresh(test_store)
    assert first == second
    counts = json.loads(rendered["manifest.json"])["counts"]
    assert first["bronze.mail_messages"][0] == counts["messages"]
    assert first["bronze.calendar_events"][0] == counts["events"]
    assert first["errands.errands"][0] == counts["errands"]
    other, _ = load_fresh(test_store, seed=8)
    assert other != first


def test_the_rows_are_what_the_files_say(test_store):
    load_fresh(test_store)
    with test_store.connect(test_store.settings.get("store.demo_database")) as conn:
        unread = conn.execute("select count(*) from bronze.mail_messages "
                              "where folder = 'INBOX' and not ('\\Seen' = any(flags))").fetchone()[0]
        due_today = conn.execute("select count(*) from errands.errands where state = 'open' "
                                 "and due_on = date '2026-10-05'").fetchone()[0]
        recurring = conn.execute("select count(*) from bronze.calendar_events where rrule is not null").fetchone()[0]
    assert unread > 0 and due_today == 1 and recurring == 3


def plant_a_durable_errand(conn) -> int:
    """One of the user's own errands in the user's store: what a stray load would destroy."""
    conn.autocommit = True
    conn.execute("insert into errands.errands (title, source) values ('Water the made-up fern', 'page')")
    return conn.execute("select count(*) from errands.errands").fetchone()[0]


def assert_nothing_changed(conn, errands: int) -> None:
    assert conn.execute("select count(*) from errands.errands").fetchone()[0] == errands
    assert conn.execute("select count(*) from errands.errands "
                        "where title = 'Water the made-up fern'").fetchone()[0] >= 1
    assert conn.execute("select count(*) from bronze.mail_messages").fetchone()[0] == 0


@pytest.mark.parametrize("names,refusal", [
    (("store_demo", "store"), "loads only into store_demo, never into store"),
    # SQL made with stale or mistyped names that point at the user's store: the names pass,
    # the demo database's mark does not
    (("store", "mine"), "does not carry its mark"),
])
def test_the_sql_will_not_load_into_the_users_own_database(test_store, names, refusal):
    rendered = files.render(life.make_life(7, dt.date(2026, 10, 5)), *names)
    with test_store.connect(test_store.settings.get("store.database")) as conn:
        errands = plant_a_durable_errand(conn)
        with pytest.raises(psycopg.errors.RaiseException, match=refusal):
            load_sql(conn, rendered["store_demo.sql"])
        assert_nothing_changed(conn, errands)


def test_the_sql_will_not_load_into_a_demo_database_without_its_mark(test_store):
    demo_db = test_store.settings.get("store.demo_database")
    rendered = files.render(life.make_life(7, dt.date(2026, 10, 5)))
    with test_store.connect(demo_db) as conn:
        conn.autocommit = True
        conn.execute("truncate bronze.mail_messages, bronze.calendar_events, errands.errands restart identity")
        conn.execute(f"comment on database {demo_db} is null")
        try:
            with pytest.raises(psycopg.errors.RaiseException, match="does not carry its mark"):
                load_sql(conn, rendered["store_demo.sql"])
            assert conn.execute("select count(*) from bronze.mail_messages").fetchone()[0] == 0
        finally:
            mark = files.DEMO_DATABASE_MARK.replace("'", "''")
            conn.execute(f"comment on database {demo_db} is '{mark}'")


def test_the_store_marks_the_demo_database_alone(test_store):
    with test_store.connect(test_store.settings.get("store.database")) as conn:
        marks = dict(conn.execute("select datname, coalesce(shobj_description(oid, 'pg_database'), '') "
                                  "from pg_database").fetchall())
    assert marks[test_store.settings.get("store.demo_database")] == files.DEMO_DATABASE_MARK
    assert [db_ for db_, mark in marks.items() if mark == files.DEMO_DATABASE_MARK] == [
        test_store.settings.get("store.demo_database")]


def test_the_connection_helper_opens_only_the_arks_databases(test_store):
    with pytest.raises(db.StoreRefused):
        db.connect(test_store.settings, "postgres", test=True)


def test_the_compose_loader_refuses_the_users_database(test_store):
    """The compose path, with the variables a user might get wrong: deploy/.env naming the user's
    database as the demo's (the generator refuses), or stale names that pass the generator (the
    SQL's own guard refuses in psql). Run with --no-deps, so the store is left as it is."""
    with test_store.connect(test_store.settings.get("store.database")) as conn:
        errands = plant_a_durable_errand(conn)
    good = test_store.compose("--profile", "demo", "run", "--rm", "--no-deps", "demo-generate", timeout=220)
    assert good.returncode == 0
    # 1. PDA_DEMO_DATABASE set to the user's database: the generator refuses ...
    same = {"PDA_DEMO_DATABASE": "store"}
    result = test_store.compose("--profile", "demo", "run", "--rm", "--no-deps", "demo-generate",
                                timeout=220, check=False, env=same)
    assert result.returncode != 0 and "must not be the user's own database" in result.stderr + result.stdout
    # ... and even with the earlier, good SQL in the volume, psql pointed at the user's store refuses.
    result = test_store.compose("--profile", "demo", "run", "--rm", "--no-deps", "demo-load",
                                timeout=220, check=False, env=same)
    assert result.returncode != 0 and "loads only into store_demo" in result.stderr + result.stdout
    # 2. Stale names: the demo database named like the user's, the user's named otherwise.
    stale = {"PDA_DEMO_DATABASE": "store", "PDA_STORE_DATABASE": "mine"}
    result = test_store.compose("--profile", "demo", "run", "--rm", "--no-deps", "demo-generate",
                                timeout=220, check=False, env=stale)
    assert result.returncode == 0, result.stderr
    result = test_store.compose("--profile", "demo", "run", "--rm", "--no-deps", "demo-load",
                                timeout=220, check=False, env=stale)
    assert result.returncode != 0 and "does not carry its mark" in result.stderr + result.stdout
    with test_store.connect(test_store.settings.get("store.database")) as conn:
        assert_nothing_changed(conn, errands)


def test_the_compose_profile_loads_the_same_rows(test_store):
    expected, _ = load_fresh(test_store)
    with test_store.connect(test_store.settings.get("store.demo_database")) as conn:
        conn.execute("truncate bronze.mail_messages, bronze.calendar_events, errands.errands restart identity")
        conn.commit()
    # The demo's own command, as `docker compose --profile demo up` runs it: the generator in a
    # bare Python container with no network, then psql on the internal network.
    test_store.compose("--profile", "demo", "run", "--rm", "demo-load", timeout=220)
    with test_store.connect(test_store.settings.get("store.demo_database")) as conn:
        assert rows_digest(conn) == expected
