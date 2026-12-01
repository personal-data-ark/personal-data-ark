"""The sign-in in real browsers (docs/designs/browser-sign-in-test.md; DR-313, DR-333): Chromium and Firefox, driven
by Playwright, against the connector as its tests run it (conftest.Running, before the fake gateway link), from the
first `GET /authorize` to the client's callback. Every header the browser sends is the browser's own: the test never
sets one. The first outing's blocker (#15: the pairing form under `Referrer-Policy: no-referrer`, posted with
`Origin: null` and refused) is what this exists to catch, and one test puts that policy back to show it would have.

The browser never leaves 127.0.0.1: it is launched with a proxy that goes nowhere (127.0.0.1:9) for every address
but loopback, so a request anywhere else fails inside the browser. (Playwright's `page.route` alone would not hold
it: it does not see the request a redirect leads to, and the callback is a redirect.) The client's callback
(claude.ai's) is read from the browser's own request for it, which fails there, unanswered. Marked `browser`: skipped, saying why, where Playwright or its
browsers are not installed (`pip install -r requirements-browser.txt`, then `python -m playwright install chromium
firefox`). Made-up values only."""

from __future__ import annotations

from urllib.parse import parse_qs, urlencode, urlparse

import pytest

from connector.tests.conftest import CALLBACK, CLIENT, Running, pkce
from connector.tests.test_oauth import mcp_post

pytestmark = pytest.mark.browser

BROWSERS = ("chromium", "firefox")
WAIT_MS = 20_000              # the waiting page's own refresh is three seconds; a slow runner has room
WRONG = "11112222"            # made up: never the fake link's pairing code
NOWHERE = {"server": "http://127.0.0.1:9", "bypass": "127.0.0.1"}   # every other address fails in the browser


@pytest.fixture(scope="module")
def playwright():
    sync = pytest.importorskip("playwright.sync_api", reason="Playwright is not installed: pip install -r "
                                                             "requirements-browser.txt")
    with sync.sync_playwright() as p:
        yield p


@pytest.fixture(params=BROWSERS)
def browser(request, playwright):
    try:
        launched = getattr(playwright, request.param).launch(proxy=NOWHERE)
    except Exception as exc:                 # noqa: BLE001 (the browser's build is not downloaded here)
        pytest.skip(f"{request.param} is not installed for Playwright ({type(exc).__name__}): "
                    f"python -m playwright install {request.param}")
    yield launched
    launched.close()


@pytest.fixture
def running(tmp_path):
    with Running(tmp_path) as r:
        yield r


class Tab:
    """One browser tab on the connector: every request the browser sends recorded, the connector's with the headers
    it sent, the client's callback by its address, and any other address apart (it failed at the proxy)."""

    def __init__(self, browser, r: Running):
        self.r = r
        self.context = browser.new_context()
        self.page = self.context.new_page()
        self.sent: list[tuple[str, str, dict]] = []      # (method, url, the headers the browser sent)
        self.back: list[str] = []                         # the callback's addresses, as the browser asked them
        self.left: list[str] = []                         # any other address it tried
        self.page.on("request", self._sent)

    def _sent(self, request) -> None:
        url = request.url
        if url.startswith(self.r.public + "/"):
            self.sent.append((request.method, url, request.all_headers()))
        elif url.split("?", 1)[0] == CALLBACK:
            self.back.append(url)
        else:
            self.left.append(url)

    def posts(self) -> list[dict]:
        return [headers for method, url, headers in self.sent if method == "POST" and url.endswith("/authorize")]

    def close(self) -> None:
        self.context.close()


@pytest.fixture
def tab(browser, running):
    t = Tab(browser, running)
    yield t
    t.close()
    assert t.left == [], "the browser asks for nothing but the connector and the client's callback"


def _open(tab: Tab, state: str = "st-browser") -> tuple[str, str]:
    """The user's Open sign-ins (the fake link's window), then the client's first request, with no pairing code, as
    claude.ai's is: the browser lands on the pairing form. The PKCE verifier and the state sent."""
    tab.r.link.window = 300
    verifier, challenge = pkce()
    query = {"response_type": "code", "client_id": CLIENT, "redirect_uri": CALLBACK, "state": state,
             "resource": tab.r.public + "/mcp", "code_challenge": challenge, "code_challenge_method": "S256"}
    tab.page.goto(tab.r.public + "/authorize?" + urlencode(query))
    return verifier, state


