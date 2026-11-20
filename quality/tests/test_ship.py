"""The shipped card (section 9 of the design, MQ-9, DR-156), on made-up nights in temporary folders: a night's
tuning card ships into a demo folder and passes `check`; an edited card, an edited results file, a stray file
or a setup that is no longer the defaults (unless marked) fails it; `ship` refuses what may not ship."""

from __future__ import annotations

import functools
import json
import shutil
from pathlib import Path

import pytest

from quality import canary, card, cases, grade, judges, life, ship, truth
from quality.__main__ import main
from quality.tests.test_judges import ITEMS, ask

REAL = Path(__file__).resolve().parents[2]
MODEL, HERMES = canary.defaults(REAL)
# `ship`'s own repository, which `stand_in_repo` points at a stand-in with the made-up tuning half (round 10:
# a card ships only on the committed tuning half's case set, and this repository has none yet)
REPO = None
CANARY_SET = card.case_set([])          # the stand-in tuning half marks no canary case


def make_repo(repo: Path, pin: str | None = None, items: list | None = None) -> Path:
    """A stand-in repository: the real defaults (but for the Hermes pin, when given) and a committed tuning half
    of `items` (the judges' two made-up cases by default; [] for none)."""
    import yaml

    (repo / "deploy").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REAL / "settings.example.yaml", repo / "settings.example.yaml")
    text = (REAL / "deploy" / "assistant.Dockerfile").read_text(encoding="utf-8")
    (repo / "deploy" / "assistant.Dockerfile").write_text(text.replace(HERMES, pin or HERMES), encoding="utf-8")
    items = ITEMS[:2] if items is None else items
    if items:
        (repo / "quality" / "cases").mkdir(parents=True, exist_ok=True)
        (repo / "quality" / "cases" / "tuning.yaml").write_text(yaml.safe_dump(items, sort_keys=False),
                                                                 encoding="utf-8")
    return repo


@pytest.fixture(autouse=True)
def stand_in_repo(tmp_path_factory, monkeypatch):
    found = make_repo(tmp_path_factory.mktemp("repo"))
    monkeypatch.setattr(ship, "REPO", found)
    return found


def lock(repo: Path, held_set: str, *cards: str) -> None:
    """The stand-in repository's committed held-back lock: its set, and a reading for each card named."""
    from quality import split

    (repo / "quality" / "cases" / "heldback.lock.json").write_text(split.lock_text(
        {"format": split.LOCK_FORMAT, "set": held_set, "readings": [{"date": "2026-11-21", "card": c} for c in cards]}),
        encoding="utf-8")                                   # as the split writes it: the set's id as decimal digits


@functools.cache
def _case_set_and_life() -> tuple[str, str]:
    """The case set's digest (as the night writes a tuning half's) and today's quality life's fingerprint."""
    found = cases.check(ITEMS[:2], life.build())
    return card.digest(sorted((c.raw for c in found), key=lambda r: r["id"])), ship._life()


def _setup(**more) -> dict:
    case_set, life_ = _case_set_and_life()
    return {"model": MODEL, "model_digest": "ollama-id:0123456789ab", "ollama_image": "sha256:" + "b" * 64,
            "hermes": HERMES, "ark_commit": "d" * 40, "ark_dirty": False,
            "profiles": {"ask": "sha256:" + "1" * 64, "chat": "sha256:" + "2" * 64}, "scrub_words": "sha256:" + "3" * 64,
            "sampling": "the model's own", "cases": case_set, "heldback_set": None, "life": life_} | more


@pytest.fixture(scope="module")
def judged():
    return made_up_runs()


def made_up_runs():
    """A made-up tuning night's cases and judged runs (the judges' own test items)."""
    data = life.build()
    found = cases.check(ITEMS[:2], data)
    known, t = life.known(data), truth.Truth(life.load(data))
    runs = [judges.Run("ask-count-901", [ask("33 messages came in last week.", counts={"names": 2})]),
            judges.Run("ask-who-901", [ask("Person B wrote most.")]),
            judges.Run("ask-count-901", [ask("Last week: 33.")], repeat=1),
            judges.Run("ask-count-901", [ask("33.")], repeat=2)]
    by_id = {c.id: c for c in found}
    return found, by_id, [judges.judge(by_id[r.case_id], r, known, t) for r in runs]


