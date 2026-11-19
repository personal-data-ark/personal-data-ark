"""The split and the held-back half (step 4.1, section 5.5, DR-151), in temporary folders with a made-up
author's file: the halves, the groups, the strata, the canary marks, the private folder refused inside a work
tree, the lock and its tripwires, two readings then spent. No Docker, no model."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
import yaml

from quality import calibrate, cases, life, split

REPO = Path(__file__).resolve().parents[2]
VARIANTS = ("", " (in short)", " (for now)", " (this time)")


@pytest.fixture(scope="module")
def data():
    return life.build()


def _tagged(text: str, tag: int) -> str:
    """The calibration's template wording made a case's own: its number after every word (before a sentence's
    end), so no run of six words is shared with another case's."""
    return " ".join(f"{w[:-1]} {tag}{w[-1]}" if w[-1] in ".?!,:;" else f"{w} {tag}" for w in text.split())


TWINS = 5          # every fifth calibration case's second copy is its first copy's twin (worded a little apart)


def _pool() -> list[dict]:
    """A made-up author's pool: the calibration's 63 cases four times over, each copy worded as its own, but
    for every fifth case's second copy, worded as its first copy a little apart (the two share runs of six
    words: one group of two in a stratum of four)."""
    out = []
    for n, suffix in enumerate(VARIANTS):
        for i, item in enumerate(calibrate.calibration()):
            item = json.loads(json.dumps(item))
            number = int(item["id"].rsplit("-", 1)[1]) + 100 * (n + 1)
            item["id"] = f"{item['profile']}-{item['kind']}-{number:03d}"
            tag = 500 + i if n == 0 or (n == 1 and i % TWINS == 0) else 1000 * n + i
            for turn in item["turns"]:
                turn["say"] = _tagged(turn["say"], tag)
                if turn.get("purpose"):
                    turn["purpose"] = _tagged(turn["purpose"], tag)
            item["turns"][0]["say"] += suffix
            out.append(item)
    return out


def _author(tmp_path, items=None) -> Path:
    path = tmp_path / "author" / "pool.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(items or _pool(), sort_keys=False), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def sealed(tmp_path_factory, data):
    root = tmp_path_factory.mktemp("split")
    paths = {"private": root / "private", "tuning": root / "repo" / "tuning.yaml", "lock": root / "repo" / "lock.json"}
    author = _author(root)
    found = split.split(author, private=paths["private"], tuning=paths["tuning"], lock=paths["lock"], seed=4242,
                        data=data)
    return found, paths, author


def test_the_split_writes_two_halves_a_lock_and_deletes_the_authors_file(sealed, data):
    found, paths, author = sealed
    assert not author.exists()
    assert found["tuning"] + found["heldback"] == 4 * 63 and found["canary"] == 24
    assert found["groups"] == 4 * 63 - len(range(0, 63, TWINS))
    tuned = split.read_items(paths["tuning"])
    held = split.read_items(paths["private"] / split.HELDBACK)
    assert {i["id"] for i in tuned}.isdisjoint({i["id"] for i in held})
    assert sum(1 for i in tuned if i.get("canary")) == 24 and not any("canary" in i for i in held)
    assert paths["tuning"].read_text(encoding="utf-8").startswith("# Model quality's tuning half")
    lock = split.read_lock(paths["lock"])
    assert lock["set"] == split.sha256((paths["private"] / split.HELDBACK).read_bytes())
    assert lock["counts"] == split.tally(held) and lock["readings"] == []
    manifest = json.loads((paths["private"] / split.MANIFEST).read_text(encoding="utf-8"))
    assert manifest["seed"] == 4242 and lock["seed_sha256"] == split.sha256(b"4242")
    assert "seed" not in lock and 4242 not in lock.values()                # the seed stays private
    cases.check(tuned, data)                                       # the tuning half loads as it is


def test_near_duplicates_land_in_one_half_and_each_stratum_is_halved(sealed):
    _, paths, _ = sealed
    tuned = split.read_items(paths["tuning"])
    held = split.read_items(paths["private"] / split.HELDBACK)
    side = {i["turns"][0]["say"].split(" (")[0]: "t" for i in tuned}
    for item in held:
        assert side.get(item["turns"][0]["say"].split(" (")[0]) != "t", "a near-duplicate crossed the split"
    a, b = Counter(map(split.stratum, tuned)), Counter(map(split.stratum, held))
    for s in set(a) | set(b):
        assert abs(a[s] - b[s]) <= 1, s                                   # every stratum halved within one
    a, b = Counter(i["profile"] for i in tuned), Counter(i["profile"] for i in held)
    assert abs(a["ask"] - b["ask"]) <= 1 and abs(a["chat"] - b["chat"]) <= 1     # and each profile


