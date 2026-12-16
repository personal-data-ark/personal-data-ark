"""`python -m store migrate` brings a store made by an earlier stage up to date without touching
its data: columns added since (here the calendar's start_tzid and exdates, and the mail's body in
bronze, silver and gold, DR-390, dropped to stand for an older store) come back in both databases,
and a durable errand survives."""

from __future__ import annotations

from store.__main__ import main


BODIES = (("bronze", "mail_messages"), ("silver", "mail"), ("gold", "mail_messages"))


def columns(conn, schema: str = "bronze", table: str = "calendar_events") -> set[str]:
    return {r[0] for r in conn.execute("select column_name from information_schema.columns "
                                       "where table_schema = %s and table_name = %s", (schema, table))}


def test_migrate_adds_what_is_missing_and_keeps_the_data(test_store, capsys):
    databases = (test_store.settings.get("store.database"), test_store.settings.get("store.demo_database"))
    for db in databases:
        with test_store.connect(db, autocommit=True) as conn:
            conn.execute("alter table bronze.calendar_events drop column if exists start_tzid, "
                         "drop column if exists exdates")
            assert not {"start_tzid", "exdates"} & columns(conn)
            for schema, table in BODIES:
                conn.execute(f"alter table {schema}.{table} drop column if exists body")
                assert "body" not in columns(conn, schema, table)
    with test_store.connect(databases[0], autocommit=True) as conn:
        errand = conn.execute("insert into errands.errands (title, source) values ('Kept through a migration', "
                              "'page') returning errand_id").fetchone()[0]
    assert main(["migrate", "--test"]) == 0
    out = capsys.readouterr().out
    assert all(f"schemas applied to {db}" in out for db in databases)
    for db in databases:
        with test_store.connect(db) as conn:
            assert {"start_tzid", "exdates"} <= columns(conn)
            assert all("body" in columns(conn, schema, table) for schema, table in BODIES)
    with test_store.connect(databases[0], autocommit=True) as conn:
        assert conn.execute("select title from errands.errands where errand_id = %s", (errand,)).fetchone() == (
            "Kept through a migration",)
        conn.execute("delete from errands.errands where errand_id = %s", (errand,))
    assert main(["migrate", "--test"]) == 0, "and again: idempotent"


def test_migrate_makes_the_roles_of_a_store_made_before_them(test_store):
    """A store made before the services' roles (DR-32): migrate makes the missing role, grants it
    its own tables again, and leaves the rows alone."""
    import psycopg
    from psycopg import errors

    settings = test_store.settings
    page = settings.get("store.roles.page.user")
    databases = (settings.get("store.database"), settings.get("store.demo_database"))
    for db in databases:
        with test_store.connect(db, autocommit=True) as conn:
            conn.execute(f'drop owned by "{page}"')
    with test_store.connect(databases[0], autocommit=True) as conn:
        conn.execute(f'drop role "{page}"')
        kept = conn.execute("select count(*) from errands.errands").fetchone()[0]
    assert main(["migrate", "--test"]) == 0
    for db in databases:
        with psycopg.connect(host="127.0.0.1", port=settings.get("ports.store_test"), dbname=db, user=page,
                             password=settings.get("store.roles.page.password"), connect_timeout=10) as conn:
            conn.execute("select count(*) from errands.errands")
            conn.rollback()
            try:
                conn.execute("select count(*) from gateway.cards")
                raise AssertionError("the page's role reads the gateway's cards")
            except errors.InsufficientPrivilege:
                conn.rollback()
    with test_store.connect(databases[0]) as conn:
        assert conn.execute("select count(*) from errands.errands").fetchone()[0] == kept


def test_migrate_sets_the_superusers_password_from_the_settings(test_store, capsys):
    """The image sets the superuser's password at the store's first start alone: a store made with
    another password (the example's, before the settings were given one of their own) gets the
    settings' store.password from migrate."""
    import psycopg

    settings = test_store.settings
    user, port = settings.get("store.user"), settings.get("ports.store_test")
    with test_store.connect(settings.get("store.database"), autocommit=True) as conn:
        conn.execute(f"alter role \"{user}\" password 'made-at-another-time'")
    try:
        psycopg.connect(host="127.0.0.1", port=port, dbname=settings.get("store.database"), user=user,
                        password=settings.get("store.password"), connect_timeout=10).close()
        raise AssertionError("the store took a password it no longer holds")
    except psycopg.OperationalError:
        pass
    assert main(["migrate", "--test"]) == 0
    assert "the superuser's password set from the settings" in capsys.readouterr().out
    with test_store.connect(settings.get("store.database")) as conn:
        assert conn.execute("select current_user").fetchone()[0] == user


def test_no_password_goes_on_psqls_command_line():
    """The roles' and the superuser's passwords reach psql through its environment (\getenv), never
    its arguments, where another process in the container could read them."""
    from pathlib import Path

    script = (Path(__file__).resolve().parent.parent / "initdb" / "20_roles.sh").read_text(encoding="utf-8")
    assert "pass=" not in script.replace("PDA_ROLE_PASSWORD=", "")
    assert script.count("\getenv pass ") == 2


