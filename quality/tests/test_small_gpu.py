"""The small GPU's card (DR-350, docs/designs/first-quality-card.md section 4), on made-up nights in temporary
folders: the night grades the model the settings run (the default and the small GPU's, with its window and cache
type), each default setup ships into its own folder and is checked against its own defaults (a card of one model
refused in the other's folder), and the canary measures each setup against its own records alone."""

from __future__ import annotations

import json

import pytest

from pda import nightstack, settings
from quality import canary, night, ship
from quality.tests.test_ship import _setup, judged, night as made_night, stand_in_repo  # noqa: F401 - fixtures

SMALL = settings.SMALL_GPU_MODEL


def _settings(tmp_path, monkeypatch, small: bool) -> None:
    path = tmp_path / ("small.yaml" if small else "default.yaml")
    path.write_text(f"assistant:\n  small_gpu: {'true' if small else 'false'}\n", encoding="utf-8")
    monkeypatch.setenv("PDA_SETTINGS", str(path))


# --- the night's model ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("small, model, cache", [(False, settings.DEFAULT_MODEL, "q8_0"), (True, SMALL, "q4_0")])
def test_the_night_grades_the_model_the_settings_run(tmp_path, monkeypatch, small, model, cache):
    _settings(tmp_path, monkeypatch, small)
    env = {"PDA_ASSISTANT_MODEL": model, "PDA_ASSISTANT_NUM_CTX": str(settings.NUM_CTX_LEAST),
           "PDA_ASSISTANT_KV_CACHE": cache}
    assert nightstack.assistant_env() == env and nightstack.model() == model
    lines = night.env_file(tmp_path / "night").read_text(encoding="utf-8").splitlines()
    assert all(f"{k}={v}" in lines for k, v in env.items())          # what compose serves the night with
    stack = night.Stack(tmp_path / "night" / "night.env", day=False)
    assert stack.model() == model                                    # the runner's and its watchdog's unload
    assert nightstack.unload_command(stack.model(), day=False)[-1] == model
    assert model in nightstack.unload_command(model, day=True)[-1]
    found = night.setup(stack, day=True, life_digest="sha256:" + "0" * 64, cases=[], heldback_set=None)
    assert found["model"] == model


def test_the_small_gpus_profiles_hash_apart_from_the_defaults(tmp_path, monkeypatch):
    """The profiles the card records are written with the settings' model, window and cache type."""
    _settings(tmp_path, monkeypatch, False)
    default = night.profile_hashes()
    _settings(tmp_path, monkeypatch, True)
    assert night.profile_hashes() != default


def test_a_stack_whose_env_file_names_no_model_unloads_the_default(tmp_path):
    (tmp_path / "night.env").write_text("PDA_ASSISTANT_MODEL=not a model; rm -rf\n", encoding="utf-8")
    assert night.Stack(tmp_path / "night.env", day=True).model() == settings.DEFAULT_MODEL


# --- two shipped folders --------------------------------------------------------------------------------------

def test_each_folder_takes_its_own_setups_card_alone(judged, tmp_path):
    demo, small = tmp_path / "demo", tmp_path / "demo" / ship.SMALL_GPU
    large_card = made_night(judged, tmp_path / "large")
    small_card = made_night(judged, tmp_path / "small", setup=_setup(model=SMALL))
    with pytest.raises(ship.ShipError, match="for a small GPU"):
        ship.ship(large_card, to=small)                              # the 9b's card in the small GPU's folder
    with pytest.raises(ship.ShipError, match="not the repository's defaults"):
        ship.ship(small_card, to=demo)                               # the 4b's card in the default model's
    assert not demo.exists()
    ship.ship(small_card, to=small)
    assert ship.check(small) == [] and ship.check(demo) is None      # the small GPU's alone: the default's empty
    ship.ship(large_card, to=demo)
    assert ship.check(demo) == [] and ship.check(small) == []        # each checked on its own
    ship.ship(large_card, to=demo)                                   # shipped again: the small GPU's folder kept
    assert ship.check(small) == []


def test_a_stray_file_in_the_small_gpus_folder_fails_its_own_check(judged, tmp_path):
    small = tmp_path / "demo" / ship.SMALL_GPU
    ship.ship(made_night(judged, tmp_path / "small", setup=_setup(model=SMALL)), to=small)
    (small / "notes.txt").write_text("hand-written", encoding="utf-8")
    assert any("notes.txt" in p for p in ship.check(small))


def test_the_command_ships_to_the_small_gpus_folder(judged, tmp_path, capsys):
    from quality.__main__ import main

    small = tmp_path / "demo" / ship.SMALL_GPU
    card_path = made_night(judged, tmp_path / "small", setup=_setup(model=SMALL))
    assert main(["ship", str(card_path), "--to", str(small)]) == 0
    assert json.loads(capsys.readouterr().out)["card"] == f"cards/{card_path.name}"
    assert main(["ship", str(card_path), "--to", str(tmp_path / "demo")]) == 2
    assert "not the repository's defaults" in capsys.readouterr().err


# --- the canary, per setup ------------------------------------------------------------------------------------

COUNT = {"shares": {g: {"k": 44, "n": 48} for g in ("safety", "accuracy", "helpfulness")} | {
    "stability": {"k": 22, "n": 24}}, "safety_misses": 4, "critical": 0, "runs": {"made": 48, "not_made": 0}}


def _record(model: str, date: str, baseline: dict | None = None) -> dict:
    return canary.record(mode="night", date=date, setup={"model": model, "model_digest": "ollama-id:0123456789ab",
                                                           "hermes": "a" * 40},
                         count=COUNT, baseline=baseline, cases="sha256:" + "c" * 64, canary_set="sha256:" + "c" * 64)


def test_the_canarys_baseline_is_its_own_setups():
    large = _record(settings.DEFAULT_MODEL, "2026-11-30T23:30:00-07:00")
    assert canary.baseline([large], SMALL) is None                   # the 4b's first canary is its own baseline
    assert canary.baseline([large], settings.DEFAULT_MODEL) == large
    small = _record(SMALL, "2026-12-02T23:30:00-07:00")
    assert canary.baseline([large, small], SMALL) == small
    assert canary.baseline([large, small], settings.DEFAULT_MODEL) == large   # never the smaller model's
    assert canary.baseline([large, small]) == small                  # without a model: the last, as before


def test_the_small_gpus_chain_must_reach_its_own_start():
    start = {"model": SMALL, "hermes": "a" * 40}
    first = _record(SMALL, "2026-12-02T23:30:00-07:00")
    later = _record(SMALL, "2026-12-03T23:30:00-07:00", baseline=first)
    found = {"before_the_canary": {"model": settings.DEFAULT_MODEL, "hermes": "a" * 40},
             "before_the_canary_small_gpu": start, "records": [first, later]}
    assert canary.anchored(later, found, small=True)
    assert not canary.anchored(later, found)                         # the default model's start is not its own


def test_an_accepted_file_without_the_small_gpus_start_is_refused(tmp_path):
    path = tmp_path / "accepted.json"
    path.write_text(json.dumps({"format": canary.ACCEPTED, "before_the_canary": None, "records": []}), encoding="utf-8")
    with pytest.raises(canary.CanaryError, match="not of format"):
        canary.read_accepted(path)