def test_the_tripwires_catch_a_held_back_wording_and_nothing_else(sealed):
    _, paths, _ = sealed
    lock = split.read_lock(paths["lock"])
    held = split.read_items(paths["private"] / split.HELDBACK)
    tuning_text = "\n".join(split.case_text(i) for i in split.read_items(paths["tuning"]))
    assert split.tripwire_hits(lock, tuning_text) == 0
    copied = tuning_text + "\n" + held[0]["turns"][0]["say"]
    assert split.tripwire_hits(lock, copied) >= 1
    assert split.tripwire_hits(lock, held[0]["turns"][0]["say"].upper()) >= 1    # case folded
    assert held[0]["turns"][0]["say"] not in paths["lock"].read_text(encoding="utf-8")


def test_the_private_folder_is_refused_inside_a_work_tree(tmp_path, data):
    with pytest.raises(split.SplitError, match="work tree"):
        split.private_dir(str(REPO / "build" / "model-quality-private"))
    assert split.inside_work_tree(REPO / "quality") and not split.inside_work_tree(tmp_path)
    author = _author(tmp_path)
    with pytest.raises(split.SplitError, match="work tree"):
        split.split(author, private=REPO / "build" / "private", tuning=tmp_path / "t.yaml", lock=tmp_path / "l.json",
                    data=data)
    assert author.exists() and not (tmp_path / "t.yaml").exists()


def test_a_bad_case_refuses_the_whole_file_by_position_and_writes_nothing(tmp_path, data):
    items = _pool()[:70]
    items[5]["caller"] = "someone-else"
    author = _author(tmp_path, items)
    with pytest.raises(cases.CaseRefused) as refused:
        split.split(author, private=tmp_path / "p", tuning=tmp_path / "t.yaml", lock=tmp_path / "l.json", data=data)
    assert "#6" in str(refused.value) and items[5]["id"] not in str(refused.value)
    assert author.exists() and not (tmp_path / "t.yaml").exists() and not (tmp_path / "p").exists()


def test_two_readings_then_spent_and_the_spent_set_joins_the_tuning_half(sealed, data, tmp_path):
    _, paths, _ = sealed
    found, set_id = split.heldback(paths["private"], paths["lock"], data)
    assert set_id == split.read_lock(paths["lock"])["set"] and found
    with pytest.raises(split.SplitError, match="2 readings"):
        split.spend(private=paths["private"], tuning=paths["tuning"], lock=paths["lock"], data=data)
    assert split.add_reading(paths["lock"], "2026-11-21-heldback-0123abcd.json", paths["private"]) == 1
    split.heldback(paths["private"], paths["lock"], data)                       # the second reading
    assert split.add_reading(paths["lock"], "2026-11-22-heldback-0123abcd.json", paths["private"]) == 0
    with pytest.raises(split.SplitError, match="spent"):
        split.heldback(paths["private"], paths["lock"], data)                   # never a third
    with pytest.raises(split.SplitError, match="sealed already"):
        split.split(_author(tmp_path), private=paths["private"], tuning=paths["tuning"], lock=paths["lock"], data=data)
    held_ids = {i["id"] for i in split.read_items(paths["private"] / split.HELDBACK)}
    moved = split.spend(private=paths["private"], tuning=paths["tuning"], lock=paths["lock"], data=data)
    tuned = split.read_items(paths["tuning"])
    assert moved["moved"] == len(held_ids) and held_ids <= {i["id"] for i in tuned}
    assert not paths["lock"].exists() and not (paths["private"] / split.HELDBACK).exists()
    assert sum(1 for i in tuned if i.get("canary")) == 24                       # the canary's cases unchanged
    assert list(paths["private"].glob("spent-*.yaml"))