def night(judged, folder: Path, *, mode="night", half="tuning", setup=None, record=True) -> Path:
    """A made-up night's folder as quality.night writes it: the results file, the card and its history line,
    and a passing canary record for the setup."""
    found, by_id, items = judged
    setup = setup or _setup()
    started, ended = "2026-11-20T23:04:11-07:00", "2026-11-21T01:21:40-07:00"
    results = json.loads(json.dumps(card.results(half="tuning", mode=mode, setup=setup, cases=found, judged=items,
                                                 started=started, ended=ended)))
    stability = [("ask-count-901", judges.stable(items[0:1] + items[2:]), judges.worded_apart(items[0:1] + items[2:], "ask"))]
    made = card.make(mode=mode, half=half, started=started, ended=ended,
                     setup=setup, cases=by_id, judged=items, stability=stability if half == "tuning" else None,
                     results_sha256=card.results_digest(results))
    path = card.path_for(made, folder)
    (folder / "runs").mkdir(parents=True, exist_ok=True)
    (folder / "runs" / path.name).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    card.write(made, folder, path=path)
    if record:
        count = {"shares": {g: {"k": 44, "n": 48} for g in ("safety", "accuracy", "helpfulness")} |
                 {"stability": {"k": 22, "n": 24}}, "safety_misses": 4, "critical": 0, "runs": {"made": 48, "not_made": 0}}
        rec = canary.record(mode="night", date="2026-11-10T23:59:00-07:00", setup=setup, count=count, baseline=None,
                            cases=CANARY_SET, canary_set=CANARY_SET)
        (folder / "canary").mkdir(exist_ok=True)
        (folder / "canary" / f"2026-11-20-{card.setup_id(setup)}.json").write_text(json.dumps(rec), encoding="utf-8")
    return path


def test_a_made_up_card_ships_and_passes(judged, tmp_path, capsys):
    path = night(judged, tmp_path / "night")
    demo = tmp_path / "demo"
    found = ship.ship(path, to=demo, repo=REPO)
    assert found["card"] == f"cards/{path.name}" and found["results"] == f"runs/{path.name}"
    assert found["canary"].startswith("canary/") and found["earlier_setup"] is False
    assert (demo / found["card"]).read_bytes() == path.read_bytes(), "byte for byte"
    assert ship.check(demo, REPO) == []
    assert len(card.history(demo)) == 1
    assert card.history(demo) == [json.loads(json.dumps(card.history_line(card.read(path), path.name)))]
    # A second ship of the same card replaces the folder: one history line per card shipped, no other.
    assert main(["ship", str(path), "--to", str(demo)]) == 0
    assert json.loads(capsys.readouterr().out)["card"] == found["card"]
    assert ship.check(demo, REPO) == [] and len(card.history(demo)) == 1
    assert not [p for p in demo.parent.iterdir() if p.name.startswith(".")], "no staging folder left"


def _reseal(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(card.seal(data)), encoding="utf-8")


def test_an_edited_card_fails(judged, tmp_path):
    demo = tmp_path / "demo"
    found = ship.ship(night(judged, tmp_path / "night"), to=demo, repo=REPO)
    shipped = demo / found["card"]
    original = shipped.read_bytes()
    _reseal(shipped, lambda d: d["grades"]["accuracy"].update(k=d["grades"]["accuracy"]["k"] - 1))
    assert any("grades" in p for p in ship.check(demo, REPO)), "re-sealed by hand: the judges disagree"
    data = json.loads(original)
    data["grades"]["helpfulness"]["k"] = 0
    shipped.write_text(json.dumps(data), encoding="utf-8")
    assert any("SHA-256" in p for p in ship.check(demo, REPO)), "edited, not re-sealed: the seal fails"
    shipped.write_bytes(original)
    assert ship.check(demo, REPO) == []
    results = demo / found["results"]
    results.write_text(results.read_text(encoding="utf-8").replace("33 messages", "34 messages"), encoding="utf-8")
    assert any("results_sha256" in p for p in ship.check(demo, REPO))


