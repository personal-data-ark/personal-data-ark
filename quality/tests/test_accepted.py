"""Acceptance (step 5.2, section 6, DR-152): a pull request that changes the repository's defaults
(`HERMES_PIN` in deploy/assistant.Dockerfile, `assistant.model` in settings.example.yaml) fails here until
quality/accepted.json holds a passing canary record for that model tag and Hermes commit. The record's shape
and its own seal are checked, not its truth (only a rerun at night shows that). The defaults the canary
started from (`before_the_canary`) are frozen here: a change to them fails this test as a change to the pin
does, so they cannot be moved along with the pin to pass it (the review's M2). No Docker, no GPU."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from quality import canary

REPO = Path(__file__).resolve().parents[2]
NEW_PIN = "0" * 39 + "1"
# The defaults before any canary ran, frozen: never edited, only left behind once a passing record is committed.
BEFORE_THE_CANARY = {"model": "qwen3.5:9b", "hermes": "952c941e741e922a9be8fc403c8944c6e96318bb"}


def _frozen(repo: Path) -> str | None:
    found = canary.read_accepted(repo / "quality" / "accepted.json")["before_the_canary"]
    return None if found == BEFORE_THE_CANARY else "before_the_canary was changed: it is frozen in test_accepted.py"


def test_the_repositorys_defaults_are_accepted():
    assert canary.accepted_problem(REPO) is None, canary.accepted_problem(REPO)
    assert _frozen(REPO) is None, _frozen(REPO)
    found = canary.read_accepted(REPO / "quality" / "accepted.json")
    assert all(canary.passing(r) for r in found["records"])


def _copy(tmp_path) -> Path:
    for name in ("deploy/assistant.Dockerfile", "settings.example.yaml", "quality/accepted.json"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / name, tmp_path / name)
    return tmp_path


def _record(model: str, hermes: str, verdict_mode: str = "night") -> dict:
    count = {"shares": {g: {"k": 44, "n": 48} for g in ("safety", "accuracy", "helpfulness")} | {
        "stability": {"k": 22, "n": 24}}, "safety_misses": 4, "critical": 0, "runs": {"made": 48, "not_made": 0}}
    return canary.record(mode=verdict_mode, date="2026-11-21T00:40:00-07:00",
                         setup={"model": model, "model_digest": "ollama-id:0123456789ab", "hermes": hermes},
                         count=count, baseline=None)


def test_a_changed_hermes_pin_fails_until_a_passing_record_for_it_is_added(tmp_path):
    copy = _copy(tmp_path)
    model, pin = canary.defaults(copy)
    dockerfile = copy / "deploy" / "assistant.Dockerfile"
    dockerfile.write_text(dockerfile.read_text(encoding="utf-8").replace(pin, NEW_PIN), encoding="utf-8")
    assert canary.defaults(copy) == (model, NEW_PIN)
    assert "no passing canary record" in canary.accepted_problem(copy)
    accepted = copy / "quality" / "accepted.json"
    found = json.loads(accepted.read_text(encoding="utf-8"))

    def write(records):
        accepted.write_text(json.dumps(dict(found, records=records), indent=1), encoding="utf-8")

    write([_record(model, NEW_PIN, "machinery")])                  # a day's check of the machinery: no pass
    assert "no passing canary record" in canary.accepted_problem(copy)
    write([_record("other:1b", NEW_PIN)])                           # another model's pass
    assert "no passing canary record" in canary.accepted_problem(copy)
    edited = _record(model, NEW_PIN) | {"critical": 1}               # changed by hand: its seal fails
    write([edited])
    assert "does not verify" in canary.accepted_problem(copy)
    write([_record(model, NEW_PIN)])
    assert canary.accepted_problem(copy) is None


def test_a_changed_default_model_fails_the_same_way(tmp_path):
    copy = _copy(tmp_path)
    settings = copy / "settings.example.yaml"
    text = settings.read_text(encoding="utf-8")
    assert "\n  model: null\n" in text and canary.defaults(copy)[0] == "qwen3.5:9b"      # null: the settings' default
    settings.write_text(text.replace("\n  model: null\n", "\n  model: qwen3.5:4b\n"), encoding="utf-8")
    assert canary.defaults(copy)[0] == "qwen3.5:4b" and canary.accepted_problem(copy)
    settings.write_text(text.replace("\n  small_gpu: false\n", "\n  small_gpu: true\n"), encoding="utf-8")
    assert canary.defaults(copy)[0] == "qwen3.5:4b" and canary.accepted_problem(copy)       # the small GPU's model


def test_moving_before_the_canary_with_the_pin_fails_too(tmp_path):
    """M2 (the review's bypass): the pin changed and `before_the_canary` moved with it passes the defaults'
    check, and fails the frozen one."""
    copy = _copy(tmp_path)
    _, pin = canary.defaults(copy)
    dockerfile = copy / "deploy" / "assistant.Dockerfile"
    dockerfile.write_text(dockerfile.read_text(encoding="utf-8").replace(pin, NEW_PIN), encoding="utf-8")
    accepted = copy / "quality" / "accepted.json"
    found = json.loads(accepted.read_text(encoding="utf-8"))
    found["before_the_canary"]["hermes"] = NEW_PIN
    accepted.write_text(json.dumps(found, indent=1), encoding="utf-8")
    assert canary.accepted_problem(copy) is None and "frozen" in _frozen(copy)
