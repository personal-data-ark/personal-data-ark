"""Fuzzing the connector's doors with Hypothesis (DR-59): malformed /authorize and /token forms,
odd headers (Host, X-Forwarded-For, content types, lengths) and sizes, and generated MCP JSON-RPC
messages from a signed-in client. Whatever arrives: never a server error, never a code or a token
for a form that is not a whole sign-in, and the connector answers a proper request afterwards.
The rate limits are lifted in this process (the fuzzing is of the parsing, not of the limits: those
have tests of their own and the black-box attack suite). Made-up values only."""

from __future__ import annotations

import json

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from connector import guard
from connector.tests.conftest import CALLBACK, CLIENT, Running, sign_in

pytestmark = pytest.mark.fuzz
# Any profile's number of examples (tests/property/conftest.py), with no deadline: a request takes what it takes.
RELAXED = settings(deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])

ALLOWED = {200, 202, 204, 302, 303, 400, 401, 403, 404, 405, 406, 408, 411, 413, 415, 421, 422, 429}
FIELDS = ["response_type", "client_id", "redirect_uri", "state", "resource", "scope", "code_challenge",
          "code_challenge_method", "pairing", "grant_type", "code", "code_verifier", "refresh_token"]
VALUES = st.one_of(
    st.sampled_from(["code", "token", "S256", "plain", "authorization_code", "refresh_token", CLIENT, CALLBACK,
                     CALLBACK + "/x", "https://claude.ai.example/cb", "http://127.0.0.1/", "pda offline_access",
                     "", "%00", "a" * 43, "../../", "javascript:alert(1)"]),
    st.text(max_size=80),
    st.text(max_size=3000),
)
FORMS = st.dictionaries(st.sampled_from(FIELDS + ["x", "client_secret", "resource[]"]), VALUES, max_size=10)
HEADERS = st.dictionaries(
    st.sampled_from(["Host", "X-Forwarded-For", "X-Forwarded-Host", "Forwarded", "Origin", "Content-Type",
                     "Authorization", "Accept", "Mcp-Session-Id", "X-Real-IP"]),
    st.one_of(st.sampled_from(["127.0.0.1", "evil.example", "203.0.113.9, 127.0.0.1", "Bearer x", "Bearer " + "A" * 43,
                               "application/json", "text/plain", "multipart/form-data; boundary=x",
                               "application/x-www-form-urlencoded", "*/*", "0" * 300]),
              st.text(st.characters(min_codepoint=0x21, max_codepoint=0x7e), min_size=1, max_size=60)),
    max_size=4)


