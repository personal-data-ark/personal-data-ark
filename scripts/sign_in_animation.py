"""The sign-in, animated, for the README (DR-381): an APNG of the five screens an outside AI's sign-in shows.

    python scripts/sign_in_animation.py [--out docs/images/screens/sign-in.png]

The mock AI's page, not signed in; the connector's own sign-in page with the pairing code typed; its waiting page
with the card's code; that card on the Ark's Approvals page; the mock AI's page, signed in. Taken with Playwright's
Chromium as scripts/screenshots.py takes its screens: the connector as its tests run it (connector/tests/conftest.py's
`Running`, in this process, before the tests' stand-in gateway link), the mock AI's page against the tests' stand-in
Ark, the Ark's page from its own build with made-up values; no Docker, nothing reached beyond 127.0.0.1. The frames
are put together as an animated PNG with the standard library alone (no ffmpeg, no Pillow): every browser and GitHub
show it, and a viewer that does not shows its first frame.
"""

from __future__ import annotations

import argparse
import socket
import struct
import sys
import tempfile
import threading
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

import screenshots  # noqa: E402

DELAYS = (2200, 2600, 2400, 2600, 3400)       # milliseconds each frame is shown


def apng(frames: list[bytes], delays: tuple[int, ...]) -> bytes:
    """PNG frames of one size and type into one animated PNG, which loops."""
    def chunks(data: bytes):
        at = 8
        while at < len(data):
            size, kind = struct.unpack(">I4s", data[at:at + 8])
            yield kind, data[at + 8:at + 8 + size]
            at += 12 + size

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    first = dict((k, v) for k, v in chunks(frames[0]) if k == b"IHDR")[b"IHDR"]
    width, height = struct.unpack(">II", first[:8])
    out = [b"\x89PNG\r\n\x1a\n", chunk(b"IHDR", first), chunk(b"acTL", struct.pack(">II", len(frames), 0))]
    seq = 0
    for n, (frame, delay) in enumerate(zip(frames, delays)):
        header = dict((k, v) for k, v in chunks(frame) if k == b"IHDR")[b"IHDR"]
        assert header == first, "every frame the same size and type"
        out.append(chunk(b"fcTL", struct.pack(">IIIIIHHBB", seq, width, height, 0, 0, delay, 1000, 0, 0)))
        seq += 1
        for kind, body in chunks(frame):
            if kind != b"IDAT":
                continue
            if n == 0:
                out.append(chunk(b"IDAT", body))
            else:
                out.append(chunk(b"fdAT", struct.pack(">I", seq) + body))
                seq += 1
    out.append(chunk(b"IEND", b""))
    return b"".join(out)


def frames(browser) -> list[bytes]:
    from connector.oauth import DEMO_MOCK, PROVIDERS, Provider
    from connector.tests.conftest import Running
    from demo import mockai, narrate
    from demo.tests.fake_ark import FakeArk
    from pda.install import engine

    shots: list[bytes] = []
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "build" / "install").mkdir(parents=True)
        narrate.ROOT = root
        clone = engine.Clone(root)
        narrate.SESSION = FakeArk().session
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        callback = f"http://127.0.0.1:{port}/ark-demo/callback"
        mock = Provider(name=DEMO_MOCK.name, client_ids=DEMO_MOCK.client_ids, callbacks=(callback,), demo=True)
        with Running(root / "connector", providers=(*PROVIDERS, mock)) as r:
            r.link.window = 300
            narrate.ready = lambda c: r.public
            key = "made-up-animation-key-4H8"
            server, _ = mockai.serve(clone, port, key, lambda text: None)
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
            context = browser.new_context(viewport=screenshots.SIZE)
            try:
                page = context.new_page()
                page.goto(f"http://127.0.0.1:{port}/#key={key}")
                page.wait_for_selector("text=Not signed in. Press Sign in.")
                shots.append(page.screenshot())
                with context.expect_page() as opened:
                    page.click("#sign-in-button")
                sign_in = opened.value
                sign_in.set_viewport_size(screenshots.SIZE)
                sign_in.wait_for_selector("input[name=pairing]")
                sign_in.fill("input[name=pairing]", r.link.pairing)
                shots.append(sign_in.screenshot())
                with sign_in.expect_navigation():
                    sign_in.click("button")
                card = r.link.consents[-1]
                shots.append(sign_in.screenshot())
                shots.append(_approvals(browser, card))
                r.link.cards[card["card"]] = "approved"           # the user's Allow, on the Approvals page
                sign_in.wait_for_selector("text=Signed in as claude", timeout=20_000)
                page.bring_to_front()
                page.reload()
                page.wait_for_selector("text=Signed in as claude.")
                shots.append(page.screenshot())
            finally:
                context.close()
                server.shutdown()
                server.server_close()
    return shots


def _approvals(browser, card: dict) -> bytes:
    """The sign-in's card on the Ark's page, its code the waiting page's."""
    consent = {"card": "c-madeUpSignInCard0001", "kind": "consent", "state": "waiting", "caller": "claude",
               "code": card["code"], "pairing": "", "client": card["client"], "redirect": card["redirect"],
               "created_at": f"{screenshots.TODAY}T09:00:00+00:00",
               "lapses_at": f"{screenshots.TODAY}T09:10:00+00:00", "value": [], "purpose": None}
    names = screenshots._names()
    context = browser.new_context(viewport=screenshots.SIZE, service_workers="block")
    page = context.new_page()

    def api(route, request):
        path = request.url[len(screenshots.ORIGIN):]
        if path.startswith("/api/cards"):
            import json
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"cards": [consent]} if "?" in path else consent))
        else:
            screenshots._api(route, request, names)

    page.route(f"{screenshots.ORIGIN}/api/**", api)
    page.route(f"{screenshots.ORIGIN}/**", lambda route, request: screenshots._static(route, request)
               if not request.url.startswith(f"{screenshots.ORIGIN}/api/") else route.fallback())
    page.goto(f"{screenshots.ORIGIN}/#/approvals")
    page.wait_for_selector('[data-kind="consent"]')
    shot = page.screenshot()
    context.close()
    return shot


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=REPO / "docs" / "images" / "screens" / "sign-in.png")
    args = parser.parse_args(argv)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(proxy=screenshots.NOWHERE)
        try:
            shots = frames(browser)
        finally:
            browser.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(apng(shots, DELAYS))
    print(f"sign-in animation: {args.out} ({len(shots)} frames)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
