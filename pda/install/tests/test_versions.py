"""INS-13, its questions' half: a newer manifest asks only what is new (docs/designs/install.md, sections 5.8 and
10). Files written at manifest N are read by a manifest N+1 with one question added and one renamed: `questions
--new` lists the added one alone, and the renamed one carries its answer. The tour's half (a step added is offered
as new) is test_tour.py's. A draft newer than the engine is refused."""

from __future__ import annotations

import dataclasses

import yaml

from pda.install import engine, manifest
from pda.install.tests.conftest import agent, codes_of


def _newer(monkeypatch) -> None:
    """Manifest 2: `tour.mock_ai` was `tour.mock` at manifest 1, and `tour.pace` is new."""
    added = manifest.Question("tour.pace", "tour", (), "choice", "one", choices=("one", "all"), since=2,
                              explain="One step at a time, or every step at once.")
    questions = (*manifest.QUESTIONS, added)
    monkeypatch.setattr(manifest, "MANIFEST_VERSION", 2)
    monkeypatch.setattr(manifest, "QUESTIONS", questions)
    monkeypatch.setattr(manifest, "BY_ID", {q.id: q for q in questions})
    monkeypatch.setattr(manifest, "RENAMED", {"tour.mock": "tour.mock_ai"})


def _draft_at_one(clone, answers: dict) -> None:
    path = clone / "build" / "install" / "draft.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"format": engine.DRAFT_FORMAT, "manifest": 1, "orientation": {"done": True},
                                    "answers": answers,
                                    "applied": None}), encoding="utf-8")


def test_a_newer_manifest_lists_the_added_question_alone_and_carries_the_renamed_ones_answer(clone, capsys,
                                                                                             monkeypatch):
    _draft_at_one(clone, {"machine.assistant": "standin", "demo.page": True, "tour.now": True, "tour.mock": False})
    _newer(monkeypatch)
    new = agent(capsys, "questions", "--new")
    assert [q["id"] for q in new["data"]["questions"]] == ["tour.pace"]
    assert "draft.migrated" in codes_of(new)
    said = next(f["message"] for f in new["findings"] if f["code"] == "draft.migrated")
    assert said.startswith("tour.mock: renamed tour.mock_ai")
    # the renamed one carries its answer, and is not asked again
    tour = agent(capsys, "questions", "--stage", "tour")
    current = {q["id"]: q["current"] for q in tour["data"]["questions"]}
    assert current["tour.mock_ai"] is False
    nxt = agent(capsys, "questions")
    assert [q["id"] for q in nxt["data"]["questions"]] == ["tour.pace"]
    # the next write is at the new version, under the new id
    assert agent(capsys, "answer", "tour.pace=one")["exit"] == 0
    written = yaml.safe_load((clone / "build" / "install" / "draft.yaml").read_text(encoding="utf-8"))
    assert written["manifest"] == 2 and written["answers"]["tour.mock_ai"] is False
    assert "tour.mock" not in written["answers"]


def test_a_removed_question_is_dropped_and_said(clone, capsys, monkeypatch):
    _draft_at_one(clone, {"machine.assistant": "standin", "demo.speed": "fast"})
    monkeypatch.setattr(manifest, "REMOVED", {"demo.speed": "the demo has one speed"})
    env = agent(capsys, "questions")
    assert env["exit"] == 0
    assert any(f["code"] == "draft.migrated" and "removed" in f["message"] for f in env["findings"])


def test_a_draft_newer_than_the_engine_is_refused(clone, capsys):
    path = clone / "build" / "install" / "draft.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"format: {engine.DRAFT_FORMAT}\nmanifest: {manifest.MANIFEST_VERSION + 1}\nanswers: {{}}\n",
                    encoding="utf-8")
    for argv in (["questions"], ["plan"], ["apply"], ["answer", "demo.page=true"], ["check"]):
        env = agent(capsys, *argv)
        assert env["exit"] == 2 and codes_of(env)[-1] == "draft.newer", argv


def test_every_question_says_the_manifest_version_that_added_it():
    assert all(1 <= q.since <= manifest.MANIFEST_VERSION for q in manifest.QUESTIONS)
    assert all(dataclasses.is_dataclass(q) for q in manifest.QUESTIONS)
