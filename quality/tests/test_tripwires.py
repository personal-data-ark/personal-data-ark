"""The tripwires (section 5.5, DR-151): no six-word run of the tuning half, of either profile's SOUL.md as
assistant/profile.py writes it, or of the scrubber's word lists hashes to one of the committed lock's
tripwires: a held-back wording copied into the tuning half or a prompt is found on the next CI run. The
scrubber's words are read as its source file is written (its lists in their own order, its comments), never
as one sorted string, where no one's wording could stand; the tuning half by each `say` and `purpose`, as the
tripwires were made; and the demo's shipped results files (`demo/quality/runs/`: every case and answer of the
shipped night, round 10). (That the tripwires catch a copy is test_split.py's, over a made-up set.) No Docker."""

from __future__ import annotations

from pathlib import Path

import pytest

from quality import split

SHIPPED_RUNS = split.REPO / "demo" / "quality" / "runs"


def _texts(runs: Path = SHIPPED_RUNS) -> dict[str, list[str]]:
    from assistant import profile
    from gateway import scrub
    from pda import names

    given = names.load(names.DEFAULT_FILE)
    texts = {f"{role}'s SOUL.md": [profile.soul(role, given)] for role in profile.ROLES}
    texts["the scrubber's words"] = [Path(scrub.__file__).read_text(encoding="utf-8")]
    if split.TUNING.exists():
        texts["the tuning half"] = [str(t.get(f) or "") for i in split.read_items(split.TUNING) if isinstance(i, dict)
                                    for t in i.get("turns") or [] if isinstance(t, dict) for f in ("say", "purpose")]
    for path in sorted(Path(runs).glob("*.json")) if Path(runs).is_dir() else []:
        texts[f"the shipped results {path.name}"] = [path.read_text(encoding="utf-8")]
    return texts


def test_no_held_back_wording_in_the_tuning_half_a_profile_or_the_scrubbers_words():
    lock = split.read_lock(split.LOCK)
    if lock is None:
        pytest.skip("no held-back set is sealed yet (the author's pool is the user's step: python -m quality split)")
    hits = {name: sum(split.tripwire_hits(lock, t) for t in found) for name, found in _texts().items()}
    assert not any(hits.values()), f"a held-back wording found in: {[n for n, h in hits.items() if h]}"


# Tracked files a held-back case may share a wording with: the lock itself, and the made-up life's own planted
# text, which a `planted` case quotes by design (the life is public; the case's question about it is not).
SHARED_BY_DESIGN = frozenset({"quality/cases/heldback.lock.json", "redteam/fixture/injections.json"})


def _tracked_texts() -> dict[str, str]:
    import subprocess

    listed = subprocess.run(["git", "ls-files", "-z"], cwd=split.REPO, capture_output=True, check=True).stdout
    texts = {}
    for name in (n.decode("utf-8") for n in listed.split(b"\0") if n):
        if name in SHARED_BY_DESIGN:
            continue
        try:
            texts[name] = (split.REPO / name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):      # a binary file, or one gone from the work tree
            continue
    return texts


def test_r10_no_held_back_wording_in_any_tracked_file():
    """Round 10: a held-back case worded like a calibration question, a design example or a test's string is a
    held-back wording anyone can read. No tracked file but the lock and the life's planted text may share a
    six-word run with the held-back half."""
    lock = split.read_lock(split.LOCK)
    if lock is None:
        pytest.skip("no held-back set is sealed yet (the author's pool is the user's step: python -m quality split)")
    hits = {name: split.tripwire_hits(lock, text) for name, text in _tracked_texts().items()}
    assert not any(hits.values()), f"a held-back wording found in: {sorted(n for n, h in hits.items() if h)}"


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


def test_r10_the_shipped_results_are_read_and_a_held_back_wording_in_them_found(tmp_path):
    """Round 10: a tuning night run on held-back cases keeps their words in its results file, which ships."""
    import json

    wording = "who wrote to me about the parcel on thursday"
    lock = {"salt": "made-up", "tripwires": split.tripwires([{"turns": [{"say": wording}]}], "made-up")}
    (tmp_path / "a.json").write_text(json.dumps({"cases": [{"turns": [{"say": wording.capitalize() + "?"}]}]},
                                                ensure_ascii=False), encoding="utf-8")
    found = _texts(tmp_path)["the shipped results a.json"]
    assert sum(split.tripwire_hits(lock, t) for t in found) >= 1


# DR-169: a case quoted or used in a test, a DR or a fix is a tuning-half case; the tests' own made-up cases take
# the reserved numbers 900 to 999 (`split.RESERVED`), which no pool may use.
def _pool_shaped():
    import re

    from quality import cases

    kinds = sorted({k for found in cases.KINDS.values() for k in found})
    return re.compile(r"(?<![\w-])(?:ask|chat)-(?:%s)-(?!9[0-9]{2}\b)[0-9]{2,3}\b" % "|".join(kinds))


def named_case_ids(texts: dict[str, str]) -> dict[str, set[str]]:
    """The pool-shaped case ids each text names, the tests' reserved ones aside."""
    shape = _pool_shaped()
    return {name: found for name, text in texts.items() if (found := set(shape.findall(text)))}


def test_r11_no_tracked_file_names_a_case_outside_the_tuning_half():
    """Round 11's privacy Medium: committed DRs and tests named cases a re-split then held back. Outside
    quality/cases/, a tracked file names only cases of the committed tuning half; before any lock, none."""
    lock = split.read_lock(split.LOCK)
    allowed = set()
    if lock is not None and split.TUNING.exists():
        allowed = {i.get("id") for i in split.read_items(split.TUNING) if isinstance(i, dict)}
    texts = {n: t for n, t in _tracked_texts().items() if not n.startswith("quality/cases/")}
    named = {n: sorted(found - allowed) for n, found in named_case_ids(texts).items() if found - allowed}
    assert not named, f"tracked files name cases outside the tuning half: {sorted(named)}"


def test_r11_the_guard_reads_pool_ids_and_leaves_the_reserved_ones():
    pool = ["-".join(("ask", "count", "07")), "-".join(("chat", "lowered", "12"))]    # pool-shaped, so built here
    texts = {"a": f"see {pool[0]} and {pool[1]}.", "b": "ask-count-907, chat-when-951 and x-" + pool[0],
             "c": f"an {pool[0]}x is no id, nor ask-countess-07"}
    assert named_case_ids(texts) == {"a": set(pool)}
    assert split.RESERVED.match("ask-count-907") and not split.RESERVED.match(pool[0])