def _type(tab: Tab, code: str) -> None:
    """The user types the code into the form and presses its button: the browser posts it, its own way."""
    tab.page.fill("input[name=pairing]", code)
    with tab.page.expect_navigation():
        tab.page.click("button")


def test_the_whole_sign_in_in_a_real_browser(tab):
    r = tab.r
    verifier, state = _open(tab)
    assert "/authorize/pair?" in tab.page.url and tab.page.locator("input[name=pairing]").count() == 1
    _type(tab, r.link.pairing)
    post = tab.posts()[-1]
    # the browser's own values, never set by the test: the form posts with the connector's own origin
    assert post.get("origin") == r.public, post
    if "sec-fetch-site" in post:
        assert post["sec-fetch-site"] == "same-origin", post
    # the waiting page shows the card's code, as the user compares it on Approvals
    assert "/authorize/wait?" in tab.page.url
    card = r.link.consents[-1]
    assert card["code"] in tab.page.content() and card["client"] == CLIENT and card["redirect"] == CALLBACK
    r.link.cards[card["card"]] = "approved"                  # the user's Allow, on the page
    # the waiting page's own meta refresh takes the browser on (the test reloads nothing), to the callback
    with tab.page.expect_request(lambda req: req.url.startswith(CALLBACK + "?"), timeout=WAIT_MS):
        pass
    back = parse_qs(urlparse(tab.back[-1]).query)
    assert back["state"] == [state] and back["code"][0]
    # the code exchanged as a client's server would; the token is the caller's, and the MCP endpoint takes it
    token = r.http.post("/token", data={"grant_type": "authorization_code", "code": back["code"][0],
                                        "redirect_uri": CALLBACK, "client_id": CLIENT, "code_verifier": verifier,
                                        "resource": r.public + "/mcp"})
    assert token.status_code == 200, token.text
    access = token.json()["access_token"]
    assert r.store.token(access, "access")["caller"] == "claude"
    assert mcp_post(r, access).status_code == 200 and mcp_post(r).status_code == 401


def test_under_no_referrer_the_form_posts_origin_null_and_is_refused(tab):
    """#15, put back: the pairing form served under `Referrer-Policy: no-referrer` (the one header patched, in the
    browser's own response), and the browser posts it with `Origin: null`, which the guard refuses. If a browser
    ever stops sending `null` here, this says so rather than passing silently."""
    def no_referrer(route):
        response = route.fetch()
        headers = {**response.headers, "referrer-policy": "no-referrer"}
        route.fulfill(response=response, headers=headers)

    tab.page.route(tab.r.public + "/authorize/pair*", no_referrer)
    tab.r.link.window = 300
    verifier, challenge = pkce()
    query = {"response_type": "code", "client_id": CLIENT, "redirect_uri": CALLBACK, "state": "st-null",
             "resource": tab.r.public + "/mcp", "code_challenge": challenge, "code_challenge_method": "S256"}
    # the form's address asked first, so the browser opens it itself (a route does not see a redirect's request)
    pair = tab.r.http.get("/authorize?" + urlencode(query)).headers["location"]
    tab.page.goto(pair if pair.startswith("http") else tab.r.public + pair)
    assert tab.page.locator("input[name=pairing]").count() == 1
    tab.page.fill("input[name=pairing]", tab.r.link.pairing)
    with tab.page.expect_response(lambda resp: resp.request.method == "POST") as answer:
        tab.page.click("button")
    assert tab.posts()[-1].get("origin") == "null", tab.posts()[-1]
    assert answer.value.status == 403
    assert tab.r.link.consents == [], "no card raised"


def test_a_wrong_code_is_said_and_five_close_the_window(tab):
    r = tab.r
    _open(tab)
    _type(tab, WRONG)
    assert "That code did not match" in tab.page.content() and r.link.consents == []
    for _ in range(4):
        _type(tab, WRONG)
    assert r.link.window == 0 and r.link.consents == []
    _open_shut(tab)


def _open_shut(tab: Tab) -> None:
    verifier, challenge = pkce()
    query = {"response_type": "code", "client_id": CLIENT, "redirect_uri": CALLBACK, "state": "st-shut",
             "resource": tab.r.public + "/mcp", "code_challenge": challenge, "code_challenge_method": "S256"}
    tab.page.goto(tab.r.public + "/authorize?" + urlencode(query))
    assert "Not open for sign-ins" in tab.page.content()
    assert tab.page.locator("input[name=pairing]").count() == 0


def test_with_sign_ins_shut_the_page_says_so_and_raises_no_card(tab):
    tab.r.link.window = 0
    _open_shut(tab)
    assert tab.r.link.consents == []
