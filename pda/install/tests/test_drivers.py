"""INS-4: the wizard and `--agent` write byte-identical files for the same answers (docs/designs/install.md, section
10; Part 8.1, DR-254). A set of answers given through the wizard (its stdin scripted, a terminal in name: the
design's pseudo-terminal, which Windows has not, is the CI's Linux job's to add), through `--agent answer`, and
through `answer --json`, then `apply`, each into a clone of its own; `settings.yaml`, `deploy/.env` and
`deploy/services.local.yaml` compared byte for byte. Normal tests: they run wherever the suite runs, Windows here
and CI's Linux job when it comes back."""

from __future__ import annotations

import io
import json
import sys

import pytest

from pda.install import __main__ as main
from pda.install import engine, manifest
from pda.install.tests.conftest import ack, agent

TAILNET = "sample-tailnet-q7.ts.net"          # a made-up tailnet: the person's own value, never said back
FILES = ("settings.yaml", "deploy/.env", "deploy/services.local.yaml")


class Tty(io.StringIO):
    """The person's terminal, scripted: their lines in order; a terminal, as the wizard asks."""

    def isatty(self):
        return True


def wizard(capsys, lines, argv=()) -> tuple[int, str, str]:
    """`python -m pda.install` in process, the person's lines on stdin; every line must be read."""
    saved = sys.stdin
    sys.stdin = Tty("".join(f"{line}\n" for line in lines))
    try:
        code = main.main(list(argv))
        left = sys.stdin.read()
    finally:
        sys.stdin = saved
    said = capsys.readouterr()
    assert left == "", f"lines the wizard never asked for: {left!r}\n{said.out}"
    return code, said.out, said.err


def fresh(root, monkeypatch, ready: bool) -> None:
    """Point the engine at a clone of its own; `ready`: the orientation answered (the agent's path)."""
    (root / "deploy").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(main, "ROOT", root)
    if ready:
        engine.write_draft(engine.Clone(root), engine.Draft(manifest.MANIFEST_VERSION, {}, None,
                                                            orientation_done=True))


def files_of(root) -> dict:
    return {name: (root / name).read_bytes() if (root / name).exists() else None for name in FILES}


def _pairs(answers: dict) -> list[str]:
    def text(v):
        if isinstance(v, bool):
            return str(v).lower()
        if v is None:
            return "null"
        if isinstance(v, list):
            return ",".join(v)
        return str(v)
    return [f"{k}={text(v)}" for k, v in answers.items()]


# Each set: the answers, and the person's lines that give them in the wizard, in the order it asks.
MODEL = {"machine.assistant": "model", "assistant.small_gpu": True, "assistant.model": None,
         "assistant.num_ctx": 131072, "demo.page": False, "tour.now": True, "tour.mock_ai": False,
         "connect.local": "none", "connect.funnel": False}
MODEL_LINES = ["ready", "",                       # the orientation's ready; the opt-in's go on
               "model", "yes", "y", "", "131072",  # the assistant; small GPU; the advanced ones: model, window
               "no",                               # the demo page
               "yes", "no",                        # the tour; the mock AI
               "", "",                             # the local entry (none); Funnel (no)
               "y", "n"]                           # write the files; start (not now)
FUNNEL = {"machine.assistant": "standin", "demo.page": True, "tour.now": True, "tour.mock_ai": True,
          "connect.local": "none", "connect.funnel": True, "tunnel.tailnet": TAILNET,
          "tunnel.connector_hostname": "demo-mcp", "connect.clients": ["claude.ai", "chatgpt"]}
FUNNEL_LINES = ["ready", "",
                "standin",
                "",                                # the demo page (yes)
                "", "",                            # the tour; the mock AI (yes, yes)
                "", "yes",                         # the local entry (none); Funnel, after its explanation
                "tskey-abcdefgh12345678",          # a key typed at the tailnet's question: refused, asked again
                TAILNET, "", "claude.ai,chatgpt",  # the tailnet; the machine's name (demo-mcp); the clients
                "y"]                               # write the files; the key's prompt is Part 6's (no terminal here)
SETS = {"model": (MODEL, MODEL_LINES), "funnel": (FUNNEL, FUNNEL_LINES)}


def _by_agent(capsys, answers: dict) -> None:
    extra = ["--ack", ack(capsys, "connect.funnel")] if answers.get("connect.funnel") else []
    done = agent(capsys, "answer", *_pairs(answers), *extra)
    assert done["exit"] == 0, done["findings"]
    assert agent(capsys, "apply")["exit"] == 0


def _by_json(capsys, answers: dict, tmp_path) -> None:
    path = tmp_path / "answers.json"
    path.write_text(json.dumps(answers), encoding="utf-8")
    extra = ["--ack", ack(capsys, "connect.funnel")] if answers.get("connect.funnel") else []
    done = agent(capsys, "answer", "--json", str(path), *extra)
    assert done["exit"] == 0, done["findings"]
    assert agent(capsys, "apply")["exit"] == 0


@pytest.mark.parametrize("name", sorted(SETS))
def test_the_wizard_and_the_agent_write_byte_identical_files(name, clone, docker, capsys, tmp_path, monkeypatch):
    answers, lines = SETS[name]
    roots = {d: tmp_path / d for d in ("wizard", "agent", "json")}
    fresh(roots["wizard"], monkeypatch, ready=False)
    code, out, err = wizard(capsys, lines)
    assert code == 1, out + err                     # not started: the person said not now, or the key waits
    assert "Nothing was started" in out or "The demo waits for the key" in out
    fresh(roots["agent"], monkeypatch, ready=True)
    _by_agent(capsys, answers)
    fresh(roots["json"], monkeypatch, ready=True)
    _by_json(capsys, answers, tmp_path)
    made = {d: files_of(r) for d, r in roots.items()}
    assert made["wizard"]["deploy/.env"] is not None and made["wizard"]["settings.yaml"] is not None
    assert made["wizard"] == made["agent"] == made["json"]
    # the drafts' answers are the same too (the wizard's acks and its ready are its own steps)
    drafts = {d: engine.read_draft(engine.Clone(r)) for d, r in roots.items()}
    assert drafts["wizard"].answers == drafts["agent"].answers == drafts["json"].answers
    # never a value of the person's own, nor the key typed where it should not be, said back
    assert TAILNET not in out + err and "tskey-abcdefgh" not in out + err


def test_the_wizard_asks_again_an_answer_not_of_the_questions_kind(clone, docker, capsys, tmp_path, monkeypatch):
    """An answer not of the question's kind is asked again, and never reaches the draft; the engine's own refusals
    (a key typed at a question) are the funnel set's, above."""
    fresh(tmp_path / "w", monkeypatch, ready=False)
    lines = ["ready", "", "gpu-please", "standin", "maybe", "", "", "", "", "", "y"]
    code, out, _ = wizard(capsys, lines)
    assert "Please type model/standin/none." in out and "Please type yes/no." in out
    draft = engine.read_draft(engine.Clone(tmp_path / "w"))
    assert draft.answers["machine.assistant"] == "standin"
