"""The tests' compose project's own helpers (store/testing.py), without Docker: what `fresh_up` makes before
any test starts the page."""

from __future__ import annotations

import os
from pathlib import Path

import yaml

from pda import settings
from store import testing


def test_r11_fresh_up_makes_the_folder_its_compose_call_mounts(tmp_path, monkeypatch):
    """Round 11's infrastructure Low 2: `fresh_up` made the folder deploy/.env names, while its compose call
    passes its own PDA_QUALITY_DIR (which beats deploy/.env's). With an absolute cards_dir in the settings and
    another in deploy/.env, the folder made is the one compose mounts."""
    cards, elsewhere = tmp_path / "cards", tmp_path / "from-env-file"
    path = tmp_path / "settings.yaml"
    path.write_text(yaml.safe_dump({"quality": {"cards_dir": cards.as_posix()}}), encoding="utf-8")
    store = testing.TestStore(settings.load(path))
    deploy = tmp_path / "deploy"
    deploy.mkdir()
    (deploy / ".env").write_text(f"PDA_QUALITY_DIR={elsewhere.as_posix()}\n", encoding="utf-8")
    monkeypatch.setattr(settings, "REPO", tmp_path)            # deploy/.env read from this stand-in
    monkeypatch.delenv("PDA_QUALITY_DIR", raising=False)
    called = []
    monkeypatch.setattr(store, "compose", lambda *args, **kw: called.append(args))
    monkeypatch.setattr(store, "mark_tests", lambda: None)
    store.fresh_up()
    assert store.env["PDA_QUALITY_DIR"] == Path(os.path.realpath(cards)).as_posix()
    assert cards.is_dir() and not elsewhere.exists()
    assert ("up", "-d", "--wait", "store") in called
