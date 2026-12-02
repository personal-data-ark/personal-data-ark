"""The tour's and the README's screenshots, taken again whenever the page changes (DR-380).

    python scripts/screenshots.py [--out docs/images/screens]

Playwright's Chromium opens the page's own build (`web/app/dist`: `npm run build` in web/app first) and the mock
AI's page (`demo.mockai`), and saves one PNG of each screen a tour step uses: Domains, Approvals, Chat and the mock
AI's page. Nothing runs but this process: the page's `/api` is answered here, with made-up values in the shapes the
page's own tests use (web/app/tests/helpers.js), and the mock AI's page runs against the tests' stand-in Ark
(demo/tests/fake_ark.py). No Docker, no store, no network: the browser is launched with a proxy that goes nowhere,
as the browser tests are (connector/tests/test_browser_sign_in.py), so it never leaves 127.0.0.1. The names are the
plain default theme's. Needs `pip install -r requirements-browser.txt` and `python -m playwright install chromium`.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import tempfile
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

DIST = REPO / "web" / "app" / "dist"
ORIGIN = "http://127.0.0.1:7499"          # the page's address in the browser; every request to it is answered here
NOWHERE = {"server": "http://127.0.0.1:9", "bypass": "127.0.0.1"}
SIZE = {"width": 1100, "height": 720}
TODAY = "2026-10-05"

# Made-up values, in the shapes of the page's own tests (web/app/tests/helpers.js, approvals.test.js)
CLAUDE = {"caller": "claude", "kind": "outside", "on": True, "contract": "claude@3",
          "levels": {"mail": {"level": "summary", "beyond": "ask"}, "calendar": {"level": "basics", "beyond": "ask"},
                     "errands": {"level": "basics", "beyond": "ask"}}}
FULL = {"level": "full", "beyond": "never"}
ASSISTANT = {"caller": "assistant", "kind": "assistant", "on": True, "contract": "assistant@1",
             "levels": {"mail": FULL, "calendar": FULL, "errands": FULL}}
CONNECTOR = {"set_up": True, "switch": True, "closed": False, "refused": 0, "window": 0, "window_seconds": 300,
             "signed_out_at": None}
CARD = {"card": "c-madeUpTourCard000001", "kind": "release", "state": "waiting", "caller": "claude",
        "contract": "claude@3", "domain": "errands", "given": "basics", "asked": "basics", "held": "contacts",
        "purpose": "to call the plumber about Thursday's visit", "ticket": "t-madeUpTourTicket01",
        "ticket_state": "waiting", "wiped": False, "value": [{"record": 4, "text": "[phone of Person B]: 555-0142"}],
        "created_at": f"{TODAY}T09:00:00+00:00", "lapses_at": f"{TODAY}T10:00:00+00:00", "answered_at": None}
QUESTION = "Who have I not replied to this week?"
ANSWER = {"text": "Three people wrote to you this week and are still waiting on a reply: Person A (twice, about "
                  "Saturday's dinner), Person C and Person D.", "proposals": [], "reads": 1,
          "figures": [{"title": "Mail waiting on your reply, this week", "person": False,
                       "lines": ["3 people, 4 messages."]}]}


def _names() -> dict:
    from pda import names
    from web import server

    return server.page_names(names.load())


def _api(route, request, names: dict) -> None:
    path = request.url[len(ORIGIN):]
    body = None
    if path == "/api/session":
        body = {"owner": "owner@example.org", "names": names, "today": TODAY, "mode": "demo"}
    elif path == "/api/domains":
        body = {"callers": [ASSISTANT, CLAUDE], "connector": CONNECTOR, "failed_deletes": {}}
    elif path.startswith("/api/cards?"):
        body = {"cards": [CARD]}
    elif path.startswith("/api/cards/"):
        body = CARD
    elif path == "/api/chat" and request.method == "POST":
        body = ANSWER
    elif path == "/api/errands":
        body = {"errands": []}
    elif path.startswith("/api/log"):
        body = {"entries": []}
    elif path == "/api/push":
        body = {"available": False, "key": None}
    elif path == "/api/vm":
        body = {"set_up": False, "vm": None, "state": None, "busy": None, "last": None}
    if body is None:
        route.fulfill(status=404, content_type="application/json", body='{"error": "not-found"}')
    else:
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


def _static(route, request) -> None:
    path = request.url[len(ORIGIN):].split("?", 1)[0].split("#", 1)[0]
    file = DIST / (path.lstrip("/") or "index.html")
    if not file.is_file() or DIST not in file.resolve().parents:
        file = DIST / "index.html"
    route.fulfill(status=200, content_type=mimetypes.guess_type(file.name)[0] or "application/octet-stream",
                  body=file.read_bytes())


def page_shots(browser, out: Path) -> list[Path]:
    names = _names()
    context = browser.new_context(viewport=SIZE, service_workers="block")
    page = context.new_page()
    page.route(f"{ORIGIN}/api/**", lambda route, request: _api(route, request, names))
    page.route(f"{ORIGIN}/**", lambda route, request: _static(route, request)
               if not request.url.startswith(f"{ORIGIN}/api/") else route.fallback())
    made = []
    for key, ready in (("domains", ".caller"), ("approvals", "[data-card]")):
        page.goto(f"{ORIGIN}/#/{key}")
        page.wait_for_selector(ready)
        page.screenshot(path=out / f"{key}.png")
        made.append(out / f"{key}.png")
    page.goto(f"{ORIGIN}/#/chat")
    box = page.locator("textarea, input[type=text]").first
    box.fill(QUESTION)
    box.press("Enter")
    page.wait_for_selector(f"text={ANSWER['text'][:30]}")
    page.screenshot(path=out / "chat.png")
    made.append(out / "chat.png")
    context.close()
    return made


def mockai_shot(browser, out: Path) -> Path:
    """The mock AI's page, signed in, one step sent: against the tests' stand-in Ark, in a folder of its own."""
    from demo import mockai, narrate
    from demo.tests.fake_ark import FakeArk
    from pda.install import engine

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "build" / "install").mkdir(parents=True)
        narrate.ROOT = root
        clone = engine.Clone(root)
        narrate.ready = lambda c: "http://127.0.0.1:7498"           # the stand-in's address: never asked
        narrate.keep_tokens(clone, {"access_token": "made-up-shot", "refresh_token": "made-up-shot-r",
                                    "expires_in": 3600})
        narrate.SESSION = FakeArk().session
        key = "made-up-screenshot-key-7Q2"
        server, _ = mockai.serve(clone, 0, key, lambda text: None)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        try:
            context = browser.new_context(viewport=SIZE)
            page = context.new_page()
            page.goto(f"http://127.0.0.1:{server.server_address[1]}/#key={key}")
            page.wait_for_selector("text=Signed in as claude.")
            page.locator("button.send").first.click() if page.locator("button.send").count() else \
                page.locator("text=Who wrote to me this week?").first.click()
            page.locator(".answer").first.wait_for()
            page.locator("h1").first.scroll_into_view_if_needed()
            page.screenshot(path=out / "mockai.png", full_page=True)
            context.close()
        finally:
            server.shutdown()
            server.server_close()
    return out / "mockai.png"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=REPO / "docs" / "images" / "screens")
    args = parser.parse_args(argv)
    if not (DIST / "index.html").is_file():
        print("screenshots: the page is not built: npm ci --ignore-scripts && npm run build, in web/app",
              file=sys.stderr)
        return 1
    from playwright.sync_api import sync_playwright

    args.out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(proxy=NOWHERE)
        try:
            made = [*page_shots(browser, args.out), mockai_shot(browser, args.out)]
        finally:
            browser.close()
    for path in made:
        print(f"screenshots: {path.relative_to(REPO) if REPO in path.parents else path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
