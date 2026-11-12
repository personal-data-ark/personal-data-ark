"""Draws the page's icons: a small ark (a hull, a cabin with its roof, a line of water) on the
page's own colour. Standard library only: the shapes are polygons on a 512-unit square, filled
with 4x4 samples per pixel for smooth edges, and written as PNG by hand; the SVG is the same
shapes. The output is committed (web/app/public/icons/); run this again after changing a shape:

    python web/tools/make_icons.py
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "app" / "public" / "icons"
BACKGROUND = (0x1D, 0x5C, 0x63)
WHITE = (0xFF, 0xFF, 0xFF)
WATER = (0x8F, 0xC7, 0xC1)
CORNER = 96  # the rounded corner of the plain icons, in units of 512

# (colour, polygon) in drawing order, on a 512-unit square.
SHAPES = [
    (WHITE, [(96, 300), (416, 300), (360, 392), (152, 392)]),             # the hull
    (WHITE, [(176, 222), (336, 222), (336, 300), (176, 300)]),            # the cabin
    (WHITE, [(156, 228), (256, 148), (356, 228)]),                        # its roof
    (BACKGROUND, [(238, 252), (274, 252), (274, 300), (238, 300)]),       # its door
    (WATER, [(136, 412), (376, 412), (376, 426), (136, 426)]),            # the water
]


def inside(x: float, y: float, polygon) -> bool:
    hit = False
    for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def in_rounded(x: float, y: float, r: float) -> bool:
    cx, cy = min(max(x, r), 512 - r), min(max(y, r), 512 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def colour_at(x: float, y: float, scale: float, rounded: bool):
    """The colour at a point (in units of 512), or None outside a rounded icon."""
    if rounded and not in_rounded(x, y, CORNER):
        return None
    # Shapes are drawn `scale` times their size about the centre (a maskable icon keeps them in its safe zone).
    sx, sy = 256 + (x - 256) / scale, 256 + (y - 256) / scale
    found = BACKGROUND
    for colour, polygon in SHAPES:
        if inside(sx, sy, polygon):
            found = colour
    return found


def draw(size: int, *, scale: float = 1.0, rounded: bool = False, samples: int = 4) -> bytes:
    rows = []
    unit = 512 / size
    for py in range(size):
        row = bytearray([0])  # PNG filter: none
        for px in range(size):
            r = g = b = a = 0
            for j in range(samples):
                for i in range(samples):
                    c = colour_at((px + (i + 0.5) / samples) * unit, (py + (j + 0.5) / samples) * unit, scale, rounded)
                    if c is not None:
                        r, g, b, a = r + c[0], g + c[1], b + c[2], a + 1
            n = samples * samples
            row += bytes((r // a, g // a, b // a, 255 * a // n) if a else (0, 0, 0, 0))
        rows.append(bytes(row))
    return png(size, b"".join(rows))


def png(size: int, raw: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # 8-bit RGBA
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def svg() -> str:
    hexed = lambda c: "#%02x%02x%02x" % c  # noqa: E731
    parts = [f'<rect width="512" height="512" rx="{CORNER}" fill="{hexed(BACKGROUND)}"/>']
    for colour, polygon in SHAPES:
        points = " ".join(f"{x},{y}" for x, y in polygon)
        parts.append(f'<polygon points="{points}" fill="{hexed(colour)}"/>')
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">' + "".join(parts) + "</svg>\n")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "icon.svg").write_text(svg(), encoding="utf-8", newline="\n")
    (OUT / "icon-192.png").write_bytes(draw(192, rounded=True))
    (OUT / "icon-512.png").write_bytes(draw(512, rounded=True))
    (OUT / "icon-maskable-512.png").write_bytes(draw(512, scale=0.8))   # full bleed; shapes in the safe zone
    (OUT / "apple-touch-icon.png").write_bytes(draw(180))                # full bleed: the phone rounds it
    print(f"icons: written to {OUT}")


if __name__ == "__main__":
    main()
