"""The mock AI's page in real browsers (docs/designs/mock-ai-page.md, section 7; DR-310, DR-334): Chromium and
Firefox, by Playwright, as in connector/tests/test_browser_sign_in.py (its fixtures: loopback alone). The page opened
with its key, the sign-in done through the connector's own form from the page's Sign in, a step sent and asked
again, and an answer carrying markup shown as text, never run. Marked `browser`. Made-up values only."""

from __future__ import annotations

import socket
import threading

import pytest

from connector.tests.test_browser_sign_in import browser, playwright  # noqa: F401 (the fixtures)
from demo import mockai, narrate
from demo.tests.fake_ark import FakeArk
from pda.install import engine

pytestmark = pytest.mark.browser

KEY = "browser-page-key-made-up-5R8T"
TOKEN = "mockai-browser-marker-access"         # made up
PLANTED = '<script>window.__planted = 1</script><img src=x onerror="window.__planted = 2">'


def _serve(clone, port: int = 0):
    server, page = mockai.serve(clone, port, KEY, lambda text: None)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    return server, page


@pytest.fixture
def clone(tmp_path, monkeypatch):
    root = tmp_path / "clone"
    (root / "build" / "install").mkdir(parents=True)
    monkeypatch.setattr(narrate, "ROOT", root)
    return engine.Clone(root)


def test_an_answer_carrying_markup_is_shown_as_text_and_ask_again_compares(browser, clone, monkeypatch):  # noqa: F811
    monkeypatch.setattr(narrate, "ready", lambda c: "http://127.0.0.1:7499")
    narrate.keep_tokens(clone, {"access_token": TOKEN, "refresh_token": TOKEN + "-r", "expires_in": 3600})
    ark = FakeArk()
    real = ark.answer
    monkeypatch.setattr(ark, "answer", lambda *a: PLANTED + "\n" + real(*a))
    monkeypatch.setattr(narrate, "SESSION", ark.session)
    server, _ = _serve(clone)
    port = server.server_address[1]
    context = browser.new_context()
    try:
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"http://127.0.0.1:{port}/#key={KEY}")
        page.wait_for_selector("text=Signed in as claude.")
        assert "#key=" not in page.url, "the key is taken off the address bar"
        page.click("text=Who wrote to me this week?")
        card = page.locator(".answer").first
        card.wait_for()
        assert PLANTED in card.locator(".text").inner_text(), "the markup, shown as its own text"
        assert page.evaluate("window.__planted") is None, "never run"
        assert page.locator("script").count() == 1 and page.locator(".answer img").count() == 0
        assert "Level used: summary" in card.locator(".crossed").inner_text()
        card.locator("text=Ask again").click()
        page.locator(".answer").nth(1).wait_for()          # (no wait_for_function: the page's CSP forbids eval)
        assert "the same as the last answer" in page.locator(".answer").first.locator(".compare").inner_text()
        page.reload()                                         # the key kept for this tab alone
        page.wait_for_selector("text=Signed in as claude.")
        assert errors == []
    finally:
        context.close()
        server.shutdown()
        server.server_close()


def test_a_tab_without_the_key_drives_nothing(browser, clone, monkeypatch):  # noqa: F811
    monkeypatch.setattr(narrate, "ready", lambda c: "http://127.0.0.1:7499")
    ark = FakeArk()
    monkeypatch.setattr(narrate, "SESSION", ark.session)
    server, _ = _serve(clone)
    context = browser.new_context()
    try:
        page = context.new_page()
        page.goto(f"http://127.0.0.1:{server.server_address[1]}/")
        assert page.locator("#no-key").is_visible() and not page.locator("#main").is_visible()
        status = page.evaluate("""async () => (await fetch('/api/send', {method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-Mock-AI-Key': 'guess'},
            body: JSON.stringify({step: 'plate', call: 's3.plate'})})).status""")
        assert status == 403 and ark.calls == []
    finally:
        context.close()
        server.shutdown()
        server.server_close()


