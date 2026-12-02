"""Render every SVG in docs/images/ to a PNG beside it (DR-370): `python scripts/render_images.py`.

A chat that shows a PNG often shows no SVG, so the install guide hands it the PNG (`tour.Picture.image_png`). Each
SVG is opened in headless Chromium (Playwright, pinned in requirements-browser.txt) at its own size and captured at
twice that (device scale 2). Each PNG carries its SVG's SHA-256 (of its text with line endings made LF) in a
`tEXt` chunk named `pda-svg-sha256`, so `svg_digest_of` tells a PNG rendered from today's SVG from a stale one
without rendering again (pda/install/tests/test_orientation.py checks every picture's).

    python scripts/render_images.py            render every SVG whose PNG is missing or stale
    python scripts/render_images.py --all      render every SVG again

Standard library and Playwright only; Playwright is imported only when something is rendered."""

from __future__ import annotations

import argparse
import hashlib
import re
import struct
import sys
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
IMAGES = REPO / "docs" / "images"
KEY = b"pda-svg-sha256"
SCALE = 2
_SIZE = re.compile(r"<svg\b[^>]*?\bwidth=\"([\d.]+)\"[^>]*?\bheight=\"([\d.]+)\"", re.S)
_VIEWBOX = re.compile(r"<svg\b[^>]*?\bviewBox=\"[\d.\-]+[ ,]+[\d.\-]+[ ,]+([\d.]+)[ ,]+([\d.]+)\"", re.S)
_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def svg_digest(svg: Path) -> str:
    """The SVG's SHA-256, its line endings made LF (a Windows checkout's CRLF is the same picture)."""
    return hashlib.sha256(svg.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def svg_digest_of(png: Path) -> str | None:
    """The SVG digest a PNG this script wrote carries, or None (no PNG, not a PNG, or none recorded)."""
    try:
        data = png.read_bytes()
    except OSError:
        return None
    if not data.startswith(_SIGNATURE):
        return None
    at = len(_SIGNATURE)
    while at + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        body = data[at + 8:at + 8 + length]
        if kind == b"tEXt" and body.startswith(KEY + b"\0"):
            return body[len(KEY) + 1:].decode("latin-1")
        if kind == b"IEND":
            break
        at += 12 + length
    return None


def _with_digest(png: bytes, digest: str) -> bytes:
    """The PNG with a tEXt chunk carrying the SVG's digest, placed after IHDR."""
    body = KEY + b"\0" + digest.encode("latin-1")
    chunk = struct.pack(">I", len(body)) + b"tEXt" + body + struct.pack(">I", zlib.crc32(b"tEXt" + body) & 0xFFFFFFFF)
    ihdr_end = len(_SIGNATURE) + 8 + struct.unpack(">I", png[8:12])[0] + 4
    return png[:ihdr_end] + chunk + png[ihdr_end:]


def size_of(svg_text: str) -> tuple[int, int]:
    """The SVG's own width and height (its attributes, else its viewBox)."""
    found = _SIZE.search(svg_text) or _VIEWBOX.search(svg_text)
    if not found:
        raise ValueError("no width and height, nor a viewBox")
    return round(float(found.group(1))), round(float(found.group(2)))


def stale(svg: Path) -> bool:
    return svg_digest_of(svg.with_suffix(".png")) != svg_digest(svg)


def render(svgs: list[Path]) -> list[Path]:
    from playwright.sync_api import sync_playwright

    written = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            for svg in svgs:
                width, height = size_of(svg.read_text(encoding="utf-8"))
                page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=SCALE)
                page.goto(svg.resolve().as_uri())
                shot = page.screenshot(full_page=False)
                page.close()
                png = svg.with_suffix(".png")
                png.write_bytes(_with_digest(shot, svg_digest(svg)))
                written.append(png)
        finally:
            browser.close()
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--all", action="store_true", help="render every SVG again, stale or not")
    args = parser.parse_args(argv)
    svgs = sorted(IMAGES.glob("*.svg"))
    chosen = svgs if args.all else [s for s in svgs if stale(s)]
    if not chosen:
        print(f"render_images: every PNG in {IMAGES.relative_to(REPO).as_posix()} is current")
        return 0
    for png in render(chosen):
        print(f"render_images: {png.relative_to(REPO).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
