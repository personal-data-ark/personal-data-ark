"""Sign-in by tailnet identity: the page's server admits the one login the settings name, from
its sidecar alone, and refuses every other request: none or an empty identity, another login,
two identities, no owner set, a request from anywhere but the sidecar, and a write that does
not come from the page itself."""

from __future__ import annotations

import pytest

from web import server
from web.__main__ import TargetRefused, check_target
from web.tests.conftest import OTHER, OWNER

PATHS = ["/api/session", "/api/errands", "/", "/manifest.webmanifest", "/sw.js", "/icons/icon-192.png"]


@pytest.mark.parametrize("path", PATHS)
def test_no_identity_is_refused_everywhere(page, path):
    reply = page.get(path, login=None)
    assert reply.status == 401 and reply.json["error"] == "no-identity"
    assert page.get(path, login="  ").status == 401


@pytest.mark.parametrize("path", PATHS)
def test_another_login_is_refused_everywhere(page, path):
    reply = page.get(path, login=OTHER)
    assert reply.status == 403 and reply.json["error"] == "not-the-owner"
    assert OTHER not in reply.body.decode(), "a refusal never repeats the login it was given"


def test_the_owner_is_admitted(page):
    reply = page.get("/api/session")
    assert reply.status == 200 and reply.json["owner"] == OWNER
    assert page.get("/api/session", login=OWNER.upper()).status == 200, "logins compare without ASCII case"
    assert page.get("/api/errands").status == 200


def test_two_identities_are_refused_even_with_the_owners_among_them(page):
    reply = page.get("/api/session", login=None, headers=[(server.IDENTITY_HEADER, OWNER),
                                                          (server.IDENTITY_HEADER, OTHER)])
    assert reply.status == 403
    reply = page.get("/api/session", login=None, headers=[(server.IDENTITY_HEADER, OWNER),
                                                          (server.IDENTITY_HEADER, OWNER)])
    assert reply.status == 403


def test_with_no_owner_set_nobody_is_admitted(make_page, theme):
    client = make_page(theme, owner=None)
    reply = client.get("/api/session")
    assert reply.status == 403 and reply.json["error"] == "no-owner-set"


def test_a_request_not_from_the_sidecar_is_refused(make_page, theme):
    """The identity header is believed from the sidecar alone: the owner's own login, sent from
    anywhere else (here 127.0.0.1, when the sidecar is another address), is refused."""
    client = make_page(theme, trusted_peers=("10.9.9.9",))
    for login in (OWNER, None, OTHER):
        reply = client.get("/api/session", login=login)
        assert reply.status == 403 and reply.json["error"] == "not-through-the-sidecar"


def test_the_sidecar_is_found_by_its_name(make_page, theme):
    client = make_page(theme, trusted_peers=("page-sidecar",), resolver=lambda name: ["127.0.0.1"])
    assert client.get("/api/session").status == 200
    gone = make_page(theme, trusted_peers=("page-sidecar",),
                     resolver=lambda name: (_ for _ in ()).throw(OSError("no such name")))
    assert gone.get("/api/session").status == 403, "no sidecar up: nobody is trusted"
    elsewhere = make_page(theme, trusted_peers=("page-sidecar",), resolver=lambda name: ["10.9.9.9"])
    assert elsewhere.get("/api/session").status == 403


def test_the_dev_override_trusts_any_peer_but_still_needs_the_owners_login(make_page, theme):
    client = make_page(theme, trusted_peers=("10.9.9.9",), dev=True, mode="demo")
    assert client.get("/api/session").status == 200
    assert client.get("/api/session", login=None).status == 401
    assert client.get("/api/session", login=OTHER).status == 403


@pytest.mark.parametrize("headers,status", [
    ([("Content-Type", "application/json")], 403),                                 # not the page's own header
    ([("Content-Type", "text/plain"), (server.REQUEST_HEADER, "page")], 415),      # what a form could send
    ([("Content-Type", "application/json"), (server.REQUEST_HEADER, "page"), ("Origin", "https://elsewhere.example")], 403),
    ([("Content-Type", "application/json"), (server.REQUEST_HEADER, "page"), ("Sec-Fetch-Site", "cross-site")], 403),
])
def test_a_write_must_come_from_the_page_itself(page, headers, status):
    reply = page.post("/api/errands", {"title": "Not from the page"}, headers=headers, write_headers=False)
    assert reply.status == status
    assert page.get("/api/errands").json["errands"] == []


def test_a_write_from_the_page_with_its_own_origin_is_admitted(page):
    port = page.port
    reply = page.post("/api/errands", {"title": "From the page"},
                      headers=[("Origin", f"http://127.0.0.1:{port}"), ("Sec-Fetch-Site", "same-origin")])
    assert reply.status == 201


def test_every_answer_carries_the_security_headers(page):
    for reply in (page.get("/api/session"), page.get("/api/session", login=None)):
        assert "frame-ancestors 'none'" in reply.headers["content-security-policy"]
        assert reply.headers["x-content-type-options"] == "nosniff" and reply.headers["cache-control"]


def test_the_server_writes_only_the_database_of_its_mode_with_its_mark(test_store):
    user, demo = test_store.settings.get("store.database"), test_store.settings.get("store.demo_database")
    with test_store.connect(user, autocommit=True) as conn:
        check_target(conn, mode="own", database=user, user_database=user)
        with pytest.raises(TargetRefused, match="made-up life"):
            check_target(conn, mode="demo", database=user, user_database=user)
        mark = conn.execute("select shobj_description(oid, 'pg_database') from pg_database "
                            "where datname = current_database()").fetchone()[0]
        conn.execute(f"comment on database {user} is null")
        try:
            with pytest.raises(TargetRefused, match="user's store mark"):
                check_target(conn, mode="own", database=user, user_database=user)
        finally:
            conn.execute(f"comment on database {user} is '" + mark.replace("'", "''") + "'")
    with test_store.connect(demo) as conn:
        check_target(conn, mode="demo", database=demo, user_database=user)
        with pytest.raises(TargetRefused, match="user's store mark"):
            check_target(conn, mode="own", database=demo, user_database=demo)
        with pytest.raises(TargetRefused, match="connected to"):
            check_target(conn, mode="own", database=user, user_database=user)