def test_the_sign_in_from_the_page_through_the_connectors_form(browser, clone, tmp_path, monkeypatch):  # noqa: F811
    """The page's Sign in opens the connector's sign-in page in a new tab; the user types the pairing code there and
    the card is allowed (the fake link); the connector sends the browser back to the page's own callback, and the
    page, shown again, says it is signed in, with the connector's tools counted."""
    from connector.oauth import DEMO_MOCK, PROVIDERS, Provider
    from connector.tests.conftest import Running

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    callback = f"http://127.0.0.1:{port}/ark-demo/callback"
    mock = Provider(name=DEMO_MOCK.name, client_ids=DEMO_MOCK.client_ids, callbacks=(callback,), demo=True)
    with Running(tmp_path / "connector", providers=(*PROVIDERS, mock)) as r:
        r.link.window = 300
        monkeypatch.setattr(narrate, "ready", lambda c: r.public)
        server, _ = _serve(clone, port)
        context = browser.new_context()
        try:
            page = context.new_page()
            page.goto(f"http://127.0.0.1:{port}/#key={KEY}")
            page.wait_for_selector("text=Not signed in. Press Sign in.")
            with context.expect_page() as opened:
                page.click("#sign-in-button")
            sign_in = opened.value
            sign_in.wait_for_selector("input[name=pairing]")
            sign_in.fill("input[name=pairing]", r.link.pairing)
            with sign_in.expect_navigation():
                sign_in.click("button")
            card = r.link.consents[-1]
            assert card["client"] == narrate.CLIENT_ID and card["redirect"] == callback
            r.link.cards[card["card"]] = "approved"           # the user's Allow, on the page
            sign_in.wait_for_selector("text=Signed in as claude", timeout=20_000)
            page.bring_to_front()                             # back on the page's tab: it reads its state again
            # A headless tab may get no focus event, so the test also presses "I have finished signing in". Where the
            # focus event does come (Firefox), the page reads its state first and hides the sign-in section, button
            # and all, between a visibility check and a click: so the press is dispatched, not clicked, and a second
            # read of the state is harmless either way.
            page.locator("#refresh").dispatch_event("click")
            page.wait_for_selector("text=Signed in as claude.")
            assert "tools offered" in page.locator("#sign-in-state").inner_text()
            assert narrate.read_tokens(clone)["access_token"] not in page.content()
        finally:
            context.close()
            server.shutdown()
            server.server_close()


def test_with_the_switch_off_the_refusal_shows_and_a_problem_stays_on_screen(browser, clone, tmp_path,  # noqa: F811
                                                                            monkeypatch):
    """DR-395: against the connector's own guard. Off, the question's refusal shows as an answer; with no connector to
    ask, the problem is still there once the page has read its state again, until the next action."""
    from connector import guard
    from connector.tests.conftest import Running, sign_in

    with Running(tmp_path / "connector") as r:
        address = {"now": r.public}
        monkeypatch.setattr(narrate, "ready", lambda c: address["now"])
        narrate.keep_tokens(clone, sign_in(r))
        server, _ = _serve(clone)
        context = browser.new_context()
        try:
            page = context.new_page()
            page.goto(f"http://127.0.0.1:{server.server_address[1]}/#key={KEY}")
            page.wait_for_selector("text=Signed in as claude.")
            page.select_option("#step", "switch")
            r.link.on = False
            page.click("text=What's on my calendar this week?")
            card = page.locator(".answer").first
            card.wait_for()
            assert guard.OFF in card.locator(".text").inner_text()
            assert "Reason: connector-off" in card.locator(".crossed").inner_text()
            assert "in the connector's own words" in card.locator(".answer-head").inner_text()
            r.link.on = True
            address["now"] = "http://127.0.0.1:9"
            with page.expect_response("**/api/send"), page.expect_response("**/api/state") as read:
                page.click("#step-questions button")
            read.value.finished()
            page.locator("#problem").wait_for(state="visible")
            page.wait_for_timeout(300)
            assert "did not answer the mock AI" in page.locator("#problem").inner_text()
            address["now"] = r.public
            page.click("#step-questions button")
            page.locator(".answer").nth(1).wait_for()
            page.locator("#problem").wait_for(state="hidden")
        finally:
            context.close()
            server.shutdown()
            server.server_close()