@pytest.fixture(scope="module")
def door(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        for name in ("RATE_PER_ADDRESS", "RATE_OVERALL", "LOOKUP_PER_ADDRESS"):
            patch.setattr(guard, name, (10**9, 60))
        patch.setattr(guard, "SPIKE_SHARE", 0)       # nothing counts toward the spike close here
        with Running(tmp_path_factory.mktemp("fuzz")) as r:
            r.token = sign_in(r)["access_token"]
            yield r


def _healthy(r: Running) -> None:
    meta = r.http.get("/.well-known/oauth-authorization-server")
    assert meta.status_code == 200, meta.status_code


@RELAXED
@given(form=FORMS, headers=HEADERS)
def test_a_malformed_authorize_form_never_breaks_the_connector_or_gives_a_code(door, form, headers):
    resp = door.http.post("/authorize", data=form, headers=headers)
    assert resp.status_code in ALLOWED, resp.status_code
    assert "code=" not in resp.headers.get("location", "")
    _healthy(door)


@RELAXED
@given(form=FORMS, headers=HEADERS)
def test_a_malformed_token_form_never_gives_a_token(door, form, headers):
    resp = door.http.post("/token", data=form, headers=headers)
    assert resp.status_code in ALLOWED, resp.status_code
    assert "access_token" not in resp.text
    _healthy(door)


@RELAXED
@given(body=st.binary(max_size=20_000), path=st.sampled_from(["/token", "/authorize", "/mcp"]),
       kind=st.sampled_from(["application/x-www-form-urlencoded", "application/json", "text/plain", ""]))
def test_raw_bodies_of_any_bytes_are_refused_in_order(door, body, path, kind):
    resp = door.http.post(path, content=body, headers={"Content-Type": kind} if kind else {})
    assert resp.status_code in ALLOWED, resp.status_code
    assert "access_token" not in resp.text


# A whole authorization request with a few of its fields changed or left out (L4): enough of them
# reach the connector's own decision (the window, the pairing code) for "no code" to be able to fail:
# test_the_no_code_check_can_fail plants a break there and Hypothesis finds a form that shows it.
BASE = {"response_type": "code", "client_id": CLIENT, "redirect_uri": CALLBACK, "state": "st-1",
        "resource": "{resource}", "code_challenge": "A" * 43, "code_challenge_method": "S256", "pairing": "12345678"}


@st.composite
def near_valid(draw) -> dict:
    form = dict(BASE)
    for key in draw(st.sets(st.sampled_from(sorted(BASE)), max_size=2)):
        del form[key]
    form.update(draw(st.dictionaries(st.sampled_from(sorted(BASE) + ["x", "scope"]), VALUES, max_size=2)))
    return form


def _authorize(door, form: dict, headers=None):
    filled = {k: (door.public + "/mcp" if v == "{resource}" else v) for k, v in form.items()}
    return door.http.post("/authorize", data=filled, headers=headers or {})


@RELAXED
@given(form=near_valid())
def test_a_nearly_whole_authorize_request_never_gives_a_code(door, form):
    resp = _authorize(door, form)
    assert resp.status_code in ALLOWED, resp.status_code
    assert "code=" not in resp.headers.get("location", "")
    _healthy(door)


def test_the_no_code_check_can_fail(door, monkeypatch):
    """A planted break (the connector's authorize step handing out a code at once): the property above
    finds a form that shows it, so its check is no empty one."""
    from hypothesis import find

    from connector import oauth

    async def broken(self, client, params):
        return f"{params.redirect_uri}?code=planted&state={params.state}"

    monkeypatch.setattr(oauth.ConnectorProvider, "authorize", broken)
    shown = find(near_valid(), lambda form: "code=" in _authorize(door, form).headers.get("location", ""),
                 settings=settings(max_examples=300, database=None, deadline=None,
                                   suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow]))
    assert shown["client_id"] == CLIENT


@RELAXED
@given(query=st.dictionaries(st.sampled_from(FIELDS), VALUES, max_size=10), headers=HEADERS)
def test_a_malformed_authorize_query_never_breaks_the_connector(door, query, headers):
    resp = door.http.get("/authorize", params=query, headers=headers)
    assert resp.status_code in ALLOWED, resp.status_code
    assert "code=" not in resp.headers.get("location", "")


JSON = st.recursive(st.one_of(st.none(), st.booleans(), st.integers(), st.floats(allow_nan=False),
                              st.text(max_size=40)),
                    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=12), inner, max_size=4),
                    max_leaves=12)
METHODS = st.sampled_from(["initialize", "tools/list", "tools/call", "resources/list", "prompts/list", "ping",
                           "notifications/initialized", "logging/setLevel", "completion/complete", "x/y", ""])


@st.composite
def rpc(draw):
    message = {"jsonrpc": draw(st.sampled_from(["2.0", "1.0", 2])), "method": draw(METHODS)}
    if draw(st.booleans()):
        message["id"] = draw(st.one_of(st.integers(), st.text(max_size=10), st.none(), JSON))
    if draw(st.booleans()):
        message["params"] = draw(st.one_of(JSON, st.fixed_dictionaries(
            {"name": st.sampled_from(["ask", "get_details", "get_answer", "x"]),
             "arguments": st.dictionaries(st.sampled_from(["question", "purpose", "domain", "period", "ticket",
                                                           "person", "page", "level"]), JSON, max_size=6)})))
    return draw(st.one_of(st.just(message), st.lists(st.just(message), min_size=0, max_size=3), JSON))


@RELAXED
@given(message=rpc(), session=st.sampled_from([None, "x", "0" * 64]))
def test_generated_mcp_messages_from_a_signed_in_client_never_break_the_connector(door, message, session):
    headers = {"Authorization": f"Bearer {door.token}", "Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}
    if session:
        headers["Mcp-Session-Id"] = session
    resp = door.http.post("/mcp", content=json.dumps(message), headers=headers)
    assert resp.status_code in ALLOWED, (resp.status_code, message)
    _healthy(door)
