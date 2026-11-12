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
         "create schema planted", "set role pda", "alter role current_user superuser"]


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
        for statement in REFUSED[role] + EVERY:
            with pytest.raises((errors.InsufficientPrivilege, errors.UndefinedObject)) as refused:
                with conn.transaction():
                    conn.execute(statement)
            assert refused.type is errors.InsufficientPrivilege or statement.startswith("set role"), statement


def test_the_superusers_password_is_none_of_the_roles(test_store):
    settings = test_store.settings
    for role in MAY:
        with pytest.raises(psycopg.OperationalError):
            psycopg.connect(host=LOOPBACK, port=settings.get("ports.store_test"),
                            dbname=settings.get("store.database"), user=settings.get("store.user"),
                            password=settings.get(f"store.roles.{role}.password"), connect_timeout=10).close()
