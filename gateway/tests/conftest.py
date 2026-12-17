"""The gateway's tests: the made-up life loaded into the tests' demo database (the `ark-test`
project's `store_demo`, which carries the demo's mark), its silver and gold rebuilt by the sources'
own code, and a gateway over it with the life's anchor as "today" and its zone. Each test makes
its own callers (fresh ids), since the log is append-only and budgets count it. The suite runs
once per theme file (P9, `names_yaml`)."""

from __future__ import annotations

import datetime as dt
import json
import secrets
import shutil
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from demo import files, life
from gateway import DOMAINS, core, rules
from gateway.scrub import Own
from pda import names
from sources import gold
from sources.mail_imap import patterns
from store import db, testing

DEMO_OWN = Own(every_calendar=True)
ANCHOR = dt.date(2026, 10, 5)      # a Monday: the made-up life's "today"
ZONE = ZoneInfo("Etc/GMT+7")
NOW = dt.datetime(2026, 10, 5, 16, 0, tzinfo=dt.timezone.utc)
ALL = "2026-08-01/2026-11-30"      # every message and the calendar around the anchor


REPO = Path(__file__).resolve().parents[2]
THEMES = {"default": None, "lighthouse": REPO / "names.lighthouse.example.yaml"}


@pytest.fixture(scope="session", params=sorted(THEMES), autouse=True)
def names_yaml(request, tmp_path_factory):
    """P9: the whole gateway suite runs twice, unchanged: with the plain default, then with a
    second theme file (the lighthouse sample) in place as the user's `names.yaml`, the file
    `names.load()` reads when nothing else is named. The gateway reads no display name today, so
    every test passes alike: the second run guards against the gateway starting to read them."""
    source = THEMES[request.param]
    with pytest.MonkeyPatch.context() as patch:
        if source is not None:
            copy = tmp_path_factory.mktemp("theme") / "names.yaml"
            shutil.copyfile(source, copy)
            patch.setattr(names, "THEME_FILE", copy)
            assert names.load().source == "names.yaml"
            assert names.load()["app.title"] == names.load(source)["app.title"]
        else:
            patch.setattr(names, "THEME_FILE", REPO / "no-theme" / "names.yaml")
            assert names.load().source == "the plain default"
        yield request.param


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
            gold.rebuild(conn, DEMO_OWN, "Etc/GMT+7", ANCHOR)
    return test_store


@pytest.fixture
def connect(life_store):
    settings = life_store.settings
    return partial(db.connect_service, settings, settings.get("store.demo_database"), test=True)


@pytest.fixture
def gateway(connect):
    # the demo's store: its one calendar is the made-up user's own events, as the demo mode says (DR-87)
    return core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE, clock=lambda: NOW, own=DEMO_OWN, bodies=True))


@pytest.fixture
def caller(connect):
    """Make a caller with fresh id: caller(mail=("basics", "ask"), ...). A domain left out is at summary with
    beyond ask, the levels these tests were written for, set here: a new caller's own default is none (DR-391),
    which a test of it gives as ("none", "ask")."""
    def make(kind: str = "outside", budget: dict | None = None, **levels):
        name = "t-" + secrets.token_hex(5)
        levels = {**{d: ("summary", "ask") for d in DOMAINS}, **levels}
        with connect() as conn:
            with conn.transaction():
                rules.add_caller(conn, name, kind=kind, budget=budget,
                                 levels={d: {"level": lv, "beyond": bd} for d, (lv, bd) in levels.items()})
        return name
    return make


# How the gateway's tests build gold over what they plant (sources.testing): as the demo's run builds it (G1).
GOLD = {"own": DEMO_OWN, "timezone": "Etc/GMT+7", "reference": ANCHOR}


def details(gateway, caller: str, session: str = "s-default", **arguments):
    arguments.setdefault("purpose", "planning the week")
    return gateway.call(caller, session, "get_details", arguments)
