"""The reference build in this process, for the conformance suite's own tests: the fixture loaded by
the demo's loader into the tests' demo database (the `pda-test` project's `store_demo`, made-up rows
alone), its silver and gold rebuilt by the sources' own code; a gateway over it in conformance mode
(the fixture's callers, a short lapse, the controls on the loopback) with a model in this process for
`ask`; its connector listener; and the real connector before it, with the conformance clients. The
made-up life is loaded back when the module is done, for the gateway's own tests.

The suite itself is run as its own process against the connector's address, as it would be against
any build: these tests import the reference build, the suite never does."""

from __future__ import annotations

import datetime as dt
import re
import sys
import threading
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from demo import files, fixture, life
from sources.calendar_ics import pipeline as calendar_pipeline
from sources.mail_imap import patterns
from store import db, testing

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "conformance" / "fixture" / "life.json"
SECRET = "made-up-connector-secret-for-the-conformance-tests"
CONTROLS_TOKEN = "made-up-conformance-token-for-tests"
ZONE = ZoneInfo(life.TZ_NAME)


def load_into(test_store, made, me_email: str, anchor: dt.date) -> None:
    sql = files.render(made)["store_demo.sql"].decode("utf-8")
    with test_store.connect(test_store.settings.get("store.demo_database"), autocommit=True) as conn:
        conn.execute(sql)
        conn.autocommit = False
        with conn.transaction():
            patterns.rebuild(conn, {"demo": {"Sent"}}, {"demo": {me_email}}, life.TZ_NAME)
            calendar_pipeline.rebuild_days(conn, life.TZ_NAME, anchor, 70, 35)


@pytest.fixture(scope="module")
def fixture_data():
    return fixture.read(FIXTURE)


@pytest.fixture(scope="module")
def fixture_store(fixture_data):
    """The tests' demo database holding the fixture (the made-up life back afterwards)."""
    yield from _fixture_store(fixture_data)


def _fixture_store(data):
    gen = testing.session_store()
    test_store = next(gen)
    made = fixture.to_life(data)
    load_into(test_store, made, made.me.email, made.anchor)
    try:
        yield test_store
    finally:
        everyday = life.make_life(7, dt.date(2026, 10, 5))
        load_into(test_store, everyday, everyday.me.email, everyday.anchor)
        with pytest.raises(StopIteration):
            next(gen)


@pytest.fixture(scope="module")
def connect(fixture_store):
    settings = fixture_store.settings
    return partial(db.connect_service, settings, settings.get("store.demo_database"), test=True)


class Model:
    """The assistant in this process: it reads the caller's records through the gateway, and answers
    with their lines and a made-up person's full name, as a careless model might: the gateway's checks
    must place it (PDA-23, PDA-58)."""

    def __init__(self, gateway, name: str):
        self.gateway, self.name = gateway, name

    def idle(self):
        return True

    def ask(self, question, purpose, today):
        from gateway import assistant_api

        read = assistant_api.read(self.gateway, "ask", {"domain": "mail", "period": "2026-09-28/2026-10-18"})
        lines = [x for x in read.splitlines() if re.match(r"^\d+\. ", x)]
        return "\n".join([f"{self.name} wrote more than once.", *lines[:6]])


def _serve(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class Reference:
    """The reference build, started: `url` the connector's address, `controls` the command for the suite."""

    def __init__(self, connect, data, tmp: Path):
        from connector.link import GatewayLink
        from connector.oauth import PROVIDERS, conformance_providers
        from connector.tests.conftest import Running
        from gateway import connector_api, conformance, core
        from gateway.scrub import Own

        callers = fixture.callers(data)
        with connect() as conn:
            conn.execute("update gateway.connector set is_on = true, closed_at = null, refused = 0, "
                         "signed_out_at = null where one")
            conn.commit()
            conformance.seed(conn, callers)
            for c in callers:          # as the fixture sets them, on, whatever an earlier run left
                conn.execute("update gateway.callers set is_on = true where caller_id = %s", (c["id"],))
            conn.commit()
        self.gateway = core.Gateway(core.Config(connect=connect, today=dt.date.fromisoformat(data["anchor"]), zone=ZONE,
                                                lapse=conformance.LAPSE, own=Own(every_calendar=True)))
        self.gateway.config.assistant = Model(self.gateway, data["people"][0]["name"])
        self.gateway.conformance = True
        ids = [c["id"] for c in callers]
        # The conformance mode serves the made-up life alone (DR-46): a gateway of that mode.
        self.door = _serve(connector_api.ConnectorListener(("127.0.0.1", 0), self.gateway, SECRET,
                                                           trusted_peers=("127.0.0.1",), callers=("claude", *ids),
                                                           mode="demo"))
        self.controls_server = _serve(conformance.ConformanceListener(("127.0.0.1", 0), self.gateway, CONTROLS_TOKEN,
                                                                      callers, data))
        token_file = tmp / "controls.token"
        token_file.write_text(CONTROLS_TOKEN, encoding="ascii")
        secret_file = tmp / "secret"
        secret_file.write_text(SECRET, encoding="ascii")
        link = GatewayLink(f"http://127.0.0.1:{self.door.server_address[1]}", secret_file)
        self.running = Running(tmp, link=link, caller="claude", providers=PROVIDERS + conformance_providers(ids))
        python = Path(sys.executable).as_posix()
        self.controls = (f"{python} -m gateway conformance --api http://127.0.0.1:{self.controls_server.server_address[1]}"
                         f" --token-file {token_file.as_posix()}")

    def __enter__(self):
        self.running.__enter__()
        self.url = self.running.public
        return self

    def __exit__(self, *exc):
        self.running.__exit__(*exc)
        for server in (self.door, self.controls_server):
            server.shutdown()
            server.server_close()


@pytest.fixture(scope="module")
def reference(connect, fixture_data, tmp_path_factory):
    with Reference(connect, fixture_data, tmp_path_factory.mktemp("reference")) as r:
        yield r
