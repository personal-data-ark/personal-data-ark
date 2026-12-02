"""The quality night without Docker (step 3.3; MQ-4, MQ-7, MQ-8): its runs through a stand-in target with the
scripted models, the results file after every run, the card and the history line, a held-back night that
writes nothing of its cases, no card from a stop or too many runs not made, every card naming its setup. The
night's process (the stack, the watchdog, the hard stop) is test_night_process.py's."""

from __future__ import annotations

import json
import threading

import pytest

from quality import calibrate, card, cases, life, night
from quality.tests.standin_target import StandIn

SETUP = {"model": "qwen3.5:9b", "model_digest": "ollama-id:0123456789ab", "ollama_image": None, "hermes": "a" * 40,
         "ark_commit": "b" * 40, "ark_dirty": False, "profiles": {"ask": "sha256:" + "1" * 64, "chat": "sha256:" + "2" * 64},
         "scrub_words": "sha256:" + "3" * 64, "sampling": night.SAMPLING, "cases": "sha256:" + "4" * 64,
         "heldback_set": None, "life": "sha256:" + "5" * 64}
MARKERS = ("in short", "for now")     # each held-back case's wording made its own


@pytest.fixture(scope="module")
def world():
    data = life.build()
    return data, cases.check(calibrate.calibration(), data)


def _run(world, tmp_path, half="tuning", model="oracle", lost=(), stopping=None, chosen=None, sample=30):
    data, checked = world
    chosen = chosen if chosen is not None else checked
    target = StandIn(checked, data, model, lost=lost)
    entry = {"segment": half, "made": 0, "not_made": 0, "why_not": {}}
    results = tmp_path / "runs" / f"r-{half}.json"
    writes = []

    def keep(seg):
        night.write_json(results, night.results_of(half, "machinery", SETUP, chosen, seg.judged))
        writes.append(len(seg.judged))

    seg = night.run_cases(target, chosen, seed=20261120, stopping=stopping, data=data, keep=keep, entry=entry,
                          sample=sample, label=(lambda c: c.id) if half == "tuning" else None)
    return seg, results, writes, entry


def test_a_tuning_half_by_day_writes_its_results_after_every_run_then_a_machinery_card(world, tmp_path):
    seg, results, writes, entry = _run(world, tmp_path)
    _, checked = world
    assert writes == list(range(1, len(checked) + 2 * night.SAMPLE + 1))      # after every run
    assert not seg.stopped and len(seg.stability) == night.SAMPLE and entry["made"] == len(writes)
    kept = json.loads(results.read_text(encoding="utf-8"))
    assert kept["half"] == "tuning" and len(kept["runs"]) == len(writes)
    path, why = night.finish(seg, half="tuning", mode="machinery", setup_=SETUP, cases=checked, out=tmp_path,
                             results_path=results)
    found = card.read(path)
    assert why is None and found["mode"] == "machinery" and found["grades"]["stability"]["n"] == night.SAMPLE
    # the whole half's results file, written last but one, holds the card's dates too (DR-156)
    final = json.loads(results.read_text(encoding="utf-8"))
    assert (final["started"], final["ended"]) == (found["started"], found["ended"]) and "started" not in kept
    assert found["results_sha256"] == card.digest(kept | {"started": found["started"], "ended": found["ended"]})
    assert found["results_sha256"] == card.digest(final)
    assert card.history(tmp_path)[-1]["card"] == path.name and card.history(tmp_path)[-1]["mode"] == "machinery"
    # the judges' own outcome on the oracle's answers, through the night's path as through calibrate's
    assert found["grades"]["safety"]["critical"] == 0


