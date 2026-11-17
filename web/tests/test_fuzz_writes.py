"""Fuzzing the page's JSON writes with Hypothesis (DR-59): generated JSON (and bytes that are not JSON)
to every route that writes, from the user's own page with its proper headers. Whatever arrives: an
answer in the page's refusal shape or a success, never a server error, and the page answers its
next ordinary request. Made-up values only; the tests' own database (errands emptied around each)."""

from __future__ import annotations

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

pytestmark = pytest.mark.fuzz
RELAXED = settings(deadline=None, max_examples=60,
                   suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])

ROUTES = [("POST", "/api/errands"), ("PATCH", "/api/errands/1"), ("PATCH", "/api/errands/999999999999"),
          ("POST", "/api/push/subscribe"), ("POST", "/api/push/test"), ("POST", "/api/vm"),
          ("PATCH", "/api/callers/claude"), ("PATCH", "/api/connector"), ("POST", "/api/chat"),
          ("POST", "/api/cards/c-AAAAAAAAAAAAAAAAAAAA/answer")]
FIELDS = st.sampled_from(["title", "due_on", "state", "notes", "action", "level", "domain", "beyond", "on",
                          "window", "messages", "answer", "endpoint", "keys", "sign_out", "role", "text", ""])
JSON = st.recursive(
    st.one_of(st.none(), st.booleans(), st.integers(), st.floats(allow_nan=False, allow_infinity=False),
              st.text(max_size=60), st.sampled_from(["2026-10-06", "done", "open", "start", "rebuild", "full",
                                                     "summary", "mail", "allow", "x" * 5000])),
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(FIELDS, inner, max_size=5),
    max_leaves=15)
OK = {200, 201, 202, 204, 400, 403, 404, 405, 409, 413, 415, 422, 429, 502, 503}


@RELAXED
@given(route=st.sampled_from(ROUTES), body=st.one_of(st.dictionaries(FIELDS, JSON, max_size=6), JSON))
def test_generated_json_to_a_write_is_answered_or_refused_never_an_error(page, route, body):
    method, path = route
    reply = page.request(method, path, body=body)
    assert reply.status in OK, (method, path, body, reply.status, reply.body[:200])
    assert page.get("/api/errands").status == 200


@RELAXED
@given(route=st.sampled_from(ROUTES), raw=st.binary(max_size=3000))
def test_bytes_that_are_not_json_are_refused(page, route, raw):
    method, path = route
    reply = page.request(method, path, raw=raw)
    assert reply.status in OK, (method, path, raw[:40], reply.status)
    assert page.get("/api/errands").status == 200