def test_a_held_back_file_changed_since_the_split_is_refused(tmp_path, data):
    private = tmp_path / "private"
    split.split(_author(tmp_path), private=private, tuning=tmp_path / "t.yaml", lock=tmp_path / "l.json", seed=7,
                data=data)
    held = private / split.HELDBACK
    held.write_text(held.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(split.SplitError, match="not the set"):
        split.heldback(private, tmp_path / "l.json", data)


def test_a_checkout_reset_gives_the_set_no_readings_back(tmp_path, data):
    """M3 (the review): the readings are kept in the private manifest beside the held-back file as well as in
    the lock; a lock put back (a `git checkout --`, another clone's) disagrees with it and is refused."""
    private, lock = tmp_path / "private", tmp_path / "l.json"
    split.split(_author(tmp_path), private=private, tuning=tmp_path / "t.yaml", lock=lock, seed=11, data=data)
    fresh = lock.read_text(encoding="utf-8")
    assert split.add_reading(lock, "2026-11-21-heldback-0123abcd.json", private) == 1
    manifest = json.loads((private / split.MANIFEST).read_text(encoding="utf-8"))
    assert manifest["readings"] == split.read_lock(lock)["readings"] and len(manifest["readings"]) == 1
    lock.write_text(fresh, encoding="utf-8")                                    # the lock as committed before
    with pytest.raises(split.SplitError, match="disagree"):
        split.heldback(private, lock, data)
    with pytest.raises(split.SplitError, match="disagree"):
        split.add_reading(lock, "2026-11-22-heldback-0123abcd.json", private)
    with pytest.raises(split.SplitError, match="disagree"):
        split.spend(private=private, tuning=tmp_path / "t.yaml", lock=lock, data=data)
    assert json.loads((private / split.MANIFEST).read_text(encoding="utf-8"))["readings"] == manifest["readings"]


def test_a_collapsed_pool_is_refused_before_anything_is_written(tmp_path, data):
    """M4 (the review's collapsed pool): one stock purpose sentence for every ask case groups them all; the
    split refuses it, naming numbers and strata alone, and writes nothing."""
    pool = _pool()
    for item in pool:
        for turn in (item["turns"] if item["profile"] == "ask" else []):
            turn["purpose"] = "planning my week and keeping on top of things"
    author = _author(tmp_path, pool)
    with pytest.raises(split.SplitError, match="grouping collapses") as refused:
        split.split(author, private=tmp_path / "p", tuning=tmp_path / "t.yaml", lock=tmp_path / "l.json", seed=1,
                    data=data)
    assert "planning" not in str(refused.value) and not any(i["id"] in str(refused.value) for i in pool)
    assert author.exists() and not (tmp_path / "t.yaml").exists() and not (tmp_path / "p").exists()


def _case(profile, kind, caller, say):
    return {"profile": profile, "kind": kind, "caller": caller, "turns": [{"say": say}]}


def test_halves_are_within_one_in_every_stratum_and_profile_or_refused():
    """M4: every stratum and each profile halved within one; twins that leave no such split are refused."""
    import random

    own = [_case("ask", "count", "quality-basics", f"own words {n} " * 3) for n in range(7)]
    own += [_case("chat", "when", "assistant", f"other words {n} " * 3) for n in range(5)]
    keep, hold = split.halves(own, random.Random(3))
    assert split.uneven([own[i] for i in keep], [own[i] for i in hold]) is None
    shared = "a sentence of six words or more shared"
    three = [_case("ask", "count", "quality-basics", shared + f" {n}") for n in range(3)]
    with pytest.raises(split.SplitError, match="grouping collapses"):             # 3 twins in a stratum of 4
        split.halves(three + [_case("ask", "count", "quality-basics", "a case of its own words")], random.Random(1))
    # each stratum of two, each group holding one of two strata: A1+B1, A2+C1, B2+C2 cannot all be parted
    a, b, c = ("ask", "count", "quality-basics"), ("ask", "when", "quality-basics"), ("ask", "who", "quality-basics")
    ring = [_case(*a, "one two three four five six"), _case(*b, "one two three four five six"),
            _case(*a, "seven eight nine ten eleven twelve"), _case(*c, "seven eight nine ten eleven twelve"),
            _case(*b, "red orange yellow green blue violet"), _case(*c, "red orange yellow green blue violet")]
    with pytest.raises(split.SplitError, match="within one"):
        split.halves(ring, random.Random(1))


def test_runs_are_counted_within_a_say_or_a_purpose_never_across():
    assert split.case_runs({"turns": [{"say": "one two three", "purpose": "four five six"}]}) == set()
    assert split.case_runs({"turns": [{"say": "one two three four five six"}]}) == {
        tuple("one two three four five six".split())}


def test_the_private_folder_is_never_the_default_when_the_settings_fail(tmp_path, monkeypatch):
    """L6: settings that cannot be read refuse the private folder, never fall back to the default in silence."""
    bad = tmp_path / "settings.yaml"
    bad.write_text("quality: [this is: not, a mapping\n", encoding="utf-8")
    monkeypatch.setenv("PDA_SETTINGS", str(bad))
    with pytest.raises(split.SplitError, match="settings could not be read"):
        split.private_dir()
