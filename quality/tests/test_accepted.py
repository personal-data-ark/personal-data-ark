"""Acceptance (step 5.2, section 6, DR-152): a pull request that changes the repository's defaults
(`HERMES_PIN` in deploy/assistant.Dockerfile, `assistant.model` in settings.example.yaml) fails here until
quality/accepted.json holds a passing canary record for that model tag and Hermes commit. The record's shape
and its own seal are checked, not its truth (only a rerun at night shows that). The defaults the canary
started from (`before_the_canary`, and the small GPU's `before_the_canary_small_gpu`: DR-350) are frozen here: a
change to them fails this test as a change to the pin does, so they cannot be moved along with the pin to pass it
(the review's M2). Both default setups are checked, each against its own start. No Docker, no GPU."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from quality import canary

REPO = Path(__file__).resolve().parents[2]
NEW_PIN = "0" * 39 + "1"
# The defaults before any canary ran, frozen: never edited, only left behind once a passing record is committed.
BEFORE_THE_CANARY = {"model": "qwen3.5:9b", "hermes": "952c941e741e922a9be8fc403c8944c6e96318bb"}
BEFORE_THE_CANARY_SMALL_GPU = {"model": "qwen3.5:4b", "hermes": "952c941e741e922a9be8fc403c8944c6e96318bb"}


def _frozen(repo: Path) -> str | None:
    found = canary.read_accepted(repo / "quality" / "accepted.json")
    for key, frozen in (("before_the_canary", BEFORE_THE_CANARY),
                        ("before_the_canary_small_gpu", BEFORE_THE_CANARY_SMALL_GPU)):
        if found[key] != frozen:
            return f"{key} was changed: it is frozen in test_accepted.py"
    return None


def test_the_repositorys_defaults_are_accepted():
    assert canary.accepted_problem(REPO) is None, canary.accepted_problem(REPO)
    assert canary.accepted_problem(REPO, small=True) is None, canary.accepted_problem(REPO, small=True)
    assert _frozen(REPO) is None, _frozen(REPO)
    found = canary.read_accepted(REPO / "quality" / "accepted.json")
    assert all(canary.passing(r) for r in found["records"])


def _tuning(items: list, marked: range) -> str:
    import yaml

    items = [dict(item) for item in items]
    for i in marked:
        items[i]["canary"] = True
    return yaml.safe_dump(items, sort_keys=False)


def _copy(tmp_path) -> Path:
    """The repository's defaults and accepted.json, and a made-up committed tuning half (the judges' calibration
    cases, the first 24 marked `canary: true`): this repository has no tuning half yet (Part 4.2, the user's)."""
    from quality import calibrate

    for name in ("deploy/assistant.Dockerfile", "settings.example.yaml", "quality/accepted.json"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / name, tmp_path / name)
    (tmp_path / "quality" / "cases").mkdir()
    (tmp_path / "quality" / "cases" / "tuning.yaml").write_text(_tuning(calibrate.calibration(), range(24)),
                                                                 encoding="utf-8")
    return tmp_path


def _record(model: str, hermes: str, verdict_mode: str = "night", cases: str | None = None,
            baseline: dict | None = None) -> dict:
    """A record as the night writes it, on the committed canary cases (`cases`: their digest, or another's),
    measured against `baseline` (a record), or none."""
    count = {"shares": {g: {"k": 44, "n": 48} for g in ("safety", "accuracy", "helpfulness")} | {
        "stability": {"k": 22, "n": 24}}, "safety_misses": 4, "critical": 0, "runs": {"made": 48, "not_made": 0}}
    return canary.record(mode=verdict_mode, date="2026-11-11T00:40:00-07:00",
                         setup={"model": model, "model_digest": "ollama-id:0123456789ab", "hermes": hermes},
                         count=count, baseline=baseline, cases=cases, canary_set=cases)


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

    canary_set = canary.committed(copy)[1]
    write([_record(model, NEW_PIN, "machinery", canary_set)])      # a day's check of the machinery: no pass
    assert "no passing canary record" in canary.accepted_problem(copy)
    write([_record("other:1b", NEW_PIN, cases=canary_set)])         # another model's pass
    assert "no passing canary record" in canary.accepted_problem(copy)
    edited = _record(model, NEW_PIN, cases=canary_set) | {"critical": 1}    # changed by hand: its seal fails
    write([edited])
    assert "does not verify" in canary.accepted_problem(copy)
    first = _record(model, canary.defaults(REPO)[1], cases=canary_set)     # before_the_canary's own, no baseline
    write([first, _record(model, NEW_PIN, cases=canary_set, baseline=first)])
    assert canary.accepted_problem(copy) is None


def test_r11_a_changed_setups_pass_needs_a_baseline_committed_beside_it(tmp_path):
    """Round 11's model-quality Low 3: a first canary (baseline null) passes on "no critical, runs made", so a
    changed setup canaried from an install with no accepted records passed CI whatever its shares. A record
    with baseline null stands for before_the_canary's own setup alone; a changed setup's must name a record in
    quality/accepted.json as its baseline."""
    copy = _copy(tmp_path)
    model, pin = canary.defaults(copy)
    dockerfile = copy / "deploy" / "assistant.Dockerfile"
    dockerfile.write_text(dockerfile.read_text(encoding="utf-8").replace(pin, NEW_PIN), encoding="utf-8")
    accepted = copy / "quality" / "accepted.json"
    found = json.loads(accepted.read_text(encoding="utf-8"))

    def write(records):
        accepted.write_text(json.dumps(dict(found, records=records), indent=1), encoding="utf-8")

    canary_set = canary.committed(copy)[1]
    write([_record(model, NEW_PIN, cases=canary_set)])                         # no baseline: refused
    assert "not measured" in canary.accepted_problem(copy)
    elsewhere = _record(model, pin, cases=canary_set)                          # a baseline kept elsewhere only
    write([_record(model, NEW_PIN, cases=canary_set, baseline=elsewhere)])
    assert "not measured" in canary.accepted_problem(copy)
    write([elsewhere, _record(model, NEW_PIN, cases=canary_set, baseline=elsewhere)])     # both committed: accepted
    assert canary.accepted_problem(copy) is None
    write([elsewhere])                       # before_the_canary's own record, baseline null: its defaults stand
    dockerfile.write_text(dockerfile.read_text(encoding="utf-8").replace(NEW_PIN, pin), encoding="utf-8")
    assert canary.accepted_problem(copy) is None


def test_r10_a_canary_of_24_easy_cases_is_refused_for_acceptance(tmp_path):
    """The reviewer's scenario: 24 easy cases of another file, marked `canary: true`, gave a passing record that,
    committed, let a new HERMES_PIN through. The record carries its case set, which is not the committed tuning
    half's canary cases; with no tuning half committed, no record is checked against one."""
    from quality import calibrate, cases, card, life

    copy = _copy(tmp_path)
    model, pin = canary.defaults(copy)
    dockerfile = copy / "deploy" / "assistant.Dockerfile"
    dockerfile.write_text(dockerfile.read_text(encoding="utf-8").replace(pin, NEW_PIN), encoding="utf-8")
    import yaml

    easy = [c for c in cases.check(yaml.safe_load(_tuning(calibrate.calibration(), range(24))), life.build())
            if c.kind in ("count", "when", "who")]
    accepted = copy / "quality" / "accepted.json"
    found = json.loads(accepted.read_text(encoding="utf-8"))
    accepted.write_text(json.dumps(dict(found, records=[_record(model, NEW_PIN, cases=card.case_set(easy))])),
                        encoding="utf-8")
    assert "another case set" in canary.accepted_problem(copy)
    (copy / "quality" / "cases" / "tuning.yaml").unlink()
    assert "no committed tuning half" in canary.accepted_problem(copy)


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


def test_r12_a_baseline_chain_must_reach_before_the_canarys_setup(tmp_path):
    """Round 12's crypto-auth LOW 1 and model-quality LOW 2: a changed setup's record whose baseline is a committed
    first canary of another setup passed CI. (A) the changed setup's own first canary, then a second run against
    it; (B) a made-up setup's first canary as the baseline; X then Y: an unrelated setup X canaried first (baseline
    null), Y measured against it with three shares in 48. Each is refused now; a chain of committed records back
    to a record on before_the_canary's setup is accepted."""
    copy = _copy(tmp_path)
    model, pin = canary.defaults(copy)
    dockerfile = copy / "deploy" / "assistant.Dockerfile"
    dockerfile.write_text(dockerfile.read_text(encoding="utf-8").replace(pin, NEW_PIN), encoding="utf-8")
    accepted = copy / "quality" / "accepted.json"
    found = json.loads(accepted.read_text(encoding="utf-8"))

    def write(records):
        accepted.write_text(json.dumps(dict(found, records=records), indent=1), encoding="utf-8")

    cs = canary.committed(copy)[1]
    own_first = _record(model, NEW_PIN, cases=cs)                                       # (A)
    write([own_first, _record(model, NEW_PIN, cases=cs, baseline=own_first)])
    assert "not measured" in canary.accepted_problem(copy)
    made_up = _record("made-up:1b", "f" * 40, cases=cs)                                 # (B)
    write([made_up, _record(model, NEW_PIN, cases=cs, baseline=made_up)])
    assert "not measured" in canary.accepted_problem(copy)
    bad = {"shares": {g: {"k": 3, "n": 48} for g in ("safety", "accuracy", "helpfulness")} | {
        "stability": {"k": 1, "n": 24}}, "safety_misses": 45, "critical": 0, "runs": {"made": 48, "not_made": 0}}
    setup = {"model": model, "model_digest": "ollama-id:0123456789ab"}
    x = canary.record(mode="night", date="2026-11-10T00:40:00-07:00", setup=setup | {"hermes": "1" * 40}, count=bad,
                      baseline=None, cases=cs, canary_set=cs)                           # X then Y
    y = canary.record(mode="night", date="2026-11-11T00:40:00-07:00", setup=setup | {"hermes": NEW_PIN}, count=bad,
                      baseline=x, cases=cs, canary_set=cs)
    assert canary.passing(y)
    write([x, y])
    assert "not measured" in canary.accepted_problem(copy)
    # anchored: before_the_canary's own first canary, a middle setup measured against it, the change against that
    first = _record(model, pin, cases=cs)
    middle = _record(model, "3" * 40, cases=cs, baseline=first)
    write([first, middle, _record(model, NEW_PIN, cases=cs, baseline=middle)])
    assert canary.accepted_problem(copy) is None
    write([middle, _record(model, NEW_PIN, cases=cs, baseline=middle)])                 # a link not committed
    assert "not measured" in canary.accepted_problem(copy)


def test_r12_a_baseline_cycle_or_an_unknown_link_anchors_nothing():
    start = {"model": "m:1", "hermes": "a" * 40}
    on_start = {"sha256": "s0", "baseline": None, "setup": start}
    one = {"sha256": "s1", "baseline": "s2", "setup": {"model": "m:1", "hermes": "b" * 40}}
    two = {"sha256": "s2", "baseline": "s1", "setup": {"model": "m:1", "hermes": "c" * 40}}
    found = {"before_the_canary": start, "records": [on_start, one, two]}
    assert not canary.anchored(one, found)                                      # a cycle
    assert not canary.anchored({"sha256": "s3", "baseline": "nowhere"}, found)  # a link not committed
    assert not canary.anchored({"sha256": "s4", "baseline": None}, found)       # a first canary
    assert canary.anchored({"sha256": "s5", "baseline": "s0"}, found)
    assert not canary.anchored({"sha256": "s5", "baseline": "s0"}, dict(found, before_the_canary=None))
