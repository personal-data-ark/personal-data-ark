"""INS-10: apply is idempotent and a change touches only its key (docs/designs/install.md, section 10); with the
draft, questions and answer of Part 2.1 around it."""

from __future__ import annotations

import os

from pda.install.tests.conftest import ALL, agent, codes_of


def _answer_all(capsys, extra: dict | None = None) -> dict:
    answers = {**ALL, **(extra or {})}
    pairs = [f"{k}={','.join(v) if isinstance(v, list) else str(v).lower() if isinstance(v, bool) else v}"
             for k, v in answers.items()]
    return agent(capsys, "answer", *pairs)


def _snapshot(root):
    return {p.relative_to(root).as_posix(): (p.read_bytes(), os.stat(p).st_mtime_ns)
            for p in root.rglob("*") if p.is_file()}


def test_the_questions_come_stage_by_stage_and_answers_are_kept_in_the_draft(clone, capsys):
    first = agent(capsys, "questions")
    assert first["exit"] == 0 and first["data"]["stage"] == "machine"
    assert first["data"]["format"] == "personal-data-ark/install-questions/1"
    assert [q["id"] for q in first["data"]["questions"]] == ["machine.assistant"]
    q = first["data"]["questions"][0]
    assert q["default"] == "standin" and q["current"] is None and q["default_why"].startswith("no NVIDIA")
    said = agent(capsys, "answer", "machine.assistant=model")
    assert said["exit"] == 0 and said["data"]["answers"] == [{"id": "machine.assistant", "ok": True}]
    again = agent(capsys, "questions")
    assert [q["id"] for q in again["data"]["questions"]] == ["assistant.small_gpu"]     # asked with the model
    assert (clone / "build" / "install" / "draft.yaml").exists()
    bad = agent(capsys, "answer", "assistant.small_gpu=maybe", "demo.page=no")
    assert bad["exit"] == 1 and codes_of(bad) == ["answer.invalid"]
    assert bad["data"]["answers"] == [{"id": "assistant.small_gpu", "ok": False, "error": "must be true or false"},
                                      {"id": "demo.page", "ok": True}]
    assert agent(capsys, "questions")["data"]["stage"] == "machine"


def test_a_second_apply_writes_no_file(clone, capsys):
    assert _answer_all(capsys, {"machine.assistant": "model", "assistant.small_gpu": True})["exit"] == 0
    first = agent(capsys, "apply")
    assert first["exit"] == 0, first
    assert {f["path"]: f["state"] for f in first["data"]["files"]} == {
        "settings.yaml": "written", "deploy/.env": "written", "deploy/services.local.yaml": "written"}
    before = _snapshot(clone)
    second = agent(capsys, "apply")
    assert {f["state"] for f in second["data"]["files"]} == {"unchanged"}
    assert second["data"]["keys"] == [] and second["data"]["env"] == []
    assert _snapshot(clone) == before


def test_a_change_touches_its_line_of_settings_and_the_assistants_lines_of_env_alone(clone, capsys):
    _answer_all(capsys, {"machine.assistant": "model", "assistant.small_gpu": True})
    agent(capsys, "apply")
    settings_before = (clone / "settings.yaml").read_text(encoding="utf-8").splitlines()
    env_before = (clone / "deploy" / ".env").read_text(encoding="utf-8").splitlines()
    assert agent(capsys, "answer", "assistant.small_gpu=false")["exit"] == 0
    dry = agent(capsys, "apply", "--dry-run")
    assert {f["path"]: f["state"] for f in dry["data"]["files"]}["settings.yaml"] == "would remove"
    assert (clone / "settings.yaml").read_text(encoding="utf-8").splitlines() == settings_before
    done = agent(capsys, "apply")
    assert done["data"]["keys"] == ["assistant.small_gpu"]
    assert set(done["data"]["env"]) == {"PDA_ASSISTANT_MODEL", "PDA_ASSISTANT_KV_CACHE", "PDA_SETTINGS_FILE"}
    # small_gpu false is the example's value: the file had that key alone, and goes
    assert [line for line in settings_before if not line.startswith("#")] == ["assistant:", "  small_gpu: true"]
    assert not (clone / "settings.yaml").exists()
    env_after = (clone / "deploy" / ".env").read_text(encoding="utf-8").splitlines()
    changed = {a.split("=")[0] for a, b in zip(env_before, env_after) if a != b}
    # with no settings.yaml left, the gateway mounts the example's file in place of the services' copy
    assert changed == {"PDA_ASSISTANT_MODEL", "PDA_ASSISTANT_KV_CACHE", "PDA_SETTINGS_FILE"}
    assert len(env_before) == len(env_after)


