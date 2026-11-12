"""Each service's own role (DR-32), made by the store's init: the sources write the mail and
calendar tables alone, the page's server the errands alone and reads nothing of the gateway's,
the gateway reads the domain tables and writes its own (its log by insert alone). Each is refused
what it must not do, in both databases; none is a superuser or may make a table."""

from __future__ import annotations

import psycopg
import pytest
from psycopg import errors

from store.db import LOOPBACK

MAY = {
    "sources": ["select count(*) from bronze.mail_messages", "delete from silver.mail where false",
                "update gold.calendar_days set day = day where false", "truncate gold.mail_patterns"],
    "page": ["select count(*) from errands.errands",
             "insert into errands.errands (title, source) values ('Made-up role check', 'page')"],
    "gateway": ["select count(*) from silver.mail", "select count(*) from bronze.calendar_events",
                "select count(*) from errands.errands", "select count(*) from gateway.tickets",
                "update gateway.tickets set state = state where false", "select count(*) from gateway.log"],
}
REFUSED = {
    "sources": ["update gateway.tickets set state = 'approved'", "select count(*) from gateway.tickets",
                "update gateway.contracts set version = version", "update gateway.levels set level = level",
                "insert into gateway.callers (caller_id) values ('x')", "select count(*) from errands.errands",
                "update errands.errands set title = title", "select count(*) from gateway.log"],
    "page": ["select count(*) from gateway.cards", "select count(*) from gateway.tickets",
             "select count(*) from gateway.log", "update gateway.levels set level = level",
             "select count(*) from bronze.mail_messages", "select count(*) from silver.mail",
             "truncate errands.errands"],
    "gateway": ["update errands.errands set title = title", "insert into bronze.mail_messages (account) values ('x')",
                "truncate silver.mail", "update gateway.log set status = status", "delete from gateway.log",
                "truncate gateway.log"],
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