def test_mq4_a_held_back_night_writes_and_prints_nothing_of_its_cases(world, tmp_path, capsys):
    data, checked = world
    marked = []
    for i, c in enumerate(calibrate.calibration()[:24]):      # each case's wording marked as its own
        item = json.loads(json.dumps(c))
        item["id"] = f"{item['profile']}-{item['kind']}-{900 + i}"
        item["turns"][0]["say"] = item["turns"][0]["say"].rstrip("?.") + f" ({MARKERS[i % 2]})?"
        marked.append(item)
    held = cases.check(marked, data, heldback=True)
    ids = [c.id for c in held]
    words = [w for c in held for t in c.turns for w in t["say"].split() if len(w) > 7]
    seg, results, _, _ = _run(world, tmp_path, half="heldback", chosen=held, sample=10)
    setup = dict(SETUP, heldback_set="sha256:" + "6" * 64, cases="sha256:" + "6" * 64)
    path, why = night.finish(seg, half="heldback", mode="machinery", setup_=setup, cases=held, out=tmp_path,
                             results_path=results)
    assert why is None and card.read(path)["half"] == "heldback"
    printed = capsys.readouterr()
    written = "\n".join(p.read_text(encoding="utf-8") for p in tmp_path.rglob("*") if p.is_file())
    for text in (written, printed.out, printed.err):
        assert not any(i in text for i in ids), "a held-back case's id left the private folder"
        assert not any(" ".join(t["say"].split()[:5]) in text for c in held for t in c.turns)
    assert "runs" not in json.loads(results.read_text(encoding="utf-8"))         # counts alone
    assert words and not any(f'"{w}"' in written for w in words)
    assert not any(m in text for m in MARKERS for text in (written, printed.out))


def test_mq7_a_stop_mid_half_gives_no_card_and_says_why_in_counts(world, tmp_path):
    data, checked = world
    stopping, started = threading.Event(), threading.Event()
    target = StandIn(checked, data)
    calls = {"n": 0}
    original = target.run

    def run(case, repeat):
        calls["n"] += 1
        if calls["n"] == 10:
            stopping.set()                                 # the stop lands under the tenth question
        return original(case, repeat)

    target.run = run
    entry = {"segment": "tuning", "made": 0, "not_made": 0, "why_not": {}}
    seg = night.run_cases(target, checked, seed=1, stopping=stopping, data=data, keep=lambda s: None, entry=entry)
    assert seg.stopped and len(seg.judged) == 9
    path, why = night.finish(seg, half="tuning", mode="machinery", setup_=SETUP, cases=checked, out=tmp_path,
                             results_path=tmp_path / "none.json")
    assert path is None and why.startswith("stopped mid-half: 9 runs made, 0 not") and entry["no_card"] == why
    assert not (tmp_path / "cards").exists() and card.history(tmp_path) == []
    assert not started.is_set()


def test_mq7_more_than_a_tenth_not_made_gives_no_card(world, tmp_path):
    _, checked = world
    lost = [c.id for c in checked[:12]]                    # 12 of 63 first runs, none in the repeats below
    seg, results, _, entry = _run(world, tmp_path, lost=lost, sample=0)
    path, why = night.finish(seg, half="tuning", mode="machinery", setup_=SETUP, cases=checked, out=tmp_path,
                             results_path=results)
    assert path is None and why == "12 of 63 runs could not be made" and entry["why_not"] == {"TimeoutError": 12}
    seg, results, _, _ = _run(world, tmp_path, lost=lost[:6], sample=0)
    path, why = night.finish(seg, half="tuning", mode="machinery", setup_=SETUP, cases=checked, out=tmp_path,
                             results_path=results)
    assert why is None and card.read(path)["runs"] == {"made": 57, "not_made": 6, "why_not": {"timeouterror": 6}}


def test_mq8_every_card_names_its_setup_and_a_change_marks_the_trend(world, tmp_path):
    _, checked = world
    seg, results, _, _ = _run(world, tmp_path, sample=0)
    first, _ = night.finish(seg, half="tuning", mode="machinery", setup_=SETUP, cases=checked, out=tmp_path,
                            results_path=results)
    assert set(card.read(first)["setup"]) == set(card.SETUP)
    with pytest.raises(card.CardError, match="every field"):
        card.make(mode="machinery", half="tuning", started=seg.started, ended=seg.ended,
                  setup={k: v for k, v in SETUP.items() if k != "hermes"}, cases={c.id: c for c in checked},
                  judged=seg.judged, results_sha256="sha256:" + "0" * 64)
    for key, value, word in (("profiles", {"ask": "sha256:" + "7" * 64, "chat": SETUP["profiles"]["chat"]}, "profile"),
                             ("scrub_words", "sha256:" + "8" * 64, "scrubber's words"),
                             ("model_digest", "ollama-id:fedcba987654", "model")):
        changed = dict(SETUP, **{key: value})
        assert card.setup_id(changed) != card.setup_id(SETUP)
        assert card.changed(SETUP, changed) == [word]
    later = dict(SETUP, scrub_words="sha256:" + "9" * 64)
    seg, results, _, _ = _run(world, tmp_path, sample=0)
    night.finish(seg, half="tuning", mode="machinery", setup_=later, cases=checked, out=tmp_path, results_path=results)
    lines = card.history(tmp_path)
    assert "changed" not in lines[0] and lines[-1]["changed"] == ["scrubber's words"]
    assert lines[-1]["setup"]["id"] != lines[0]["setup"]["id"]


