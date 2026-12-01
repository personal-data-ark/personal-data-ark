"""MQ-9: the demo's shipped card is a real night's, unedited (section 9 of the design, DR-156). CI's tests job
(no Docker, no GPU) checks `demo/quality/` as `python -m quality ship` wrote it: the card's format and seal, its
results file's digest, its grades and misses graded again from those results by today's judges, its setup the
repository's defaults (or marked in shipped.json as from an earlier setup, by `python -m quality ship --earlier`),
and no file it does not name.

Until the first real night is shipped (Part 7.2, the user's step) the folder is empty and the test says so."""

from __future__ import annotations

import pytest

from quality import ship


def test_the_shipped_card_is_a_real_runs_unedited():
    _passes(ship.DEMO)


def test_the_small_gpus_shipped_card_is_a_real_runs_unedited():
    """DR-350: demo/quality/small-gpu/, the small GPU's card (qwen3.5:4b), checked against the small GPU's
    defaults, as `python -m quality ship CARD --to demo/quality/small-gpu` wrote it."""
    _passes(ship.DEMO / ship.SMALL_GPU)


def _passes(folder) -> None:
    problems = ship.check(folder, ship.REPO)
    if problems is None:
        pytest.skip("no card shipped yet: demo/quality/ stays empty until the first real night is shipped with "
                    "`python -m quality ship` (the design's Part 7.2, the user's step)")
    assert problems == [], problems


def test_a_card_on_an_earlier_setup_passes_marked_and_fails_unmarked(tmp_path, capsys, monkeypatch):
    """M3: after a change of HERMES_PIN, the shipped card passes once `python -m quality ship --earlier` has marked
    it, and fails unmarked (here on a made-up night shipped under the earlier pin, against today's repository: a
    stand-in with the real defaults and the made-up tuning half the card ran, round 10)."""
    from quality.__main__ import main
    from quality.tests.test_ship import _repo, _setup, made_up_runs, make_repo, night

    monkeypatch.setattr(ship, "REPO", make_repo(tmp_path / "today"))
    earlier = _repo(tmp_path, "e" * 40)
    made = made_up_runs()
    demo = tmp_path / "demo"
    ship.ship(night(made, tmp_path / "night", setup=_setup(hermes="e" * 40)), to=demo, repo=earlier)
    with pytest.raises(AssertionError, match="does not mark it"):
        _passes(demo)
    assert main(["ship", "--earlier", "--to", str(demo)]) == 0
    assert "its hermes differ" in capsys.readouterr().out
    _passes(demo)
