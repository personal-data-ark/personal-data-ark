"""The page's server in its container, in the tests' own project: it publishes no port, believes
the identity header from its sidecar alone (here a stand-in under the sidecar's service name, on
the internal page network, with no way out), admits the owner, refuses another login and no
login, refuses even the owner's login from the store's network, keeps errands in the user's
store, and has no way out itself. The real sidecar is never started in tests: there is no
tailnet here."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

PROBE_FILE = Path(__file__).with_name("probe.compose.yaml")
OWNER = "owner@example.org"
ENV = {"PDA_PAGE_OWNER": OWNER, "PDA_PAGE_TODAY": "2026-10-05", "PDA_PAGE_MODE": "own"}   # the tests' own database


@pytest.fixture(scope="module")
def page_up(test_store):
    test_store.compose("build", "page", timeout=230)
    test_store.compose("up", "-d", "--wait", "page", env=ENV, timeout=230)
    test_store.compose("-f", str(PROBE_FILE), "--profile", "probe", "up", "-d", "--no-deps", "page-sidecar",
                       env=ENV, timeout=120)
    with test_store.connect(test_store.settings.get("store.database"), autocommit=True) as conn:
        conn.execute("truncate errands.errands restart identity")
    yield test_store
    test_store.compose("-f", str(PROBE_FILE), "--profile", "probe", "rm", "-s", "-f", "page-sidecar", "page",
                       env=ENV, timeout=120)


def ask(store, service: str, requests: list[dict], *, run: bool = False) -> list:
    """Send each request to page:8080 from inside `service`, addressed to the sidecar's tailnet name
    (the default `<page_hostname>.*.ts.net`) as `tailscale serve` passes it on; each answer's
    status and error."""
    script = (
        "import http.client, json, sys\n"
        f"for r in json.loads({json.dumps(json.dumps(requests))}):\n"
        "    try:\n"
        "        c = http.client.HTTPConnection('page', 8080, timeout=5)\n"
        "        body = json.dumps(r['body']).encode() if r.get('body') is not None else None\n"
        "        headers = {'Host': 'pda-page.example-tailnet.ts.net', **r.get('headers', {})}\n"
        "        c.request(r.get('method', 'GET'), r['path'], body=body, headers=headers)\n"
        "        resp = c.getresponse(); data = resp.read()\n"
        "        try: error = json.loads(data).get('error')\n"
        "        except Exception: error = None\n"
        "        print(json.dumps([resp.status, error]))\n"
        "    except OSError as exc:\n"
        "        print(json.dumps(['unreachable', type(exc).__name__]))\n")
    files = ["-f", str(PROBE_FILE), "--profile", "probe"]
    if run:
        args = [*files, "run", "--rm", "--no-deps", "--entrypoint", "python", service, "-c", script]
    else:
        args = [*files, "exec", "-T", service, "python", "-c", script]
    out = store.compose(*args, env=ENV, timeout=120).stdout
    return [json.loads(line) for line in out.splitlines() if line.startswith("[")]


def login(name):
    return {"Tailscale-User-Login": name}


WRITE = {"Content-Type": "application/json", "X-Ark-Request": "page"}


def test_through_the_sidecar_the_owner_is_admitted_and_no_one_else(page_up):
    answers = ask(page_up, "page-sidecar", [
        {"path": "/api/session", "headers": login(OWNER)},
        {"path": "/api/session", "headers": login("someone-else@example.org")},
        {"path": "/api/session"},
        {"path": "/", "headers": login("someone-else@example.org")},
        {"path": "/api/session", "headers": {**login(OWNER), "Host": "rebound.example"}},
    ])
    assert answers == [[200, None], [403, "not-the-owner"], [401, "no-identity"], [403, "not-the-owner"],
                       [403, "not-this-host"]]


def test_from_the_stores_network_even_the_owners_login_is_refused(page_up):
    answers = ask(page_up, "probe-store-side", [
        {"path": "/api/session", "headers": login(OWNER)},
        {"method": "POST", "path": "/api/errands", "headers": {**login(OWNER), **WRITE}, "body": {"title": "x"}},
    ], run=True)
    assert answers == [[403, "not-through-the-sidecar"], [403, "not-through-the-sidecar"]]


def test_errands_through_the_sidecar_land_in_the_users_store(page_up):
    answers = ask(page_up, "page-sidecar", [
        {"method": "POST", "path": "/api/errands", "headers": {**login(OWNER), **WRITE},
         "body": {"title": "pick up dry cleaning", "due_on": "2026-10-09"}},
        {"method": "PATCH", "path": "/api/errands/1", "headers": {**login(OWNER), **WRITE}, "body": {"state": "done"}},
    ])
    assert answers == [[201, None], [200, None]]
    with page_up.connect(page_up.settings.get("store.database")) as conn:
        assert conn.execute("select title, due_on::text, state from errands.errands").fetchall() == [
            ("pick up dry cleaning", "2026-10-09", "done")]


def test_the_page_server_publishes_nothing_and_has_no_way_out(page_up):
    ports = page_up.compose("port", "page", "8080", check=False, env=ENV)
    assert ports.returncode != 0 or not ports.stdout.strip(), "no port published"
    probe = ("import socket\n"
             "for host, port in [('example.org', 443), ('host.docker.internal', 443), ('host.docker.internal', 5432)]:\n"
             "    try:\n"
             "        socket.create_connection((host, port), 3).close(); print('reached', host, port)\n"
             "    except OSError:\n"
             "        print('no route to', host, port)\n")
    out = page_up.compose("exec", "-T", "page", "python", "-c", probe, env=ENV, timeout=60).stdout
    assert "reached" not in out and out.count("no route to") == 3, out