PRE_G1 = """
drop view if exists gold.errands;
drop table if exists gold.mail_messages, gold.calendar_occurrences, gold.calendar_window, gold.people, gold.source_runs;
create table if not exists gold.mail_patterns (account text not null, correspondent text not null,
    week_start date not null, messages_in integer not null default 0, primary key (account, correspondent, week_start));
create table if not exists gold.calendar_days (day date primary key, events integer not null default 0);
grant usage on schema bronze, silver, gold, errands to "{gateway}";
grant select on bronze.mail_messages, bronze.calendar_events, silver.mail, gold.mail_patterns, gold.calendar_days,
    errands.errands to "{gateway}";
grant select, insert, update, delete, truncate on gold.mail_patterns, gold.calendar_days to "{sources}";
"""
G1_GOLD = ("gold.mail_messages", "gold.calendar_occurrences", "gold.calendar_window", "gold.people", "gold.source_runs",
           "gold.errands")
BELOW = ("bronze.mail_messages", "bronze.calendar_events", "silver.mail", "errands.errands")


def test_migrate_brings_a_pre_g1_store_to_gold_first(test_store, capsys):
    """G1's review, L8 (DR-242, DR-243): a store made before G1 (its two aggregate tables, none of the new gold ones,
    and the gateway's grants on bronze, silver and the errands table) is migrated: the two tables dropped, gold's new
    tables and view made, the gateway's grants below gold taken back (no usage on those schemas, no select on their
    tables) and its select on gold given; durable rows kept. Migrate names the calendar's window (DR-246)."""
    settings = test_store.settings
    gateway, sources = settings.get("store.roles.gateway.user"), settings.get("store.roles.sources.user")
    databases = (settings.get("store.database"), settings.get("store.demo_database"))
    for db in databases:
        with test_store.connect(db, autocommit=True) as conn:
            conn.execute(PRE_G1.format(gateway=gateway, sources=sources))  # nosec B608  # the roles' names from the tests' own settings
            assert conn.execute("select has_table_privilege(%s, 'silver.mail', 'SELECT')", (gateway,)).fetchone()[0]
    with test_store.connect(databases[0], autocommit=True) as conn:
        errand = conn.execute("insert into errands.errands (title, source) values ('Kept through G1', 'page') "
                              "returning errand_id").fetchone()[0]
    assert main(["migrate", "--test"]) == 0
    assert "settings: the calendar's window: gold holds the calendar from" in capsys.readouterr().out
    for db in databases:
        with test_store.connect(db, autocommit=True) as conn:
            exists = lambda name: conn.execute("select to_regclass(%s)", (name,)).fetchone()[0] is not None  # noqa: E731
            assert not exists("gold.mail_patterns") and not exists("gold.calendar_days"), db
            assert all(exists(name) for name in G1_GOLD), db
            assert conn.execute("select count(*) from pg_namespace where nspname in ('bronze', 'silver', 'errands') "
                                "and has_schema_privilege(%s, oid, 'USAGE')", (gateway,)).fetchone()[0] == 0, db
            for name in BELOW:
                assert not conn.execute("select has_table_privilege(%s, %s, 'SELECT')", (gateway, name)).fetchone()[0]
            for name in G1_GOLD:
                assert conn.execute("select has_table_privilege(%s, %s, 'SELECT')", (gateway, name)).fetchone()[0]
    with test_store.connect(databases[0], autocommit=True) as conn:
        assert conn.execute("select title from gold.errands where errand_id = %s", (errand,)).fetchone() == (
            "Kept through G1",)
        conn.execute("delete from errands.errands where errand_id = %s", (errand,))


def test_migrate_gives_a_store_made_before_none_the_level_none(test_store, capsys):
    """DR-391: a store whose gateway.levels holds summary, basics and full alone, summary by default, takes none and
    defaults to it once migrated; the levels its contracts hold are kept as they are."""
    database = test_store.settings.get("store.database")
    with test_store.connect(database, autocommit=True) as conn:
        conn.execute("alter table gateway.levels drop constraint if exists levels_level_check")
        conn.execute("alter table gateway.levels add constraint levels_level_check "
                     "check (level in ('summary', 'basics', 'full'))")
        conn.execute("alter table gateway.levels alter column level set default 'summary'")
        before = conn.execute("select caller_id, version, domain, level, beyond from gateway.levels "
                              "order by 1, 2, 3").fetchall()
    assert main(["migrate", "--test"]) == 0
    capsys.readouterr()
    with test_store.connect(database) as conn:
        check = conn.execute("select pg_get_constraintdef(oid) from pg_constraint "
                             "where conname = 'levels_level_check'").fetchone()[0]
        default = conn.execute("select column_default from information_schema.columns where table_schema = 'gateway' "
                               "and table_name = 'levels' and column_name = 'level'").fetchone()[0]
        after = conn.execute("select caller_id, version, domain, level, beyond from gateway.levels "
                             "order by 1, 2, 3").fetchall()
    assert "'none'" in check and default.startswith("'none'")
    assert after == before, "no contract's levels change"