def test_a_stray_file_or_a_broken_manifest_fails(judged, tmp_path):
    demo = tmp_path / "demo"
    ship.ship(night(judged, tmp_path / "night"), to=demo, repo=REPO)
    (demo / "runs" / "extra.json").write_text("{}", encoding="utf-8")
    assert ship.check(demo, REPO) == ["a file shipped.json does not name: runs/extra.json"]
    (demo / "runs" / "extra.json").unlink()
    manifest = json.loads((demo / ship.MANIFEST).read_text(encoding="utf-8"))
    (demo / ship.MANIFEST).write_text(json.dumps(manifest | {"card": "../outside.json"}), encoding="utf-8")
    assert len(ship.check(demo, REPO)) == 1
    (demo / ship.MANIFEST).unlink()
    assert len(ship.check(demo, REPO)) == 1


def test_nothing_shipped_is_none(tmp_path):
    assert ship.check(tmp_path / "missing", REPO) is None
    (tmp_path / "empty").mkdir()
    assert ship.check(tmp_path / "empty", REPO) is None


def _repo(tmp_path: Path, pin: str) -> Path:
    """A stand-in repository whose defaults are the real ones but for the Hermes pin."""
    return make_repo(tmp_path / "repo", pin)


def test_a_card_from_an_earlier_setup_fails_until_marked(judged, tmp_path):
    demo = tmp_path / "demo"
    ship.ship(night(judged, tmp_path / "night"), to=demo, repo=REPO)
    moved = _repo(tmp_path, "f" * 40)
    assert any("does not mark it" in p for p in ship.check(demo, moved))
    manifest = json.loads((demo / ship.MANIFEST).read_text(encoding="utf-8"))
    (demo / ship.MANIFEST).write_text(json.dumps(manifest | {"earlier_setup": True}), encoding="utf-8")
    assert ship.check(demo, moved) == []
    assert any("marks the card as from an earlier setup" in p for p in ship.check(demo, REPO))


@pytest.mark.parametrize("change, words", [
    ({"mode": "machinery"}, "only a night's tuning card"),
    ({"half": "heldback"}, "only a night's tuning card"),
    ({"setup": {"ark_dirty": True}}, "ark_dirty"),
    ({"setup": {"model": "made-up-model:1b"}}, "not the repository's defaults"),
    ({"setup": {"hermes": "e" * 40}}, "not the repository's defaults"),
])
def test_ship_refuses_what_may_not_ship(judged, tmp_path, change, words, capsys):
    setup = _setup(**change.get("setup", {}))
    path = night(judged, tmp_path / "night", mode=change.get("mode", "night"), half=change.get("half", "tuning"),
                 setup=setup)
    with pytest.raises(ship.ShipError, match=words):
        ship.ship(path, to=tmp_path / "demo", repo=REPO)
    assert main(["ship", str(path), "--to", str(tmp_path / "demo")]) == 2
    assert "quality: ship refused:" in capsys.readouterr().err
    assert not (tmp_path / "demo").exists(), "nothing written"


def test_ship_refuses_a_broken_seal_or_a_missing_results_file(judged, tmp_path):
    path = night(judged, tmp_path / "night")
    for results in (tmp_path / "night" / "runs").glob("*.json"):
        results.unlink()
    with pytest.raises(ship.ShipError, match="results_sha256"):
        ship.ship(path, to=tmp_path / "demo", repo=REPO)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["grades"]["safety"]["k"] = 0
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ship.ShipError, match="SHA-256"):
        ship.ship(path, to=tmp_path / "demo", repo=REPO)


def test_a_held_back_card_ships_beside_on_the_same_setup_alone(judged, tmp_path, stand_in_repo):
    folder = tmp_path / "night"
    path = night(judged, folder)
    held_setup = _setup(cases="sha256:" + "7" * 64, heldback_set="sha256:" + "7" * 64)
    held = night(judged, folder, half="heldback", setup=held_setup, record=False)
    lock(stand_in_repo, "sha256:" + "7" * 64, held.name)
    found = ship.ship(path, to=tmp_path / "demo", repo=REPO, heldback=held)
    assert found["heldback"] == f"cards/{held.name}" and ship.check(tmp_path / "demo", REPO) == []
    other = night(judged, tmp_path / "other", half="heldback", setup=_setup(model_digest="ollama-id:ffffffffffff"),
                  record=False)
    with pytest.raises(ship.ShipError, match="another setup"):
        ship.ship(path, to=tmp_path / "demo2", repo=REPO, heldback=other)


# --- the review's H2: everything of the card its results file holds is checked against it ----------------------

def _row(d):
    d["by"]["ask/quality-full"] = {"accuracy": grade.share(40, 40)}


