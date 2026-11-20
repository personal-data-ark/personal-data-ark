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
    assert found["notes"] == []           # DR-166: the draw never marks a planted case no canary word reaches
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
    assert moved["moved"] == len(held_ids) and held_ids <= {i["id"] for i in tuned} and moved["notes"] == []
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


# --- round 10: the lock writes digits alone (DR-151) ----------------------------------------------------------

def _hex_form_hits(lock: dict, text: str) -> int:
    """Format 1's tripwire test, as it was: the salted SHA-256 of each run as hex, looked up among hex strings."""
    import hashlib

    wires = set(lock.get("tripwires") or [])
    salt = lock.get("salt") or ""
    return sum(1 for r in split.runs(text) if hashlib.sha256((salt + " ".join(r)).encode("utf-8")).hexdigest() in wires)


def test_r10_a_fresh_lock_holds_no_letter_in_any_value_and_still_agrees_with_the_manifest(tmp_path, data):
    """The privacy check twice refused a fresh lock: a run of hex letters in one random hash matched a private
    term by chance. Every value of the lock is digits now (the fixed keys and the format string aside); in memory
    the set's id is `sha256:<hex>` again, the private manifest keeps hex, and the two are compared as one."""
    import re

    private, lock = tmp_path / "private", tmp_path / "l.json"
    split.split(_author(tmp_path), private=private, tuning=tmp_path / "t.yaml", lock=lock, data=data)  # a random seed
    text = lock.read_text(encoding="utf-8")
    assert set(json.loads(text)) == {"format", "set", "counts", "seed_sha256", "tuning_listed", "readings", "salt",
                                     "tripwires"}
    values = re.sub(r'"[^"\\]*"\s*:', "", text.replace(json.dumps(split.LOCK_FORMAT), ""))
    assert not re.search(r"[A-Za-z]", values), "a letter in a value of the lock"
    stored = json.loads(text)
    assert len(stored["tripwires"]) > 100 and all(len(w) == split.DIGITS for w in stored["tripwires"])
    assert len(stored["salt"]) == split.SALT_DIGITS and len(stored["set"]) == split.DIGITS
    manifest = json.loads((private / split.MANIFEST).read_text(encoding="utf-8"))
    sealed = split.read_lock(lock)
    assert manifest["sha256"]["heldback"].startswith("sha256:")                    # the manifest keeps hex
    assert sealed["set"] == manifest["sha256"]["heldback"] == split.sha256((private / split.HELDBACK).read_bytes())
    assert int(stored["set"]) == int(sealed["set"].split(":", 1)[1], 16)
    found, set_id = split.heldback(private, lock, data)                        # DR-154's agreement check passes
    assert found and set_id == sealed["set"]
    assert split.add_reading(lock, "2026-11-21-heldback-0123abcd.json", private) == 1
    assert split.read_lock(lock)["set"] == set_id and json.loads(lock.read_text(encoding="utf-8"))["set"] == stored["set"]
    # The reading's card name holds the setup's hex: the lock writes it as the decimal number of its bytes.
    after = lock.read_text(encoding="utf-8")
    assert not re.search(r"[A-Za-z]", re.sub(r'"[^"\\]*"\s*:', "", after.replace(json.dumps(split.LOCK_FORMAT), "")))
    assert split.read_lock(lock)["readings"][0]["card"] == "2026-11-21-heldback-0123abcd.json"
    assert split.readings(private, split.read_lock(lock))[0]["card"] == "2026-11-21-heldback-0123abcd.json"
    other = dict(manifest, sha256=dict(manifest["sha256"], heldback="sha256:" + "0" * 64))
    (private / split.MANIFEST).write_text(json.dumps(other), encoding="utf-8")
    with pytest.raises(split.SplitError, match="not the set the lock seals"):
        split.heldback(private, lock, data)


