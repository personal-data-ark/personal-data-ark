"""INS-35: the orientation comes first, every time, and nothing runs before the user says ready (docs/designs/
install.md, sections 4.00 and 10). `plan --agent`'s first step is of kind `orientation` with its five parts and
its "more" topics, before the opt-in and before any check; every subcommand that runs or writes refuses while
`orientation.done` is unset in the draft (exit 2, naming it); its text and every "more" topic resolve to the docs
and pass INS-12's check. The wizard's half (it prints the orientation before its first question) is
test_wizard.py's (Part 8.1); the tour's steps are test_tour.py's."""

from __future__ import annotations

import pytest

from pda.install import docs, tour
from pda.install.__main__ import AFTER_ORIENTATION
from pda.install.tests.conftest import agent, codes_of
from pda.install.tests.test_manifest import _CODE, _COMMAND, _IMPERATIVE, _MARKUP
from pda.install.tests.test_refusals import _argv


@pytest.fixture
def fresh(clone):
    """A clone where the orientation was never answered."""
    (clone / "build" / "install" / "draft.yaml").unlink()
    return clone


MACHINE = {"preflight.os", "preflight.passed", "preflight.node-missing", "preflight.node-version",
           "preflight.engine-old", "preflight.compose-unread"}


def test_plans_first_step_is_the_orientation_and_only_the_machine_is_checked_before_ready(fresh, docker, capsys):
    env = agent(capsys, "plan")
    assert env["exit"] == 0 and set(codes_of(env)) <= MACHINE, env["findings"]
    assert codes_of(env)[0] == "preflight.os" and "install.tied" not in codes_of(env)
    first, second = env["data"]["steps"][:2]
    assert first["kind"] == "orientation" and second["kind"] == "opt-in"
    assert [p["id"] for p in first["parts"]] == ["what", "numbers", "why", "rules", "today"]
    numbers = first["parts"][1]       # the principle, in the user's words (gold first, section 2; DR-268)
    assert numbers["title"] == "Consistent and accurate, not approximate"
    assert numbers["text"].startswith("Numbers are worked out by code over all of your records")
    assert first["ask"] == "Ready to start, or would you like to hear more first?"
    assert [m["id"] for m in first["more"]] == ["built", "levels", "touch", "own-data"]
    assert all(p["text"] for m in first["more"] for p in m["passages"])
    assert first["done"] is False and env["data"]["next"].endswith("answer orientation.done=true")
    assert docker.kinds() <= {"info", "compose version"} and env["data"]["origin"] is None   # the machine alone


@pytest.mark.parametrize("name", AFTER_ORIENTATION)
def test_every_subcommand_that_runs_or_writes_refuses_until_ready(name, fresh, docker, capsys):
    env = agent(capsys, *_argv(name))
    assert env["exit"] == 2 and codes_of(env) == ["refused.orientation"], env["findings"]
    assert f"ark.install {name}" in env["findings"][0]["message"]
    assert docker.calls() == [] and not (fresh / "build" / "install" / "draft.yaml").exists()


