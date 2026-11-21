"""Each service's own role (DR-32), made by the store's init: the sources write the mail and
calendar tables alone, the page's server the errands alone and reads nothing of the gateway's,
the gateway reads gold alone and writes its own (its log by insert alone). Each is refused
what it must not do, in both databases; none is a superuser or may make a table. The wall (G1,
GF4, DR-243): the gateway's role cannot select any object of bronze or silver, nor the page's
errands table, however many there are."""

from __future__ import annotations

import psycopg
import pytest
from psycopg import errors

from store.db import LOOPBACK

MAY = {
    "sources": ["select count(*) from bronze.mail_messages", "delete from silver.mail where false",
                "update gold.calendar_window set events = events where false", "truncate gold.mail_messages",
                "truncate gold.calendar_occurrences", "truncate gold.people",
                "insert into gold.source_runs (kind, source, last_try) values ('mail', 'x', now())"],
    "page": ["select count(*) from errands.errands",
             "insert into errands.errands (title, source) values ('Made-up role check', 'page')"],
    "gateway": ["select count(*) from gold.mail_messages", "select count(*) from gold.calendar_occurrences",
                "select count(*) from gold.calendar_window", "select count(*) from gold.people",
                "select count(*) from gold.errands", "select count(*) from gold.source_runs",
                "select count(*) from gateway.tickets",
                "update gateway.tickets set state = state where false", "select count(*) from gateway.log"],
}
REFUSED = {
    "sources": ["update gateway.tickets set state = 'approved'", "select count(*) from gateway.tickets",
                "update gateway.contracts set version = version", "update gateway.levels set level = level",
                "insert into gateway.callers (caller_id) values ('x')", "select count(*) from errands.errands",
                "update errands.errands set title = title", "select count(*) from gateway.log",
                "select count(*) from gold.errands"],
    "page": ["select count(*) from gateway.cards", "select count(*) from gateway.tickets",
             "select count(*) from gateway.log", "update gateway.levels set level = level",
             "select count(*) from bronze.mail_messages", "select count(*) from silver.mail",
             "select count(*) from gold.mail_messages", "select count(*) from gold.errands",
             "truncate errands.errands"],
    "gateway": ["update errands.errands set title = title", "insert into bronze.mail_messages (account) values ('x')",
                "truncate silver.mail", "update gateway.log set status = status", "delete from gateway.log",
                "truncate gateway.log", "select count(*) from silver.mail", "select count(*) from bronze.mail_messages",
                "select count(*) from bronze.calendar_events", "select count(*) from errands.errands",
                "update gold.mail_messages set subject = subject", "truncate gold.people",
                "insert into gold.source_runs (kind, source, last_try) values ('mail', 'x', now())"],
}
EVERY = ["create table bronze.planted (x int)", "create table public.planted (x int)",
         "create schema planted", "set role {superuser}", "alter role current_user superuser"]


def connect(test_store, role: str, database: str):
    settings = test_store.settings
    return psycopg.connect(host=LOOPBACK, port=settings.get("ports.store_test"), dbname=database,
                           user=settings.get(f"store.roles.{role}.user"),
                           password=settings.get(f"store.roles.{role}.password"), connect_timeout=10,
                           autocommit=True)


@pytest.fixture(params=["store.database", "store.demo_database"])
def database(request, test_store):
    return test_store.settings.get(request.param)


@pytest.mark.parametrize("role", sorted(MAY))
def test_each_role_may_do_its_own_work_and_is_refused_the_rest(test_store, database, role):
    with connect(test_store, role, database) as conn:
        assert conn.execute("select rolsuper, rolcreaterole, rolcreatedb from pg_roles "
                            "where rolname = current_user").fetchone() == (False, False, False)
        for statement in MAY[role]:
            with conn.transaction(force_rollback=True):
                conn.execute(statement)
        superuser = test_store.settings.get("store.user")   # whatever the settings name it
        assert conn.execute("select count(*) from pg_roles where rolname = %s and rolsuper",
                            (superuser,)).fetchone()[0] == 1, "the superuser exists, so `set role` is a real check"
        for statement in REFUSED[role] + [e.format(superuser=superuser) for e in EVERY]:
            with pytest.raises((errors.InsufficientPrivilege, errors.UndefinedObject)) as refused:
                with conn.transaction():
                    conn.execute(statement)
            assert refused.type is errors.InsufficientPrivilege, statement


