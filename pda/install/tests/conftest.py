"""The installer's engine run as an agent runs it, in a clone of its own (a temporary folder), with a stand-in
for docker (fake_docker.py) and nothing of this machine's: no GPU asked, no npm, no git beyond reads, no port
bound. Every output is held to the envelope (pda.output.validate) and every finding to the registry (INS-24)."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

from pda import output
from pda.install import __main__ as main
from pda.install import check, codes, manifest, start

HERE = Path(__file__).resolve().parent
OWN = "https://github.com/personal-data-ark/personal-data-ark"
# The answers a whole run gives: every asked, non-advanced question (Funnel off).
ALL = {"machine.assistant": "standin", "demo.page": True, "tour.now": True, "tour.mock_ai": True,
       "connect.local": "none", "connect.funnel": False}
EMITTED: set = set()
PREPARED: list = []           # what prepare would have run: nothing is installed by a test


class Docker:
    def __init__(self, folder: Path):
        self.log, self.world_file = folder / "docker.jsonl", folder / "world.json"
        self.world_file.write_text("{}", encoding="utf-8")

    @property
    def world(self) -> dict:
        return json.loads(self.world_file.read_text(encoding="utf-8"))

    def set(self, **values) -> None:
        self.world_file.write_text(json.dumps({**self.world, **values}), encoding="utf-8")

    def calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [json.loads(line)["args"] for line in self.log.read_text(encoding="utf-8").splitlines()]

    def kinds(self) -> set[str]:
        """Each call by its kind: `info`, `compose version`, `compose ls`, `volume ls`, `volume inspect`,
        `compose up`, `compose down`, `compose exec`, ..."""
        out = set()
        for args in self.calls():
            if args[0] == "compose" and args[1] in ("version", "ls"):
                out.add(f"compose {args[1]}")
            elif args[0] == "compose":
                verb = next((a for a in args if a in ("up", "down", "exec", "ps", "run", "stop", "rm", "config")),
                            "?")
                out.add(f"compose {verb}")
            else:
                out.add(" ".join(args[:2]) if args[0] in ("volume", "network") else args[0])
        return out


@pytest.fixture
def docker(tmp_path, monkeypatch):
    d = Docker(tmp_path)
    monkeypatch.setenv("PDA_INSTALL_TEST", "1")
    monkeypatch.setenv("PDA_INSTALL_DOCKER", f'"{Path(sys.executable).as_posix()}" "{(HERE / "fake_docker.py").as_posix()}"')
    monkeypatch.setenv("FAKE_DOCKER_LOG", str(d.log))
    monkeypatch.setenv("FAKE_DOCKER_WORLD", str(d.world_file))
    # compose gets a minimal environment (DR-189): the stand-in's own variables are let through in a test alone
    monkeypatch.setattr(start, "ENV_KEEP", (*start.ENV_KEEP, "FAKE_DOCKER_LOG", "FAKE_DOCKER_WORLD", "FAKE_RECORD"))
    return d


@pytest.fixture
def clone(tmp_path, monkeypatch, docker):
    """A clone of its own: the engine's files under it; this machine left out of every default."""
    root = tmp_path / "clone"
    (root / "deploy").mkdir(parents=True)
    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(check, "_FACTS", [manifest.Facts()])
    monkeypatch.setattr(check, "which", lambda name: "git" if name == "git" else None)
    monkeypatch.setattr(start, "which", lambda name: None)
    monkeypatch.setattr(check, "origin", lambda root: (OWN, True))
    monkeypatch.setattr(check, "_port_free", lambda port: True)
    monkeypatch.setattr("pda.gpu.cards", lambda *a, **k: None)
    monkeypatch.setattr("pda.upgrade.elevated", lambda: False)
    monkeypatch.setattr(main, "prepare_run", lambda argv, cwd: (PREPARED.append(argv), (0, ""))[1])
    for name in ("PDA_SETTINGS", "PDA_STORE_OWN_DATA"):
        monkeypatch.delenv(name, raising=False)
    # the user said ready after the orientation (INS-35: test_orientation.py starts without it)
    from pda.install import engine
    engine.write_draft(engine.Clone(root), engine.Draft(manifest.MANIFEST_VERSION, {}, None, orientation_done=True))
    return root


class Stdin(io.StringIO):
    """stdin that fails any read: agent mode never reads it (INS-6)."""

    def read(self, *a):
        raise AssertionError("stdin was read")

    readline = read
    readlines = read

    def __iter__(self):
        raise AssertionError("stdin was read")

    def isatty(self):
        return False


def agent(capsys, *argv: str, flag: str = "--agent") -> dict:
    """`python -m pda.install --agent ARGV` in process: exactly one JSON object on stdout, a valid envelope whose
    exit is main()'s, every finding registered."""
    saved = sys.stdin
    sys.stdin = Stdin("yes\n")
    try:
        code = main.main([flag, *argv])
    finally:
        sys.stdin = saved
    said = capsys.readouterr()
    lines = said.out.splitlines()
    assert len(lines) == 1, said.out
    env = json.loads(lines[0])
    assert output.validate(env) == [], env
    assert env["exit"] == code, (env["exit"], code)
    for f in env["findings"]:
        assert f["code"] in codes.REGISTRY, f["code"]
        EMITTED.add(f["code"])
    env["stderr"] = said.err
    return env


def codes_of(env: dict) -> list[str]:
    return [f["code"] for f in env["findings"]]
