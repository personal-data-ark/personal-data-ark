"""The orientation's and the tour's pictures (DR-380): each orientation picture is drawn like the intro's (DR-271) and
carries its text for a terminal and one plain sentence; each tour step's picture is a file of the repository (a
diagram, or a screen scripts/screenshots.py takes against made-up values), and `tour` hands it to the guide with
the step."""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from pda.install import tour
from pda.install.tests.test_manifest import _CODE, _COMMAND, _IMPERATIVE, _MARKUP

REPO = Path(__file__).resolve().parents[3]
NS = "{http://www.w3.org/2000/svg}"
DRAWN = [p.picture for p in tour.ORIENTATION.parts if p.picture] + [
    pic for pics in tour.STEP_PICTURES.values() for pic in pics if pic.image.endswith(".svg")]
SCREENS = sorted({pic.image for pics in tour.STEP_PICTURES.values() for pic in pics if pic.image.endswith(".png")})


def _sentence(alt: str) -> None:
    assert alt.endswith(".") and not _MARKUP.search(alt), alt
    assert not any(r.search(alt) for r in (_CODE, _COMMAND, _IMPERATIVE)), alt


@pytest.mark.parametrize("picture", sorted(set(DRAWN), key=lambda p: p.image), ids=lambda p: Path(p.image).stem)
def test_each_diagram_renders_on_github_and_says_what_its_sentence_says(picture):
    _sentence(picture.alt)
    lines = picture.text.split("\n")
    assert all(line.isascii() and line == line.rstrip() and len(line) <= 90 for line in lines), lines
    assert not any(r.search(picture.text) for r in (_CODE, _COMMAND, _IMPERATIVE))
    raw = (REPO / picture.image).read_text(encoding="utf-8")
    svg = ET.fromstring(raw)
    assert svg.tag == f"{NS}svg" and svg.get("role") == "img"
    tags = {el.tag.removeprefix(NS) for el in svg.iter()}
    assert tags <= {"svg", "title", "desc", "style", "rect", "g", "path", "circle", "line", "text"}, tags
    assert not re.search(r"https?:(?!//www\.w3\.org/2000/svg\")|@import|@font-face|url\(|href", raw)
    assert "prefers-color-scheme:dark" in raw.replace(" ", "")
    assert svg.find(f"{NS}desc").text.strip()


@pytest.mark.parametrize("image", SCREENS)
def test_each_screen_is_a_png_of_the_repository(image):
    data = (REPO / image).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    assert width == 1100 and 600 <= height <= 2000, (width, height)


def test_every_step_picture_names_a_step_and_says_itself():
    ids = {s.id for s in tour.STEPS}
    assert set(tour.STEP_PICTURES) <= ids
    for pics in tour.STEP_PICTURES.values():
        for pic in pics:
            _sentence(pic.alt)
            assert (REPO / pic.image).is_file(), pic.image
            assert pic.text or pic.image.endswith(".png"), "a diagram carries its text for a terminal"


def test_every_picture_the_readme_shows_is_in_the_repository_and_the_sign_in_animates():
    """DR-381: the README's pictures are files of the repository, each with its alt text; the sign-in's is an
    animated PNG (scripts/sign_in_animation.py) whose first frame is the mock AI's page."""
    text = (REPO / "README.md").read_text(encoding="utf-8")
    shown = re.findall(r"!\[([^\]]+)\]\(([^)]+)\)", text)
    assert len(shown) >= 8
    for alt, image in shown:
        assert alt.strip() and (REPO / image).is_file(), image
    data = (REPO / "docs" / "images" / "screens" / "sign-in.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[37:41] == b"acTL"
    frames, plays = struct.unpack(">II", data[41:49])
    assert frames == 5 and plays == 0, (frames, plays)