def test_ready_is_recorded_alone_and_then_the_rest_runs(fresh, docker, capsys):
    held = agent(capsys, "answer", "demo.page=true")
    assert codes_of(held) == ["refused.orientation"]
    ready = agent(capsys, "answer", "orientation.done=true")
    assert ready["exit"] == 0 and ready["data"]["answers"] == [{"id": "orientation.done", "ok": True}]
    plan = agent(capsys, "plan")
    assert plan["data"]["steps"][0]["done"] is True and "preflight.os" in codes_of(plan)
    assert agent(capsys, "answer", "demo.page=true")["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0
    # explain reads the manifest alone and never waits; questions and check wait, as apply does (section 4.00)
    unready = agent(capsys, "answer", "orientation.done=false")
    assert unready["exit"] == 0 and codes_of(agent(capsys, "apply")) == ["refused.orientation"]
    assert "refused.orientation" not in codes_of(agent(capsys, "explain", "demo"))
    for argv in (["questions"], ["check"], ["check", "--containers"]):
        assert codes_of(agent(capsys, *argv)) == ["refused.orientation"], argv


def test_before_ready_plan_reads_the_machine_alone(fresh, docker, capsys, monkeypatch):
    """DR-326 (the demo's first install: Docker was missing, and the user learned it only after the orientation):
    beside the orientation, `plan` asks the machine's read-only checks, Docker's `info` and `compose version` among
    them, and nothing more: no GPU, no git origin, no settings, no tie, nothing written."""
    from pda.install import check

    def never(name):
        def run(*a, **k):
            raise AssertionError(f"{name} ran before ready")
        return run

    monkeypatch.setattr(check, "_FACTS", [])
    monkeypatch.setattr("pda.gpu.cards", never("nvidia-smi"))
    monkeypatch.setattr(check, "origin", never("git"))
    monkeypatch.setattr(check, "settings_refusals", never("the settings"))
    env = agent(capsys, "plan")
    assert env["exit"] == 0 and env["data"]["stages"] is None and env["data"]["steps"][0]["done"] is False
    assert docker.kinds() <= {"info", "compose version"}, docker.calls()
    assert not (fresh / "build" / "install" / "draft.yaml").exists() and not (fresh / "settings.yaml").exists()


def test_before_ready_a_refusal_is_said_beside_the_orientation(fresh, docker, capsys):
    """Docker missing: the refusal is a finding beside the orientation, with the line that installs it, and the
    orientation is still given whole, its next step the ready."""
    docker.set(engine=False)
    env = agent(capsys, "plan")
    assert env["exit"] == 1 and env["data"]["steps"][0]["kind"] == "orientation"
    missing = next(f for f in env["findings"] if f["code"] == "preflight.docker-missing")
    assert missing["fix"]["by"] == "user" and "then open a new terminal" in missing["fix"]["say"]
    assert env["data"]["next"] == "python -m ark.install --agent answer orientation.done=true"
    assert env["user_steps"] and "Docker" in env["user_steps"][0]["say"]


@pytest.mark.parametrize("argv", [["questions"], ["questions", "--stage", "machine"], ["check"],
                                  ["check", "--containers"]], ids=" ".join)
def test_nothing_is_run_before_ready(argv, fresh, docker, capsys, monkeypatch):
    """No GPU check, no git, no Docker, no command at all before the user says ready, but `plan`'s machine checks
    (above): the GPU's cached answer and nvidia-smi's stand-in that the other tests set are taken away here, so a call
    would be seen."""
    import subprocess

    from pda.install import check

    ran = []

    def spy(name):
        def run(*a, **k):
            ran.append((name, a[0] if a else k.get("args")))
            raise AssertionError(f"{name} ran before ready")
        return run

    monkeypatch.setattr(check, "_FACTS", [])
    monkeypatch.setattr("pda.gpu.cards", spy("nvidia-smi"))
    monkeypatch.setattr(check, "origin", spy("git"))
    monkeypatch.setattr(subprocess, "run", spy("subprocess.run"))
    monkeypatch.setattr(subprocess, "Popen", spy("subprocess.Popen"))
    env = agent(capsys, *argv)
    assert ran == [] and docker.calls() == [], ran
    if argv[0] == "plan":
        assert env["exit"] == 0 and env["findings"] == [] and env["data"]["stages"] is None
    else:
        assert env["exit"] == 2 and codes_of(env) == ["refused.orientation"], env["findings"]


def _texts():
    for p in tour.ORIENTATION.parts:
        yield f"part {p.id}", p.text
    yield "ask", tour.ORIENTATION.ask
    for m in tour.ORIENTATION.more:
        yield f"more {m.id}", m.title


@pytest.mark.parametrize("name,text", list(_texts()), ids=[n for n, _ in _texts()])
def test_its_words_hold_no_instruction_to_an_agent(name, text):
    plain = _CODE.sub("", text)
    assert not _IMPERATIVE.search(plain) and not _COMMAND.search(plain) and not _MARKUP.search(plain), name


def test_its_documents_resolve():
    for p in tour.ORIENTATION.parts:
        assert p.docs and all(docs.anchor_exists(d) for d in p.docs), p.id
    for m in tour.ORIENTATION.more:
        for passage in m.passages:
            assert docs.passage_text(passage).strip(), (m.id, passage)
    readme = docs.passage_text(docs.Passage("README.md", "The Three Principles"))
    assert "rule" in readme.lower()


def test_what_an_ark_is_carries_the_intro_picture_and_the_readme_the_same_image(fresh, docker, capsys):
    """DR-271: the orientation's first part carries the intro picture (its text for a terminal or a chat, the drawn
    image for a guide that can show one, one sentence saying the same); the README shows the same image with the same
    sentence; the image is one that renders on GitHub as it is (no foreignObject, no script, nothing fetched, the
    system's fonts) and follows a dark theme."""
    import re
    import xml.etree.ElementTree as ET
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    first = agent(capsys, "plan")["data"]["steps"][0]
    what = first["parts"][0]
    assert what["id"] == "what" and [p["id"] for p in first["parts"] if "picture" in p] == ["what", "why", "rules"]
    picture = what["picture"]
    assert picture == {"text": tour.INTRO_PICTURE.text, "image": "docs/images/ark-intro.svg",
                       "image_png": "docs/images/ark-intro.png", "alt": tour.INTRO_PICTURE.alt}

    lines = picture["text"].split("\n")
    assert all(line.isascii() and line == line.rstrip() and len(line) <= 72 for line in lines), lines
    assert len({len(line) for line in lines[1:-1]}) == 1, "the boxes' lines are all one width"
    for words in ("Your online services", "Your computer", "Your AI assistants", "email", "calendar", "Your Ark", "Claude", "ChatGPT", "(untested)", "others",
                  "only the answers you allow"):
        assert words in picture["text"], words
    assert not any(r.search(picture["text"]) for r in (_CODE, _COMMAND, _IMPERATIVE)), "no instruction to an agent"

    alt = picture["alt"]
    assert alt.endswith(".") and alt.count(".") == 1 and not _MARKUP.search(alt), "one plain sentence"
    assert not any(r.search(alt) for r in (_CODE, _COMMAND, _IMPERATIVE))

    raw = (root / picture["image"]).read_text(encoding="utf-8")
    svg = ET.fromstring(raw)
    ns = "{http://www.w3.org/2000/svg}"
    assert svg.tag == f"{ns}svg" and svg.get("role") == "img" and svg.get("viewBox") == "0 0 830 340"
    assert " ".join(svg.find(f"{ns}desc").text.split()) == alt
    tags = {el.tag.removeprefix(ns) for el in svg.iter()}
    assert tags <= {"svg", "title", "desc", "style", "rect", "g", "path", "circle", "line", "text"}, tags
    assert not re.search(r"https?:(?!//www\.w3\.org/2000/svg\")|@import|@font-face|url\(|href", raw)
    assert "prefers-color-scheme:dark" in raw.replace(" ", "")
    texts = [" ".join(el.text.split()) for el in svg.iter(f"{ns}text")]
    assert texts == ["Your online services", "Email", "Calendar", "Contacts", "Smart home", "devices, sensors",
                     "Health and fitness", "watch, scale", "Your computer", "Your Ark", "your data, you decide who sees what",
                     "Your local data", "Apps you build", "Files", "Photos", "your rules", "Your AI assistants", "Claude", "ChatGPT",
                     "Other Local AIs", "Duet, Muse, Grokbot, etc", "only the answers you allow"], "the board's words, word for word"
    # the sources v0.1 reads, and ChatGPT marked untested as everywhere else (the user, 2026-11-23; DR-306)
    # the picture shows what an Ark can hold, and says so (the user, 2026-12-08); ChatGPT stays marked untested
    assert "what an Ark can hold" in alt and "ChatGPT (untested)" in alt

    readme = (root / "README.md").read_text(encoding="utf-8")
    assert f"![{alt}]({picture['image']})" in readme
    # the top carries the Ark in three beats; the intro picture closes The Three Principles (the user, 2026-12-17)
    assert readme.index("docs/images/ark-in-three-beats.gif") < readme.index("**Status:**"), "the beats near the top"
    principles = readme.index("## The Three Principles")
    assert principles < readme.index(picture["image"]) < readme.index("\n## ", principles + 1), "in The Three Principles"


def _renderer():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "scripts" / "render_images.py"
    spec = importlib.util.spec_from_file_location("render_images", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_drawn_picture_has_its_png_rendered_from_todays_svg():
    """DR-370: a chat shows a PNG more often than an SVG, so each SVG in docs/images/ has a PNG beside it, rendered
    from that very SVG (the SVG's SHA-256 the PNG carries, scripts/render_images.py), twice its size; the
    orientation's picture names it. A changed SVG fails here until `python scripts/render_images.py` is run."""
    import struct

    render = _renderer()
    svgs = sorted(render.IMAGES.glob("*.svg"))
    assert svgs and tour.INTRO_PICTURE.image_png == "docs/images/ark-intro.png"
    for svg in svgs:
        png = svg.with_suffix(".png")
        assert png.is_file(), f"{png.name} is missing: python scripts/render_images.py"
        assert render.svg_digest_of(png) == render.svg_digest(svg), (
            f"{png.name} is not rendered from today's {svg.name}: python scripts/render_images.py")
        width, height = struct.unpack(">II", png.read_bytes()[16:24])
        assert (width, height) == tuple(n * render.SCALE for n in render.size_of(svg.read_text(encoding="utf-8")))


def test_a_changed_svg_reads_as_stale(tmp_path):
    render = _renderer()
    source = render.IMAGES / "docking.svg"
    svg, png = tmp_path / "docking.svg", tmp_path / "docking.png"
    text = source.read_bytes().replace(b"\r\n", b"\n")
    svg.write_bytes(text)
    png.write_bytes(source.with_suffix(".png").read_bytes())
    assert not render.stale(svg)
    svg.write_bytes(text.replace(b"\n", b"\r\n"))          # CRLF line endings: the same picture
    assert not render.stale(svg)
    svg.write_bytes(text.replace(b"</svg>", b"<!-- changed --></svg>"))
    assert render.stale(svg) and render.svg_digest_of(tmp_path / "none.png") is None