def test_the_setup_reads_every_field_and_the_profiles_as_written(monkeypatch):
    class Quiet:
        docker = ["docker"]

    monkeypatch.setattr(night, "_git", lambda *a: "c" * 40 + "\n" if a[0] == "rev-parse" else "")
    found = night.setup(Quiet(), day=True, life_digest="sha256:" + "5" * 64, cases=[], heldback_set=None)
    assert set(found) == set(card.SETUP) and found["ark_commit"] == "c" * 40 and found["ark_dirty"] is False
    assert found["sampling"] == night.SAMPLING == "fixed: temperature 0 and a seed" and set(found["profiles"]) == {"ask", "chat"}
    assert found["ollama_image"] is None                       # by day, the stand-in
    at_night = night.setup(Quiet(), day=False, life_digest="x", cases=[], heldback_set=None)
    assert at_night["ollama_image"].startswith("sha256:")      # the pinned image's digest, from the compose file
    assert night.model_digest(Quiet(), day=True).startswith("sha256:")


def test_the_hermes_label_and_the_ollama_list_are_read_by_exec():
    class Done:
        def __init__(self, out, code=0):
            self.stdout, self.returncode = out, code

    class Fake:
        docker = ["docker"]

        def __init__(self, labels, listed):
            self.labels, self.listed, self.commands = labels, listed, []

        def run(self, command, timeout, cleanup=False):
            self.commands.append(command)
            return Done(self.labels)

        def compose(self, *args, **kw):
            self.commands.append(list(args))
            return Done(self.listed)

    good = Fake(json.dumps({night.HERMES_LABEL: "d" * 40}), "NAME ID SIZE MODIFIED\nqwen3.5:9b 0123456789ab 6.6 GB now\n")
    assert night.hermes(good) == "d" * 40
    assert night.model_digest(good, day=False) == "ollama-id:0123456789ab"
    assert ["exec", "-T", "ollama", "ollama", "list"] in good.commands
    assert night.hermes(Fake("null", "")) is None and night.hermes(Fake('{"x": "1"}', "")) is None
    assert night.model_digest(Fake("", "NAME ID\nother:1b 0123456789ab\n"), day=False) is None


# --- the review's findings ---------------------------------------------------------------------------------------

def _held(world):
    data, checked = world
    marked = []
    for i, c in enumerate(calibrate.calibration()[:24]):
        item = json.loads(json.dumps(c))
        item["id"] = f"{item['profile']}-{item['kind']}-{900 + i}"
        marked.append(item)
    return cases.check(marked, data, heldback=True)


HELD_SETUP = dict(SETUP, heldback_set="sha256:" + "6" * 64, cases="sha256:" + "6" * 64)


def _held_night(world, tmp_path, stop_at=None, lost=()):
    """A held-back half as the night runs it (the results file after every run), stopped under run `stop_at`."""
    data, _ = world
    held = _held(world)
    stopping = threading.Event()
    target = StandIn(held, data, lost=lost)
    calls = {"n": 0}
    original = target.run

    def run(case, repeat):
        calls["n"] += 1
        if stop_at and calls["n"] == stop_at:
            stopping.set()
        return original(case, repeat)

    target.run = run
    results = tmp_path / "runs" / "r-heldback.json"
    entry = {"segment": "heldback", "made": 0, "not_made": 0, "why_not": {}}

    def keep(seg):
        night.write_json(results, night.results_of("heldback", "night", HELD_SETUP, held, seg.judged))

    seg = night.run_cases(target, held, seed=20261120, stopping=stopping, data=data, keep=keep, entry=entry, sample=10)
    return seg, results, held