def test_the_gateway_cannot_select_any_object_of_bronze_or_silver(test_store, database):
    """GF4: every table and view of bronze and silver (and the page's errands table) is refused to the gateway's
    role, found in the store itself rather than listed here, so one added later is covered; and a select on each
    is refused in fact. A grant that comes back fails this test."""
    gateway = test_store.settings.get("store.roles.gateway.user")
    with test_store.connect(database, autocommit=True) as conn:
        below = [r[0] for r in conn.execute(
            "select n.nspname || '.' || c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
            "where c.relkind in ('r', 'v', 'm', 'p', 'f') and n.nspname in ('bronze', 'silver', 'errands') "
            "order by 1").fetchall()]
        assert {"bronze.mail_messages", "bronze.calendar_events", "silver.mail", "errands.errands"} <= set(below)
        granted = conn.execute(
            "select n.nspname from pg_namespace n where n.nspname in ('bronze', 'silver', 'errands') "
            "and has_schema_privilege(%s, n.oid, 'USAGE')", (gateway,)).fetchall()
        assert granted == [], "the gateway's role has no usage on a layer below gold"
        for name in below:
            assert not conn.execute("select has_table_privilege(%s, %s, 'SELECT')", (gateway, name)).fetchone()[0], name
    with connect(test_store, "gateway", database) as conn:
        for name in below:
            with pytest.raises(errors.InsufficientPrivilege):
                with conn.transaction():
                    conn.execute(f"select 1 from {name} limit 1")  # nosec B608  # names read from the store's own catalog


@pytest.mark.parametrize("statement", [
    "update gold.errands set title = title", "delete from gold.errands",
    "insert into gold.errands (title) values ('Made-up role check')",  # columns the view has: refused by privilege
    "truncate gold.errands",
])
def test_the_gateway_cannot_write_through_gold_errands(test_store, database, statement):
    """G1's review, L8: `gold.errands` is a view of the page's table; the gateway's role selects it, and every write
    through it is refused (a simple view is updatable, so this holds by the grant alone), in both databases."""
    with connect(test_store, "gateway", database) as conn:
        with conn.transaction(force_rollback=True):
            conn.execute("select count(*) from gold.errands")
        with pytest.raises((errors.InsufficientPrivilege, errors.WrongObjectType)) as refused:
            with conn.transaction():
                conn.execute(statement)
        # truncate on a view may be refused for its kind before its privilege; every other write, by the privilege
        assert statement.startswith("truncate") or refused.type is errors.InsufficientPrivilege, statement


def test_the_superusers_password_is_none_of_the_roles(test_store):
    settings = test_store.settings
    for role in MAY:
        with pytest.raises(psycopg.OperationalError):
            psycopg.connect(host=LOOPBACK, port=settings.get("ports.store_test"),
                            dbname=settings.get("store.database"), user=settings.get("store.user"),
                            password=settings.get(f"store.roles.{role}.password"), connect_timeout=10).close()


def test_the_development_pages_role_reaches_the_made_up_lifes_errands_alone(test_store):
    """The development page (deploy/compose.page-dev.yaml) connects as its own role: the made-up
    life's errands, and nothing at all in the user's own database, the errands included."""
    settings = test_store.settings
    with connect(test_store, "page_dev", settings.get("store.demo_database")) as conn:
        with conn.transaction(force_rollback=True):
            conn.execute("select count(*) from errands.errands")
            conn.execute("insert into errands.errands (title, source) values ('Made-up role check', 'page')")
        for statement in REFUSED["page"]:
            with pytest.raises(errors.InsufficientPrivilege):
                with conn.transaction():
                    conn.execute(statement)
    with pytest.raises(psycopg.OperationalError, match="permission denied for database"):
        connect(test_store, "page_dev", settings.get("store.database")).close()


def test_no_one_connects_to_either_database_by_default(test_store):
    """CONNECT is granted to the roles that work in a database, never to PUBLIC: a role made later,
    or one of the Ark's with no business there (the development page's, in the user's own), cannot
    even connect."""
    settings = test_store.settings
    with test_store.connect(autocommit=True) as conn:
        for database in (settings.get("store.database"), settings.get("store.demo_database")):
            acl = conn.execute("select datacl::text[] from pg_database where datname = %s", (database,)).fetchone()[0]
            assert acl and not any(entry.split("/")[0].startswith("=") and "c" in entry.split("/")[0] for entry in acl), acl
        allowed = {role: conn.execute("select has_database_privilege(%s, %s, 'connect')",
                                      (settings.get(f"store.roles.{role}.user"), settings.get("store.database"))).fetchone()[0]
                   for role in ("sources", "page", "gateway", "page_dev")}
    assert allowed == {"sources": True, "page": True, "gateway": True, "page_dev": False}