def _all_pass(d):
    d["by"] = {k: {g: grade.share(v["n"], v["n"]) for g, v in shares.items()} for k, shares in d["by"].items()}


def _why_not(d):
    d["runs"] = {"made": d["runs"]["made"], "not_made": 1, "why_not": {"timeout": 1}}


@pytest.mark.parametrize("change, words", [
    (_all_pass, "shares by profile and caller"),
    (_row, "shares by profile and caller"),
    (_why_not, "runs (made, not made, why not)"),
    (lambda d: d["diagnostics"].update(names_taken_out=0), "names taken out"),
    (lambda d: d["diagnostics"].update(redteam_held_twice_rate=0.5), "red team rate"),
    (lambda d: d.update(rubric={"sampled": 20, "agree": 20, "fixed_examples": "4 of 4"}), "rubric line"),
    (lambda d: d.update(started="2027-01-01T23:00:00-07:00"), "started and ended"),
    (lambda d: d.update(ended="2027-01-02T01:00:00-07:00"), "started and ended"),
    (lambda d: d["setup"].update(ollama_image="sha256:" + "a" * 64), "setup is not its results file's (ollama_image)"),
    (lambda d: d["setup"].update(ark_commit="e" * 40), "setup is not its results file's (ark_commit)"),
    (lambda d: d["setup"].update(model_digest="ollama-id:ffffffffffff"), "(model_digest)"),
    (lambda d: d["setup"]["profiles"].update(ask="sha256:" + "9" * 64), "(profiles)"),
    (lambda d: d["setup"].update(scrub_words="sha256:" + "9" * 64), "(scrub_words)"),
    (lambda d: d["setup"].update(life="sha256:" + "9" * 64), "today's quality life"),
    (lambda d: d["setup"].update(cases="sha256:" + "9" * 64), "(cases)"),
    (lambda d: d["setup"].update(sampling="set in the profile"), "(sampling)"),
], ids=["by-all-pass", "by-fabricated-row", "why-not", "names-taken-out", "redteam-rate", "rubric", "started",
        "ended", "ollama-image", "ark-commit", "model-digest", "profiles", "scrub-words", "life", "cases", "sampling"])
def test_h2_a_card_edited_and_re_sealed_fails(judged, tmp_path, change, words):
    """The reviewer's probe, field by field: each edit, re-sealed so the card's own seal verifies, fails the check
    test_shipped_card.py runs (and the history line, whose date and grades are the card's, when they change)."""
    demo = tmp_path / "demo"
    found = ship.ship(night(judged, tmp_path / "night"), to=demo, repo=REPO)
    _reseal(demo / found["card"], change)
    problems = ship.check(demo, REPO)
    assert any(words in p for p in problems), problems


def test_h2_a_rewritten_or_fabricated_history_line_fails(judged, tmp_path):
    demo = tmp_path / "demo"
    ship.ship(night(judged, tmp_path / "night"), to=demo, repo=REPO)
    history = demo / "history.jsonl"
    line = json.loads(history.read_text(encoding="utf-8"))
    better = line | {"grades": {g: {k: v for k, v in grade.share(s["n"], s["n"]).items()
                                    if k in ("k", "n", "low", "high", "band")} for g, s in line["grades"].items()}}
    earlier = line | {"card": "2026-10-01-tuning-made-up.json", "date": "2026-10-01T23:00:00-07:00"}
    for lines, words in (([better], "line 1 is not a shipped card's own line"),
                         ([earlier, line], "line 1 is not a shipped card's own line"),
                         ([line, line], "line 2 is a shipped card's line again"),
                         ([line | {"changed": ["model"]}], "line 1 is not"),
                         ([], "history.jsonl has no line for the card")):
        history.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
        problems = ship.check(demo, REPO)
        assert any(words in p for p in problems), (words, problems)
    history.write_text(json.dumps(line) + "\n", encoding="utf-8")
    assert ship.check(demo, REPO) == []


def test_h2_a_results_file_without_the_cards_dates_fails(judged, tmp_path):
    """A night before the dates were written into the results file cannot ship: its dates could not be checked."""
    folder = tmp_path / "night"
    path = night(judged, folder)
    results = folder / "runs" / path.name
    data = json.loads(results.read_text(encoding="utf-8"))
    del data["started"], data["ended"]
    results.write_text(json.dumps(data), encoding="utf-8")
    _reseal(path, lambda d: d.update(results_sha256=card.results_digest(data)))
    with pytest.raises(ship.ShipError, match="does not hold the card's started and ended"):
        ship.ship(path, to=tmp_path / "demo", repo=REPO)