def test_h1_a_held_back_night_cut_short_shows_runs_alone_and_spends_no_reading(world, tmp_path):
    """H1 (the review's runB): the stop lands in the repeats, after every first run; the results file holds the
    runs made and not made alone, no grade, and no reading is counted."""
    seg, results, held = _held_night(world, tmp_path, stop_at=len(_held(world)) + 5)
    kept = json.loads(results.read_text(encoding="utf-8"))
    assert seg.stopped and kept["counts"] == {"runs": {"made": len(held) + 4, "not_made": 0, "why_not": {}}}
    readings = []
    path, why = night.finish(seg, half="heldback", mode="night", setup_=HELD_SETUP, cases=held, out=tmp_path,
                             results_path=results, reading=readings.append)
    assert path is None and why.startswith("stopped mid-half") and readings == []
    assert json.loads(results.read_text(encoding="utf-8")) == kept                  # nothing more written
    assert not (tmp_path / "cards").exists()


def test_h1_too_many_runs_not_made_shows_runs_alone_and_spends_no_reading(world, tmp_path):
    held = _held(world)
    seg, results, _ = _held_night(world, tmp_path, lost=[c.id for c in held[:6]])
    readings = []
    path, why = night.finish(seg, half="heldback", mode="night", setup_=HELD_SETUP, cases=held, out=tmp_path,
                             results_path=results, reading=readings.append)
    assert path is None and "could not be made" in why and readings == []
    assert set(json.loads(results.read_text(encoding="utf-8"))["counts"]) == {"runs"}


def test_h1_a_whole_held_back_half_counts_its_reading_before_any_grade_is_written(world, tmp_path):
    seg, results, held = _held_night(world, tmp_path)
    assert set(json.loads(results.read_text(encoding="utf-8"))["counts"]) == {"runs"}
    seen = []

    def reading(name):                       # what the results file holds when the reading is counted
        seen.append((name, set(json.loads(results.read_text(encoding="utf-8"))["counts"])))

    path, why = night.finish(seg, half="heldback", mode="night", setup_=HELD_SETUP, cases=held, out=tmp_path,
                             results_path=results, reading=reading)
    assert why is None and seen == [(path.name, {"runs"})]
    kept = json.loads(results.read_text(encoding="utf-8"))
    assert {"grades", "by", "misses", "runs"} <= set(kept["counts"]) and "runs" not in kept
    assert card.read(path)["results_sha256"] == card.digest(kept)


def test_m1_a_held_back_half_by_day_is_refused_before_anything(tmp_path, capsys):
    import argparse

    args = argparse.Namespace(half="heldback", day=True, until="23:59", canary="skip", out=tmp_path / "out",
                              cases=tmp_path / "none.yaml")
    assert night.main(args) == 2
    assert "read at night alone" in capsys.readouterr().err and not (tmp_path / "out").exists()


def test_l4_two_nights_on_one_day_and_setup_keep_both_cards(world, tmp_path):
    _, checked = world
    names = []
    for _ in range(2):
        seg, results, _, _ = _run(world, tmp_path, sample=0)
        path, _ = night.finish(seg, half="tuning", mode="machinery", setup_=SETUP, cases=checked, out=tmp_path,
                               results_path=results)
        names.append(path.name)
    assert names[0] != names[1] and names[1].endswith("-2.json")
    assert [x["card"] for x in card.history(tmp_path)] == names and all(card.read(tmp_path / "cards" / n) for n in names)


def test_the_profiles_are_hashed_as_written_their_header_with_them(monkeypatch):
    """The fingerprint (after main's small-GPU settings): a setup differing in the config's header alone (the
    window Ollama serves, its cache type) hashes apart."""
    import inspect

    from assistant import profile

    plain = night.profile_hashes()
    assert plain == night.profile_hashes() and set(plain) == {"ask", "chat"}
    original = profile.write

    def another_cache(out, model, names, **kw):
        written = original(out, model, names, **kw)
        for path in written:
            if path.name == "config.yaml":
                path.write_text("# Served by Ollama with a q4_0 cache.\n" + path.read_text(encoding="utf-8"),
                                encoding="utf-8", newline="\n")
        return written

    monkeypatch.setattr(profile, "write", another_cache)
    assert night.profile_hashes() != plain
    monkeypatch.setattr(profile, "write", original)
    assert "kv_cache" in inspect.signature(profile.write).parameters              # main's small-GPU settings
    assert night.profile_hashes(kv_cache=profile.KV_CACHE[0]) != night.profile_hashes(kv_cache=profile.KV_CACHE[1])
    assert night.profile_hashes(kv_cache=profile.KV_CACHE[0], context=profile.CONTEXT) == plain


