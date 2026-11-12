"""The gateway's tests: the made-up life loaded into the tests' demo database (the `pda-test`
project's `store_demo`, which carries the demo's mark), its silver and gold rebuilt by the sources'
own code, and a gateway over it with the life's anchor as "today" and its zone. Each test makes
its own callers (fresh ids), since the log is append-only and budgets count it."""

from __future__ import annotations

import datetime as dt
import json
import secrets
from functools import partial
from zoneinfo import ZoneInfo

import pytest

from demo import files, life
from gateway import core, rules
from sources.calendar_ics import pipeline as calendar_pipeline
from sources.mail_imap import patterns
from store import db, testing

ANCHOR = dt.date(2026, 10, 5)      # a Monday: the made-up life's "today"
ZONE = ZoneInfo("Etc/GMT+7")
NOW = dt.datetime(2026, 10, 5, 16, 0, tzinfo=dt.timezone.utc)
ALL = "2026-08-01/2026-11-30"      # every message and the calendar around the anchor


@pytest.fixture(scope="session")
def test_store():
    yield from testing.session_store()


@pytest.fixture(scope="session")
def made():
    return life.make_life(7, ANCHOR)


@pytest.fixture(scope="session")
def people(made):
    """people.json as the made-up life writes it: the person and every contact."""
    return json.loads(files.render(made)["people.json"])


@pytest.fixture(scope="session")
def life_store(test_store, made):
    """The tests' demo database holding the made-up life, silver and gold included."""
    settings = test_store.settings
    sql = files.render(made)["store_demo.sql"].decode("utf-8")
    with test_store.connect(settings.get("store.demo_database"), autocommit=True) as conn:
        conn.execute(sql)
        conn.autocommit = False
        with conn.transaction():
            patterns.rebuild(conn, {"demo": {"Sent"}}, {"demo": {made.me.email}}, "Etc/GMT+7")
            calendar_pipeline.rebuild_days(conn, "Etc/GMT+7", ANCHOR, 70, 35)
    return test_store


@pytest.fixture
def connect(life_store):
    settings = life_store.settings
    return partial(db.connect_service, settings, settings.get("store.demo_database"), test=True)


@pytest.fixture
def gateway(connect):
    return core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE, clock=lambda: NOW))


@pytest.fixture
def caller(connect):
    """Make a caller with fresh id: caller(mail=("basics", "ask"), ...)."""
    def make(kind: str = "outside", budget: dict | None = None, **levels):
        name = "t-" + secrets.token_hex(5)
        with connect() as conn:
            with conn.transaction():
                rules.add_caller(conn, name, kind=kind, budget=budget,
                                 levels={d: {"level": lv, "beyond": bd} for d, (lv, bd) in levels.items()})
        return name
    return make


def details(gateway, caller: str, session: str = "s-default", **arguments):
    arguments.setdefault("purpose", "planning the week")
    return gateway.call(caller, session, "get_details", arguments)