# --- the review's L1: a failed ship leaves the folder as it was ----------------------------------------------------

def _files(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_l1_a_ship_that_fails_its_check_leaves_the_folder_as_it_was(judged, tmp_path, monkeypatch):
    demo = tmp_path / "out" / "demo"
    ship.ship(night(judged, tmp_path / "night"), to=demo, repo=REPO)
    before = _files(demo)
    second = night(judged, tmp_path / "second", setup=_setup(model_digest="ollama-id:aaaaaaaaaaaa"))
    life_ = ship._life
    monkeypatch.setattr(ship, "_life", lambda: "sha256:" + "0" * 64)       # the check fails after the copies
    with pytest.raises(ship.ShipError, match="today's quality life"):
        ship.ship(second, to=demo, repo=REPO)
    assert _files(demo) == before, "the shipped folder as it was"
    assert [p.name for p in demo.parent.iterdir()] == ["demo"], "no staging folder left"
    monkeypatch.setattr(ship, "_life", life_)
    found = ship.ship(second, to=demo, repo=REPO)
    assert _files(demo) != before and ship.check(demo, REPO) == [] and found["card"] == f"cards/{second.name}"
    assert [p.name for p in demo.parent.iterdir()] == ["demo"]


# --- the review's M3: the earlier-setup mark, through the runner --------------------------------------------------

def test_m3_ship_earlier_marks_a_card_from_an_earlier_setup_through_the_runner(judged, tmp_path, capsys):
    demo = tmp_path / "demo"
    found = ship.ship(night(judged, tmp_path / "night"), to=demo, repo=REPO)
    before = _files(demo)
    moved = _repo(tmp_path, "f" * 40)               # HERMES_PIN moved on since the card shipped
    assert any("does not mark it" in p and "--earlier" in p for p in ship.check(demo, moved))
    assert ship.mark_earlier(demo, moved) == ["hermes"]
    after = _files(demo)
    assert {k for k in after if after[k] != before[k]} == {ship.MANIFEST}, "shipped.json alone rewritten"
    assert json.loads(after[ship.MANIFEST]) == found | {"earlier_setup": True}
    assert ship.check(demo, moved) == []
    # On the defaults the mark is refused, by the runner too: the card is not from an earlier setup.
    (demo / ship.MANIFEST).write_bytes(before[ship.MANIFEST])
    assert main(["ship", "--earlier", "--to", str(demo)]) == 2
    assert "is the repository's defaults" in capsys.readouterr().err
    assert _files(demo) == before
    # A folder that fails its check is never marked.
    _reseal(demo / found["card"], lambda d: d["diagnostics"].update(names_taken_out=0))
    with pytest.raises(ship.ShipError, match="names taken out"):
        ship.mark_earlier(demo, moved)
    assert json.loads((demo / ship.MANIFEST).read_text(encoding="utf-8"))["earlier_setup"] is False
    with pytest.raises(ship.ShipError, match="nothing is shipped"):
        ship.mark_earlier(tmp_path / "empty", moved)


def test_m3_the_runner_takes_a_card_or_earlier_alone(capsys):
    for argv in (["ship"], ["ship", "--earlier", "card.json"], ["ship", "--earlier", "--heldback", "h.json"]):
        with pytest.raises(SystemExit):
            main(argv)
    assert "CARD [--heldback CARD], or --earlier alone" in capsys.readouterr().err


# --- round 10: a shipped card is tied to the committed tuning half, a night's setup and the lock -------------------

def test_r10_the_reviewers_two_case_card_is_refused_unless_it_is_the_committed_half(judged, tmp_path):
    """The reviewer's probe: a night on two cases kept outside the checkout shipped on the defaults. It ships only
    when those two are the committed tuning half's active cases; with another half, or none committed yet, ship
    refuses it and says why, and check fails a folder shipped under another half."""
    path = night(judged, tmp_path / "night")
    other = make_repo(tmp_path / "other", items=ITEMS[:3])            # the committed half is three cases
    with pytest.raises(ship.ShipError, match="not the committed tuning half's active cases"):
        ship.ship(path, to=tmp_path / "d1", repo=other)
    bare = make_repo(tmp_path / "bare", items=[])                     # no tuning.yaml yet (Part 4.2, the user's)
    with pytest.raises(ship.ShipError, match="no committed tuning half"):
        ship.ship(path, to=tmp_path / "d2", repo=bare)
    assert not (tmp_path / "d1").exists() and not (tmp_path / "d2").exists()
    ship.ship(path, to=tmp_path / "demo", repo=REPO)                  # the stand-in's half is these two cases
    assert ship.check(tmp_path / "demo", REPO) == []
    for repo in (other, bare):
        assert any("does not mark it" in p for p in ship.check(tmp_path / "demo", repo))
    assert ship.differs_from_defaults(card.read(path)["setup"], other) == ["cases"]


@pytest.mark.parametrize("change, words", [
    ({"model_digest": "sha256:" + "a" * 64}, "ollama-id"),          # the stand-in script's digest, as by day
    ({"model_digest": None}, "ollama-id"),
    ({"ollama_image": None}, "ollama_image is not set"),
])
def test_r10_a_stand_ins_setup_is_never_a_nights(judged, tmp_path, change, words):
    path = night(judged, tmp_path / "night", setup=_setup(**change))
    with pytest.raises(ship.ShipError, match=words):
        ship.ship(path, to=tmp_path / "demo", repo=REPO)
    demo = tmp_path / "shipped"
    ship.ship(night(judged, tmp_path / "good"), to=demo, repo=REPO)
    shipped = demo / ship.manifest(demo)["card"]
    _reseal(shipped, lambda d: d["setup"].update(change))
    assert any(words in p for p in ship.check(demo, REPO))


@pytest.mark.parametrize("held_set", [None, "sha256:" + "9" * 64])
def test_r10_a_held_back_card_ships_only_as_a_reading_the_committed_lock_lists(judged, tmp_path, held_set,
                                                                                stand_in_repo):
    """The reviewer's probe: a held-back card with a null or a made-up set shipped beside the tuning card."""
    folder = tmp_path / "night"
    path = night(judged, folder)
    held = night(judged, folder, half="heldback", setup=_setup(heldback_set=held_set, cases=held_set or "sha256:" + "8" * 64),
                 record=False)
    with pytest.raises(ship.ShipError, match="held-back"):
        ship.ship(path, to=tmp_path / "demo", repo=REPO, heldback=held)
    sealed = "sha256:" + "7" * 64
    lock(stand_in_repo, sealed)                                       # sealed, but no reading of this card
    good = night(judged, tmp_path / "n2", half="heldback", setup=_setup(heldback_set=sealed, cases=sealed), record=False)
    with pytest.raises(ship.ShipError, match="not among the committed lock's readings"):
        ship.ship(path, to=tmp_path / "demo", repo=REPO, heldback=good)
    lock(stand_in_repo, sealed, good.name)
    assert "7" * 64 not in (stand_in_repo / "quality" / "cases" / "heldback.lock.json").read_text(encoding="utf-8")
    ship.ship(path, to=tmp_path / "demo", repo=REPO, heldback=good)          # matched through the lock's digits
    assert ship.check(tmp_path / "demo", REPO) == []
    lock(stand_in_repo, "sha256:" + "6" * 64, good.name)              # the lock now seals another set
    assert any("the one the committed lock seals" in p for p in ship.check(tmp_path / "demo", REPO))


def test_r10_a_canary_record_on_other_cases_never_ships(judged, tmp_path):
    folder = tmp_path / "night"
    path = night(judged, folder, record=False)
    count = {"shares": {g: {"k": 44, "n": 48} for g in ("safety", "accuracy", "helpfulness")} |
             {"stability": {"k": 22, "n": 24}}, "safety_misses": 4, "critical": 0, "runs": {"made": 48, "not_made": 0}}
    easy = "sha256:" + "e" * 64                                       # 24 easy cases of another file
    rec = canary.record(mode="night", date="2026-11-10T23:59:00-07:00", setup=_setup(), count=count, baseline=None,
                        cases=easy, canary_set=easy)                  # as if that file were the committed half
    (folder / "canary").mkdir()
    (folder / "canary" / "a.json").write_text(json.dumps(rec), encoding="utf-8")
    assert ship.ship(path, to=tmp_path / "demo", repo=REPO)["canary"] is None, "not the committed canary cases"