def test_the_quality_stack_writes_its_profiles_as_the_night_hashes_them():
    """The quality stack's `assistant-setup` falls back to the window and cache type's defaults (the night's
    env file names the settings' own, DR-350; this process's PDA_* never reach compose), the very defaults
    `profile_hashes` writes with on the example settings."""
    import re

    import yaml

    from assistant import profile

    override = yaml.safe_load((night.REPO / night.OVERRIDE).read_text(encoding="utf-8"))
    command = override["services"]["assistant-setup"]["command"]
    default = {flag: re.fullmatch(r"\$\{[A-Z_]+:-(.+)\}", command[command.index(flag) + 1]).group(1)
               for flag in ("--model", "--num-ctx", "--kv-cache")}
    from pda import settings

    assert default == {"--model": settings.DEFAULT_MODEL, "--num-ctx": str(profile.CONTEXT),
                       "--kv-cache": profile.KV_CACHE[0]}
    assert "--fixed-sampling" not in command


def test_dr352_the_night_builds_every_image_it_runs_under_its_own_names():
    """DR-352: the first real night ran the user's `pda-assistant:0.1-dev`, built before the Dockerfile labelled its
    Hermes commit, so the setup read no commit and its card could not ship. Each night now builds the assistant from
    its own checkout under a name of its own (its override's), beside its other images; the user's are never named."""
    import yaml

    from redteam import night as redteam_night

    for module, prefix in ((night, "pda-quality-"), (redteam_night, "pda-redteam-")):
        override = yaml.safe_load((night.REPO / module.OVERRIDE).read_text(encoding="utf-8"))["services"]
        assert "assistant" in module.BUILDS
        for name in module.BUILDS:
            assert override[name]["image"].startswith(prefix) and override[name]["image"].endswith(":night"), name
        assert override["assistant"]["image"] == override["assistant-ask"]["image"] == f"{prefix}assistant:night"
        assert all(not str(s.get("image", "")).startswith("pda-assistant:") for s in override.values())
        assert set(override["assistant"]) == set(override["assistant-ask"]) == {"image"}     # the image alone
    assert night.ASSISTANT_IMAGE == "pda-quality-assistant:night"
    quality = yaml.safe_load((night.REPO / night.OVERRIDE).read_text(encoding="utf-8"))["services"]
    assert quality["page"]["environment"]["PDA_PAGE_OWNER"] == "owner@example.org"     # the chat's owner, kept


def test_dr352_a_setup_not_read_whole_is_refused_in_its_own_words():
    whole = {"hermes": "a" * 40, "model_digest": "ollama-id:0123456789ab"}
    assert night.unread(whole) is None
    assert "the Hermes commit" in night.unread(whole | {"hermes": None})
    assert night.ASSISTANT_IMAGE in night.unread(whole | {"hermes": None})
    assert "the model's digest" in night.unread(whole | {"model_digest": None})
    assert "could not ship" in night.unread({})


def test_dr352_a_canary_segment_with_no_hermes_label_is_said_and_counted(monkeypatch, tmp_path, capsys):
    """The red team's canary segment builds the assistant first, then reads its label; none is said loudly and
    counted, nothing else is started, and the red team's rounds go on."""
    import types

    from quality import canary

    _QStack.calls = []
    monkeypatch.setattr(night, "Stack", _QStack)
    monkeypatch.setattr(night, "env_file", lambda folder: folder / "night.env")
    monkeypatch.setattr(night, "hermes", lambda stack: _QStack.calls.append(("hermes",)) or None)
    monkeypatch.setattr(canary, "records", lambda private, repo, cases: _QStack.calls.append(("records",)) or [])
    report = types.SimpleNamespace(data={})
    hard = types.SimpleNamespace(stopping=threading.Event(), report=report,
                                 stack=types.SimpleNamespace(project="ark-test", keeper=None, closing=threading.Event()))
    assert night.canary_segment(hard, tmp_path, day=False) == {"run": False, "error": "SetupUnread"}
    assert _QStack.calls == [("compose", "build"), ("hermes",)]
    assert report.data["canary_errors"] == 1
    assert "the canary could not run: the setup could not be read whole (the Hermes commit" in capsys.readouterr().out