def test_a_change_that_keeps_a_file_changes_its_line_alone(clone, capsys):
    _answer_all(capsys, {"machine.assistant": "model", "assistant.small_gpu": True})
    assert agent(capsys, "answer", "assistant.num_ctx=131072")["exit"] == 0
    agent(capsys, "apply")
    before = (clone / "settings.yaml").read_text(encoding="utf-8").splitlines()
    env_before = (clone / "deploy" / ".env").read_text(encoding="utf-8").splitlines()
    assert agent(capsys, "answer", "assistant.small_gpu=false")["exit"] == 0
    done = agent(capsys, "apply")
    after = (clone / "settings.yaml").read_text(encoding="utf-8").splitlines()
    assert [b for b in before if b not in after] == ["  small_gpu: true"] and [a for a in after if a not in before] == []
    env_after = (clone / "deploy" / ".env").read_text(encoding="utf-8").splitlines()
    assert {a.split("=")[0] for a, b in zip(env_before, env_after) if a != b} == {"PDA_ASSISTANT_MODEL",
                                                                                 "PDA_ASSISTANT_KV_CACHE"}
    assert done["data"]["keys"] == ["assistant.small_gpu"]


def test_a_dry_run_after_an_apply_says_every_file_unchanged(clone, capsys):
    """The demo's first install (DR-342): `apply --dry-run` said deploy/.env and deploy/services.local.yaml "would
    write", and the real `apply` then said all three "unchanged". The dry run now derives the files as the apply does,
    and says what the apply will say."""
    _answer_all(capsys, {"machine.assistant": "model", "assistant.small_gpu": True})
    assert agent(capsys, "apply")["exit"] == 0
    before = _snapshot(clone)
    dry = agent(capsys, "apply", "--dry-run")
    assert {f["path"]: f["state"] for f in dry["data"]["files"]} == {
        "settings.yaml": "unchanged", "deploy/.env": "unchanged", "deploy/services.local.yaml": "unchanged"}
    assert dry["data"]["keys"] == [] and dry["data"]["env"] == []
    real = agent(capsys, "apply")
    assert [f["state"] for f in real["data"]["files"]] == [f["state"] for f in dry["data"]["files"]]
    assert _snapshot(clone) == before


def test_a_dry_run_says_what_the_apply_then_does_for_each_file(clone, capsys):
    """From nothing, and after a change: each file's state in the dry run is the apply's, in its "would" form."""
    would = {"would write": "written", "would remove": "removed: every value is the example's", "unchanged": "unchanged"}
    _answer_all(capsys, {"machine.assistant": "model", "assistant.small_gpu": True})
    for change in (None, "assistant.small_gpu=false"):
        if change:
            assert agent(capsys, "answer", change)["exit"] == 0
        dried = agent(capsys, "apply", "--dry-run")
        assert "files" in dried["data"], (change, [f["message"] for f in dried["findings"]])
        dry = {f["path"]: f["state"] for f in dried["data"]["files"]}
        real = agent(capsys, "apply")
        assert "files" in real["data"], (change, [f["message"] for f in real["findings"]])
        done = {f["path"]: f["state"] for f in real["data"]["files"]}
        assert {path: would[state] for path, state in dry.items()} == done, (change, dry, done)
