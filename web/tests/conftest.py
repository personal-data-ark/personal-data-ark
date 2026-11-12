"""The page's tests: its server run in-process on 127.0.0.1 against the tests' data store (the
user's database of the `pda-test` project, which carries the user's store mark), with a made-up
owner, a pinned "today", and the loopback address standing in for the sidecar.

Every test that uses the `page` fixture runs twice: with the plain default names and with the
lighthouse sample theme copied in as a names.yaml (the P9 hook: the page's tests pass unchanged
under a second theme)."""

from __future__ import annotations

import http.client
import json
import shutil
import threading
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

import pytest

from pda import names
from store import db, testing
from web import server

REPO = Path(__file__).resolve().parents[2]
OWNER = "owner@example.org"
OTHER = "someone-else@example.org"
TODAY = "2026-10-05"  # a Monday, the made-up life's anchor
THEMES = {"default": None, "lighthouse": REPO / "names.lighthouse.example.yaml"}


@pytest.fixture(scope="session")
def test_store():
    yield from testing.session_store()


@pytest.fixture(params=sorted(THEMES))
def theme(request, tmp_path) -> names.Names:
    source = THEMES[request.param]
    if source is None:
        return names.load(REPO / "names.example.yaml")
    copy = tmp_path / "names.yaml"
    shutil.copyfile(source, copy)
    return names.load(copy)


@dataclass
class Reply:
    status: int
    body: bytes
    headers: dict

    @property
    def json(self):
        return json.loads(self.body.decode("utf-8"))


class Client:
    """Requests to the running page's server, with whatever headers a test wants (repeats too)."""

    def __init__(self, port: int):
        self.port = port

    def request(self, method: str, path: str, *, login: str | None = OWNER, body=None, headers=(),
                write_headers: bool = True, raw: bytes | None = None) -> Reply:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            sent = list(headers)
            conn.putrequest(method, path, skip_accept_encoding=True,
                            skip_host=any(key.lower() == "host" for key, _ in sent))
            if login is not None:
                sent.append((server.IDENTITY_HEADER, login))
            data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
            if write_headers and method in ("POST", "PATCH"):
                sent += [("Content-Type", "application/json"), (server.REQUEST_HEADER, server.REQUEST_VALUE)]
            if data is not None:
                sent.append(("Content-Length", str(len(data))))
            for key, value in sent:
                conn.putheader(key, value)
            conn.endheaders(data)
            resp = conn.getresponse()
            return Reply(resp.status, resp.read(), {k.lower(): v for k, v in resp.getheaders()})
        finally:
            conn.close()

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, body, **kw):
        return self.request("POST", path, body=body, **kw)

    def patch(self, path, body, **kw):
        return self.request("PATCH", path, body=body, **kw)


def start(config: server.Config):
    httpd = server.PageServer(("127.0.0.1", 0), config)
    if not config.hosts:  # the address the tests' requests are sent to stands in for the tailnet name
        port = httpd.server_address[1]  # in development, as web.__main__.page_hosts gives it
        httpd.config = replace(config, hosts=(f"127.0.0.1:{port}",) + ((f"localhost:{port}",) if config.dev else ()))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, Client(httpd.server_address[1])


@pytest.fixture
def make_page(test_store, tmp_path):
    """Start a page's server with the given changes to the tests' standard config."""
    started = []
    settings = test_store.settings
    dist = tmp_path / "dist"

    def make(shown: names.Names, **changes):
        base = server.Config(owner=OWNER, names=server.page_names(shown),
                             connect=partial(db.connect_service, settings, settings.get("store.database"), test=True),
                             mode="own", today=TODAY, trusted_peers=("127.0.0.1",), dist=dist)
        httpd, client = start(replace(base, **changes))
        started.append(httpd)
        return client

    yield make
    for httpd in started:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture
def clean_errands(test_store):
    with test_store.connect(test_store.settings.get("store.database"), autocommit=True) as conn:
        conn.execute("truncate errands.errands restart identity")
    yield
    with test_store.connect(test_store.settings.get("store.database"), autocommit=True) as conn:
        conn.execute("truncate errands.errands restart identity")


@pytest.fixture
def page(make_page, theme, clean_errands) -> Client:
    return make_page(theme)
