"""The page's writes as a browser sends them, under the page's own `Referrer-Policy: no-referrer` (DR-307's open item).

The demo's first install found the connector's pairing form refused: a form's POST from a page under `no-referrer`
carries `Origin: null` (DR-307). The page's server sends `no-referrer` too, and refuses a change whose Origin is not
one of its own addresses. These tests work out the `Origin` a browser sends with each of the page's writes the way
the Fetch standard does ("append a request Origin header"), instead of setting it by hand: every write is a
`fetch()` in `web/app/src/lib/api.js`, whose mode is `cors`, so the standard's `null` (for a request whose mode is not
`cors`) never applies, and the page's real origin reaches the server. Tests that set the Origin by hand cannot see
that; these fail if the page's one way to its server ever stops being such a fetch.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from web import server
from web.tests.test_demo_local import CALLER, demo_page  # noqa: F401  (the fixture)

APP = Path(__file__).resolve().parents[1] / "app" / "src"


def _origin_of(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def browser_origin(policy: str, mode: str, method: str, page: str, target: str) -> str | None:
    """The `Origin` a browser sends with a request from `page` to `target` (None: no Origin header), after the Fetch
    standard's "append a request Origin header": a CORS-tainted request (a cross-origin `fetch()` in mode `cors`)
    carries the page's origin; else a request that is not GET or HEAD carries it, made `null` by the page's
    `Referrer-Policy` when the mode is not `cors` (a form's navigation, a `fetch()` in mode `same-origin` or
    `no-cors`); a same-origin GET or HEAD carries none."""
    page, target = _origin_of(page), _origin_of(target)
    if mode == "cors" and page != target:
        return page                                    # the response tainting is "cors"
    if method in ("GET", "HEAD"):
        return None
    if mode != "cors":
        if policy == "no-referrer":
            return "null"
        if policy in ("no-referrer-when-downgrade", "strict-origin", "strict-origin-when-cross-origin"):
            if page.startswith("https:") and not target.startswith("https:"):
                return "null"
        if policy == "same-origin" and page != target:
            return "null"
    return page


def test_the_helper_says_what_the_standard_says():
    page = "http://127.0.0.1:8080/"
    assert browser_origin("no-referrer", "navigate", "POST", page, page) == "null"      # a form: the connector's 403
    assert browser_origin("no-referrer", "same-origin", "POST", page, page) == "null"
    assert browser_origin("no-referrer", "cors", "POST", page, page) == "http://127.0.0.1:8080"
    assert browser_origin("no-referrer", "cors", "PATCH", page, page + "api/x") == "http://127.0.0.1:8080"
    assert browser_origin("no-referrer", "cors", "GET", page, page) is None
    assert browser_origin("same-origin", "navigate", "POST", page, page) == "http://127.0.0.1:8080"
    assert browser_origin("same-origin", "navigate", "POST", page, "http://rebound.example/") == "null"


def _api_source() -> str:
    return (APP / "lib" / "api.js").read_text(encoding="utf-8")


def fetch_mode() -> str:
    """The mode of the page's one `fetch()`: `fetch(path, options)` with a string path takes init's `mode` when it is
    given, `cors` when not (the Request constructor's fallback mode for a string input)."""
    source = _api_source()
    calls = re.findall(r"\bfetch\(\s*([A-Za-z_$][\w$]*)\s*,\s*([A-Za-z_$][\w$]*)\s*\)", source)
    assert calls == [("path", "options")], calls
    assert not re.search(r"\bnew\s+Request\b", source)
    given = re.findall(r"\bmode\s*[:=]\s*['\"]([a-z-]+)['\"]", source)
    return given[0] if given else "cors"


def test_every_write_of_the_page_is_the_one_fetch_and_no_form_posts():
    """The page's writes go through `api()` alone: nothing else calls fetch, makes a Request, sends a beacon or posts a
    form (each of the page's two forms stops its own submission and calls `api()`)."""
    seen = []
    for path in APP.rglob("*"):
        if path.suffix not in (".js", ".svelte") or path.name == "api.js":
            continue
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\bfetch\(|\bnew\s+Request\b|sendBeacon|XMLHttpRequest|\.submit\(\)", text), path
        for form in re.findall(r"<form\b[^>]*>", text):
            assert "method=" not in form and "action=" not in form, (path, form)
            handler = re.search(r"onsubmit=\{(\w+)\}", form)
            assert handler, (path, form)
            assert re.search(rf"function {handler.group(1)}\(event\)\s*\{{\s*event\??\.preventDefault\(\);", text), path
            seen.append(path.name)
    assert sorted(seen) == ["Chat.svelte", "ErrandForm.svelte"]
    assert fetch_mode() == "cors"


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
@pytest.mark.parametrize("method,path,body", [
    ("PATCH", CALLER, {"on": True}),
    ("POST", "/api/cards/c-AAAAAAAAAAAAAAAA/answer", {"answer": "not-this-time"}),
], ids=["a-callers-switch", "a-cards-answer"])
def test_a_write_sent_as_the_browser_sends_it_reaches_the_gateway(demo_page, host, method, path, body):  # noqa: F811
    client, gateway = demo_page()
    page = f"http://{host}:{client.port}/"
    policy = client.get("/", login=None, headers=[("Host", f"{host}:{client.port}")]).headers["referrer-policy"]
    assert policy == server.SECURITY_HEADERS["Referrer-Policy"] == "no-referrer"
    origin = browser_origin(policy, fetch_mode(), method, page, page + path.lstrip("/"))
    assert origin == f"http://{host}:{client.port}"
    reply = client.request(method, path, body=body, login=None,
                           headers=[("Host", f"{host}:{client.port}"), ("Origin", origin),
                                    ("Sec-Fetch-Site", "same-origin")])
    assert reply.status != 403, reply.json
    assert gateway.seen and gateway.seen[-1][0] == method


def test_the_null_a_form_would_send_is_still_refused(demo_page):  # noqa: F811
    """What a form's POST, or a fetch in mode `same-origin`, would carry from this page: refused before the gateway, so
    the guard is not loosened; the page's writes never send it."""
    client, gateway = demo_page()
    page = f"http://127.0.0.1:{client.port}/"
    for mode in ("navigate", "same-origin", "no-cors"):
        origin = browser_origin("no-referrer", mode, "PATCH", page, page)
        assert origin == "null"
        reply = client.patch(CALLER, {"on": True}, login=None, headers=[("Origin", origin)])
        assert reply.status == 403 and reply.json["error"] == "not-from-the-page"
    assert gateway.seen == []