def test_r10_the_digit_form_lock_finds_exactly_what_the_hex_form_did(tmp_path):
    """The tripwire test's strength unchanged: the same six-word runs, the same salted SHA-256, compared as the
    same 256-bit number. For a made-up set, a hex-form (format 1) and a digit-form lock give identical hits."""
    import hashlib

    pool = _pool()
    held, other = pool[:24], pool[100:130]
    salt = "000123456789012345678901234567890123456"
    hex_lock = {"salt": salt, "tripwires": sorted({hashlib.sha256((salt + " ".join(r)).encode("utf-8")).hexdigest()
                                                   for i in held for r in split.case_runs(i)})}
    path = tmp_path / "l.json"
    path.write_text(split.lock_text({"format": split.LOCK_FORMAT, "set": "sha256:" + "ab" * 32, "readings": [],
                                     "salt": salt, "tripwires": split.tripwires(held, salt)}), encoding="utf-8")
    digit_lock = split.read_lock(path)
    assert {int(w, 16) for w in hex_lock["tripwires"]} == {int(w) for w in digit_lock["tripwires"]}
    say = held[3]["turns"][0]["say"]
    texts = ["", "\n".join(split.case_text(i) for i in other), say, say.upper(), "Before it: " + say + " and after.",
             "\n".join(split.case_text(i) for i in held), "\n".join(split.case_text(i) for i in other + held[:2]),
             " ".join(split.words(say)[:5])]
    hits = [(_hex_form_hits(hex_lock, t), split.tripwire_hits(digit_lock, t)) for t in texts]
    assert all(a == b for a, b in hits), hits
    assert hits[1][0] == 0 and hits[2][0] >= 1 and hits[5][0] > hits[2][0] and hits[7][0] == 0


def test_r10_a_format_1_lock_or_a_hex_value_is_refused(tmp_path):
    """No format-1 lock was ever merged: it is refused, not read; and a format-2 lock with a hex value too."""
    path = tmp_path / "l.json"
    good = {"format": split.LOCK_FORMAT, "set": "1" * split.DIGITS, "readings": [], "salt": "42",
            "tripwires": ["1" * split.DIGITS]}
    path.write_text(json.dumps(good), encoding="utf-8")
    assert split.read_lock(path)["set"] == f"sha256:{int('1' * split.DIGITS):064x}"
    for bad in ({"format": "personal-data-ark/model-quality-heldback-lock/1", "set": "sha256:" + "a" * 64},
                {"set": "sha256:" + "a" * 64}, {"set": "a" * 64}, {"tripwires": ["f" * 64]}, {"salt": "0a1b"},
                {"seed_sha256": "sha256:" + "a" * 64}):
        path.write_text(json.dumps(good | bad), encoding="utf-8")
        with pytest.raises(split.SplitError, match="format|digits"):
            split.read_lock(path)


# --- DR-169: the tuning half fixed by a list ----------------------------------------------------------------------

def _drawn_ids(seed: int = 99) -> tuple[list[dict], list[str], list[str]]:
    """A made-up pool and a valid partition of it (a drawn split's), as the tuning and the held-back ids."""
    import random

    items = _pool()
    keep, hold = split.halves(items, random.Random(seed))
    return items, [items[i]["id"] for i in keep], [items[i]["id"] for i in hold]


def test_r11_a_listed_tuning_half_is_exactly_the_list_and_the_seed_still_draws_the_canary(tmp_path, data):
    items, tuned_ids, held_ids = _drawn_ids()
    canaries = []
    for seed in (5, 5, 6):
        root = tmp_path / f"run{len(canaries)}"
        private, tuning, lock = root / "private", root / "repo" / "t.yaml", root / "repo" / "l.json"
        found = split.split(_author(root, items), private=private, tuning=tuning, lock=lock, seed=seed, data=data,
                            tuning_ids=list(reversed(tuned_ids)))
        tuned = split.read_items(tuning)
        held = split.read_items(private / split.HELDBACK)
        assert [i["id"] for i in tuned] == [i["id"] for i in items if i["id"] in set(tuned_ids)]
        assert {i["id"] for i in held} == set(held_ids) and found["canary"] == 24
        canaries.append({i["id"] for i in tuned if i.get("canary")})
        assert canaries[-1] <= set(tuned_ids)                        # the canary's cases come from the tuning half
        stored = json.loads(lock.read_text(encoding="utf-8"))
        assert stored["tuning_listed"] == 1 and split.read_lock(lock)["seed_sha256"] == split.sha256(str(seed).encode())
        assert json.loads((private / split.MANIFEST).read_text(encoding="utf-8"))["tuning_listed"] == 1
        assert split.tripwire_hits(split.read_lock(lock), "\n".join(split.case_text(i) for i in tuned)) == 0
    assert canaries[0] == canaries[1] and canaries[0] != canaries[2]      # the seed decides the draw


def test_r11_a_drawn_split_says_so_in_the_lock(tmp_path, data):
    lock = tmp_path / "l.json"
    split.split(_author(tmp_path), private=tmp_path / "p", tuning=tmp_path / "t.yaml", lock=lock, seed=2, data=data)
    assert json.loads(lock.read_text(encoding="utf-8"))["tuning_listed"] == 0