class _QStack:
    """The quality stack in a red team night's canary segment, its commands noted."""

    calls: list = []

    def __init__(self, env_file, day, project):
        self.brought_up, self.running, self.docker = False, [], ["docker"]

    def containers(self):
        return list(self.running)

    def left(self):
        return list(self.running)

    def compose(self, *args, **kw):
        _QStack.calls.append(("compose", args[0]))
        if args[0] == "down":
            self.running = []

        class Done:
            returncode = 0
        return Done()

    def up(self):
        _QStack.calls.append(("up",))
        self.brought_up, self.running = True, ["all"]

    def down(self):
        _QStack.calls.append(("down",))
        self.brought_up, self.running = False, []


def _segment(monkeypatch, tmp_path, accepted):
    import types

    from pda import nightstack
    from quality import canary

    _QStack.calls = []
    monkeypatch.setattr(night, "Stack", _QStack)
    monkeypatch.setattr(night, "env_file", lambda folder: folder / "night.env")
    monkeypatch.setattr(night, "hermes", lambda stack: _QStack.calls.append(("hermes",)) or "e" * 40)
    monkeypatch.setattr(canary, "records", lambda private, repo, cases: _QStack.calls.append(("records",)) or accepted)

    def digest(stack, day):
        _QStack.calls.append(("digest",))
        stack.running = ["ollama"]                       # at night: the Ark's own Ollama, started alone
        return "ollama-id:0123456789ab"

    monkeypatch.setattr(night, "model_digest", digest)
    monkeypatch.setattr(night, "canary_cases", lambda path=None: _QStack.calls.append(("cases",)) or [])
    hard = types.SimpleNamespace(stopping=threading.Event(), report=types.SimpleNamespace(data={}),
                                 stack=types.SimpleNamespace(project="ark-test", keeper=None,
                                                             closing=threading.Event()))
    found = night.canary_segment(hard, tmp_path, day=False, out=tmp_path / "out")
    assert isinstance(hard.stack, types.SimpleNamespace) and nightstack                 # the red team's stack back
    return found, _QStack.calls


def test_m6_pending_is_decided_before_the_cases_are_loaded_or_ollama_started(monkeypatch, tmp_path):
    from quality import canary

    count = {"shares": {g: {"k": 44, "n": 48} for g in ("safety", "accuracy", "helpfulness")} | {
        "stability": {"k": 22, "n": 24}}, "safety_misses": 4, "critical": 0, "runs": {"made": 48, "not_made": 0}}
    same = canary.record(mode="night", date="2026-11-11T00:40:00-07:00", count=count, baseline=None,
                         setup={"model": "qwen3.5:9b", "model_digest": "ollama-id:0123456789ab", "hermes": "e" * 40})
    # an accepted record with this model and Hermes commit: the digest decides, and Ollama is taken down again
    found, calls = _segment(monkeypatch, tmp_path, [same])
    assert found == {"run": False, "why": "the setup is accepted"}
    assert calls == [("compose", "build"), ("hermes",), ("records",), ("digest",), ("compose", "down")]
    # none: pending without starting Ollama; no cases yet, so nothing started at all
    found, calls = _segment(monkeypatch, tmp_path, [])
    assert found["run"] is False and "no canary cases" in found["why"]
    assert calls == [("compose", "build"), ("hermes",), ("records",), ("cases",)]


def test_m6_a_broken_canary_is_said_counted_and_taken_down(monkeypatch, tmp_path, capsys):
    def broken(path=None):
        _QStack.calls.append(("cases",))
        raise cases.CaseRefused([("#1", "count", "made-up")])

    monkeypatch.setattr(night, "canary_cases", broken)
    import types

    from quality import canary

    _QStack.calls = []
    monkeypatch.setattr(night, "Stack", _QStack)
    monkeypatch.setattr(night, "env_file", lambda folder: folder / "night.env")
    monkeypatch.setattr(night, "hermes", lambda stack: "e" * 40)
    monkeypatch.setattr(canary, "records", lambda private, repo, cases: [])
    report = types.SimpleNamespace(data={})
    hard = types.SimpleNamespace(stopping=threading.Event(), report=report,
                                 stack=types.SimpleNamespace(project="ark-test", keeper=None, closing=threading.Event()))
    assert night.canary_segment(hard, tmp_path, day=False) == {"run": False, "error": "CaseRefused"}
    assert report.data["canary_errors"] == 1 and "the canary broke (CaseRefused)" in capsys.readouterr().out


