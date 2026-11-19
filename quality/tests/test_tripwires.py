"""The tripwires (section 5.5, DR-151): no six-word run of the tuning half, of either profile's SOUL.md as
assistant/profile.py writes it, or of the scrubber's word lists hashes to one of the committed lock's
tripwires: a held-back wording copied into the tuning half or a prompt is found on the next CI run. The
scrubber's words are read as its source file is written (its lists in their own order, its comments), never
as one sorted string, where no one's wording could stand; the tuning half by each `say` and `purpose`, as the
tripwires were made. (That the tripwires catch a copy is test_split.py's, over a made-up set.) No Docker."""

from __future__ import annotations

from pathlib import Path

import pytest

from quality import split


def _texts() -> dict[str, list[str]]:
    from assistant import profile
    from gateway import scrub
    from pda import names

    given = names.load(names.DEFAULT_FILE)
    texts = {f"{role}'s SOUL.md": [profile.soul(role, given)] for role in profile.ROLES}
    texts["the scrubber's words"] = [Path(scrub.__file__).read_text(encoding="utf-8")]
    if split.TUNING.exists():
        texts["the tuning half"] = [str(t.get(f) or "") for i in split.read_items(split.TUNING) if isinstance(i, dict)
                                    for t in i.get("turns") or [] if isinstance(t, dict) for f in ("say", "purpose")]
    return texts


def test_no_held_back_wording_in_the_tuning_half_a_profile_or_the_scrubbers_words():
    lock = split.read_lock(split.LOCK)
    if lock is None:
        pytest.skip("no held-back set is sealed yet (the author's pool is the user's step: python -m quality split)")
    hits = {name: sum(split.tripwire_hits(lock, t) for t in found) for name, found in _texts().items()}
    assert not any(hits.values()), f"a held-back wording found in: {[n for n, h in hits.items() if h]}"


def test_the_texts_the_tripwires_read_are_there():
    texts = _texts()
    assert {"ask's SOUL.md", "chat's SOUL.md", "the scrubber's words"} <= set(texts)
    assert all(len(split.words(t[0])) >= split.RUN for t in texts.values())
    from gateway import scrub

    assert {w.casefold() for w in scrub.KEEP} <= set(split.words(texts["the scrubber's words"][0]))   # as written


def test_a_wording_pasted_into_the_scrubbers_file_would_be_found():
    """L7: the salted runs of a made-up held-back case, and the scrubber's file with that wording pasted in."""
    wording = "who wrote to me about the parcel on thursday"
    lock = {"salt": "made-up", "tripwires": split.tripwires([{"turns": [{"say": wording}]}], "made-up")}
    source = _texts()["the scrubber's words"][0]
    assert split.tripwire_hits(lock, source) == 0
    assert split.tripwire_hits(lock, source + f"\n# {wording}\n") >= 1