def _refused(tmp_path, data, items, ids, match):
    author = _author(tmp_path, items)
    with pytest.raises(split.SplitError, match=match) as caught:
        split.split(author, private=tmp_path / "p", tuning=tmp_path / "t.yaml", lock=tmp_path / "l.json", seed=1,
                    data=data, tuning_ids=ids)
    assert author.exists() and not (tmp_path / "t.yaml").exists() and not (tmp_path / "p").exists()
    assert not any(i in str(caught.value) for i in ids or [])               # counts alone, never an id
    return caught.value


def test_r11_a_tuning_list_with_an_unknown_or_twice_listed_id_is_refused(tmp_path, data):
    items, tuned_ids, _ = _drawn_ids()
    _refused(tmp_path / "a", data, items, tuned_ids[:-1] + ["ask-count-901"], "1 id.* not in the author's pool")
    _refused(tmp_path / "b", data, items, tuned_ids[:-1] + tuned_ids[:1], "listed twice")


def test_r11_a_tuning_list_that_is_not_half_the_pool_is_refused(tmp_path, data):
    items, tuned_ids, held_ids = _drawn_ids()
    _refused(tmp_path / "a", data, items, tuned_ids[:-1], "not half of the pool")
    _refused(tmp_path / "b", data, items, tuned_ids + held_ids[:1], "not half of the pool")


def _singles(items):
    return {items[g[0]]["id"] for g in split.groups(items) if len(g) == 1}


def test_r11_a_lopsided_tuning_list_is_refused(tmp_path, data):
    items, tuned_ids, held_ids = _drawn_ids()
    by_id = {i["id"]: i for i in items}
    singles = _singles(items)
    out = next(i for i in tuned_ids if i in singles)
    into = next(i for i in held_ids if i in singles and split.stratum(by_id[i]) != split.stratum(by_id[out]))
    lopsided = [into if i == out else i for i in tuned_ids]
    _refused(tmp_path, data, items, lopsided, "does not halve every stratum")


def test_r11_a_tuning_list_parting_near_duplicates_is_refused(tmp_path, data):
    items, tuned_ids, held_ids = _drawn_ids()
    by_id = {i["id"]: i for i in items}
    twins = next([items[n]["id"] for n in g] for g in split.groups(items) if len(g) == 2
                 and items[g[0]]["id"] in tuned_ids and items[g[1]]["id"] in tuned_ids)
    into = next(i for i in held_ids if i in _singles(items) and split.stratum(by_id[i]) == split.stratum(by_id[twins[0]]))
    parted = [into if i == twins[0] else i for i in tuned_ids]
    _refused(tmp_path, data, items, parted, "1 group.* would straddle the halves")


def test_r11_the_tuning_ids_file_skips_blank_and_comment_lines(tmp_path):
    path = tmp_path / "ids.txt"
    path.write_bytes(b"# the tuning half\r\nask-count-901\r\n\r\n  chat-when-902  \n")
    assert split.read_tuning_ids(path) == ["ask-count-901", "chat-when-902"]
    from quality.__main__ import parser

    args = parser().parse_args(["split", "pool.yaml", "--tuning-ids", str(path)])
    assert args.tuning_ids == path and args.author == Path("pool.yaml")


def test_r11_a_lock_whose_tuning_listed_is_not_a_digit_is_refused(tmp_path, data):
    lock = tmp_path / "l.json"
    split.split(_author(tmp_path), private=tmp_path / "p", tuning=tmp_path / "t.yaml", lock=lock, seed=3, data=data)
    stored = json.loads(lock.read_text(encoding="utf-8"))
    lock.write_text(json.dumps(dict(stored, tuning_listed="1")), encoding="utf-8")
    with pytest.raises(split.SplitError, match="tuning_listed"):
        split.read_lock(lock)
    del stored["tuning_listed"]                                        # a lock written before DR-169 still reads
    lock.write_text(json.dumps(stored), encoding="utf-8")
    assert split.read_lock(lock)["set"].startswith("sha256:")


def test_r11_the_tests_reserved_ids_are_refused_in_an_authors_pool(tmp_path, data):
    items = _pool()
    items[0]["id"] = f"{items[0]['profile']}-{items[0]['kind']}-901"
    _refused(tmp_path, data, items, None, "reserved numbers")