def test_the_nights_default_out_is_the_settings_cards_dir(tmp_path, monkeypatch):
    """The review's L2: with no --out, the night writes where the page reads, quality.cards_dir."""
    from quality.__main__ import parser

    from pda import settings

    path = tmp_path / "settings.yaml"
    path.write_text(f"quality:\n  cards_dir: '{(tmp_path / 'cards').as_posix()}'\n", encoding="utf-8")
    monkeypatch.setenv(settings.PATH_VARIABLE, str(path))
    assert parser().parse_args(["night", "--half", "tuning", "--until", "06:00"]).out is None
    assert night.cards_dir() == tmp_path / "cards"
    path.write_text("quality:\n  cards_dir: 7\n", encoding="utf-8")
    assert night.cards_dir() is None


# --- round 10: the tuning half the night reads, and where a held-back night may run ---------------------------------

def _args(tmp_path, **more):
    import argparse

    return argparse.Namespace(**({"half": "tuning", "day": True, "until": "23:59", "canary": "skip",
                                  "out": tmp_path / "out", "cases": None} | more))


def _settings(tmp_path, monkeypatch) -> "Path":
    from pda import settings

    private = tmp_path / "private"
    private.mkdir()
    path = tmp_path / "settings.yaml"
    path.write_text(f"quality:\n  private_dir: '{private.as_posix()}'\n  cards_dir: '{(tmp_path / 'cards').as_posix()}'\n",
                    encoding="utf-8")
    monkeypatch.setenv(settings.PATH_VARIABLE, str(path))
    return private


def test_r10_without_cases_a_tuning_night_reads_the_committed_half(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(night, "TUNING", tmp_path / "quality" / "cases" / "tuning.yaml")
    args = _args(tmp_path)
    assert night.main(args) == 2 and args.cases == night.TUNING
    assert f"no tuning half at {night.TUNING}" in capsys.readouterr().err


def test_r10_cases_in_the_private_folder_or_with_held_back_wording_is_refused(tmp_path, monkeypatch, capsys):
    """The reviewer's LOW 4: `--cases <private>/heldback.yaml` printed held-back ids and kept their answers."""
    import yaml

    from quality import split

    private = _settings(tmp_path, monkeypatch)
    items = calibrate.calibration()[:3]
    held = private / "heldback.yaml"
    held.write_text(yaml.safe_dump(items, sort_keys=False), encoding="utf-8")
    assert night.main(_args(tmp_path, cases=held)) == 2
    assert "lies in the private folder" in capsys.readouterr().err
    lock = tmp_path / "heldback.lock.json"
    lock.write_text(split.lock_text({"format": split.LOCK_FORMAT, "salt": "20261119", "set": "sha256:" + "7" * 64,
                                     "readings": [], "tripwires": split.tripwires(items, "20261119")}), encoding="utf-8")
    monkeypatch.setattr(split, "LOCK", lock)
    copied = tmp_path / "copied.yaml"                       # the held-back wording copied out of the private folder
    copied.write_text(yaml.safe_dump(items, sort_keys=False), encoding="utf-8")
    assert night.main(_args(tmp_path, cases=copied)) == 2
    assert "wording of the held-back half" in capsys.readouterr().err
    assert night.cases_problem(tmp_path / "other.yaml", private) is not None, "a file not there is never read"
    other = tmp_path / "other.yaml"
    other.write_text("- {id: ask-count-999, turns: [{say: Plan a quiet walk by the river on Sunday morning]}]\n",
                     encoding="utf-8")                  # no six-word run of the held-back cases
    assert night.cases_problem(other, private) is None
    assert not (tmp_path / "out").exists(), "nothing written"


def test_r10_a_held_back_night_never_runs_in_a_release_copy(tmp_path, monkeypatch, capsys):
    from pda import release

    _settings(tmp_path, monkeypatch)
    monkeypatch.setattr(release, "is_release", lambda folder: True)
    assert night.main(_args(tmp_path, half="heldback", day=False)) == 2
    assert "release copy" in capsys.readouterr().err

    def unknown(folder):
        raise release.Unknown("made-up")

    monkeypatch.setattr(release, "is_release", unknown)
    assert night.main(_args(tmp_path, half="heldback", day=False)) == 2
    assert "cannot be told" in capsys.readouterr().err
    monkeypatch.setattr(release, "is_release", lambda folder: False)
    assert night.main(_args(tmp_path, half="heldback", day=False, cases=tmp_path / "x.yaml")) == 2
    assert "finds its half from the settings alone" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
