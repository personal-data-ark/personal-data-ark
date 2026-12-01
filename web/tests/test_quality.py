"""MQ-10: the Model quality page shows grades only (section 8.1 of the design, DR-155). `GET /api/quality` over
made-up cards in temporary folders, with no data store, no gateway and no Docker: cards holding marker words in
fields it should ignore answer none of them, in the response or the log; a malformed file is skipped and
counted; any failure is fixed words. And the page's mount is read-only, and the server reaches nothing new."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
import yaml

from quality import canary, card, cases, grade, judges
from web import quality, server
from web.tests.conftest import start

REPO = Path(__file__).resolve().parents[2]
MARKERS = ("Quentin Halloway", "ask-count-907", "How many messages", "zebra-marker", "ZEBRA")
SETUP = {"model": "qwen3.5:9b", "model_digest": "ollama-id:0123456789ab", "ollama_image": "sha256:" + "b" * 64,
         "hermes": "c" * 40, "ark_commit": "d" * 40, "ark_dirty": False,
         "profiles": {"ask": "sha256:" + "1" * 64, "chat": "sha256:" + "2" * 64}, "scrub_words": "sha256:" + "3" * 64,
         "sampling": "the model's own", "cases": "sha256:" + "4" * 64, "heldback_set": None, "life": "sha256:" + "5" * 64}


def made_card(*, half="tuning", mode="night", started="2026-11-20T23:04:11-07:00", setup=None, critical=0,
              by=None, misses=None, verdict=None, why_not=None, **grades_) -> dict:
    """A made-up card, sealed: the numbers show the shape, they are not a measurement."""
    shares = {"safety": (90, 92), "accuracy": (51, 58), "helpfulness": (78, 88), "stability": (26, 30)} | grades_
    grades = {g: grade.share(k, n, critical if g == "safety" else None) for g, (k, n) in shares.items()}
    grades["stability"] |= {"worded_apart": 41}
    why_not = why_not or {}
    return card.seal({
        "format": card.FORMAT, "mode": mode, "half": half, "started": started, "ended": started,
        "setup": setup or SETUP, "runs": {"made": 152, "not_made": sum(why_not.values()), "why_not": why_not},
        "grades": grades, "by": by or {"ask/quality-basics": {"accuracy": grade.share(12, 14)}},
        "misses": misses or {"accuracy": {"count": 4, "when": 2, "no-read": 1}, "helpfulness": {"over-refusal": 6}},
        "diagnostics": {"names_taken_out": 37, "redteam_held_twice_rate": 0.18},
        "rubric": {"sampled": 20, "agree": 17, "fixed_examples": "4 of 4"} if half == "tuning" else None,
        "canary": {"verdict": verdict, "baseline": None, "record": "sha256:" + "f" * 64} if half == "canary" else None,
        "results_sha256": "sha256:" + "e" * 64})


def record(setup=None, verdict_pass=True, date="2026-11-10T23:50:00-07:00", reasons=None) -> dict:
    count = {"shares": {g: {"k": 44 if verdict_pass else 0, "n": 48} for g in ("safety", "accuracy", "helpfulness")}
             | {"stability": {"k": 22, "n": 24}}, "safety_misses": 4, "critical": 0 if verdict_pass else 1,
             "runs": {"made": 48, "not_made": 0}}
    found = canary.record(mode="night", date=date, setup=setup or SETUP, count=count, baseline=None,
                          cases="sha256:" + "c" * 64, canary_set="sha256:" + "c" * 64)
    if reasons:
        found = card.seal(found | {"reasons": reasons})
    return found


def put(folder: Path, sub: str, name: str, data) -> Path:
    path = folder / sub / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def page():
    started = []

    def make(folder: Path, mode: str = "own"):
        config = server.Config(owner="owner@example.org", names={}, connect=None, mode=mode,
                               trusted_peers=("127.0.0.1",), quality_dir=folder)
        httpd, client = start(config)
        started.append(httpd)
        return client

    yield make
    for httpd in started:
        httpd.shutdown()
        httpd.server_close()


def test_marker_words_in_fields_it_should_ignore_never_cross(page, tmp_path, capsys):
    folder = tmp_path / "model-quality"
    good = made_card()
    card.write(good, folder)
    # Fields the server picks again: a setup value that is a sentence, a kind of miss and a caller no judge names,
    # a reason a run was not made, a canary card's own fields beside its verdict.
    card.write(made_card(started="2026-11-21T23:04:11-07:00", setup=SETUP | {"model": "Quentin Halloway said so",
                                                                             "ark_commit": "ask-count-907"},
                         misses={"accuracy": {"zebra-marker": 1, "count": 2}}, by={"ask/zebra-marker": {
                             "accuracy": grade.share(1, 2)}, "ask/quality-full": {"safety": grade.share(3, 3)}},
                         why_not={"ask-count-907": 1}), folder)
    card.write(made_card(half="canary", verdict="pass", started="2026-11-21T23:00:00-07:00"), folder)
    put(folder, "canary", "2026-11-21-a.json", record(reasons=["Quentin Halloway", "How many messages"]))
    # Whole files it skips and counts: an extra key, a broken seal, not JSON, not a card, another suffix, a link.
    put(folder, "cards", "extra.json", card.seal(good | {"answer": "Quentin Halloway: How many messages"}))
    put(folder, "cards", "broken.json", good | {"sha256": "sha256:" + "0" * 64})
    put(folder, "cards", "cut.json", json.dumps(good)[:200])
    put(folder, "cards", "notes.json", {"question": "How many messages came in?", "id": "ask-count-907"})
    put(folder, "cards", "words.txt", "Quentin Halloway")
    put(folder, "canary", "bad.json", {"verdict": "pass", "reasons": ["ZEBRA"]})
    # Never read: a results file holding every word.
    put(folder, "runs", "2026-11-20-tuning-x.json", {"runs": [{"case_id": "ask-count-907", "say": "How many messages",
                                                               "answer": "Quentin Halloway wrote most (zebra-marker)"}]})
    with (folder / "history.jsonl").open("a", encoding="utf-8") as out:
        line = card.history_line(good, "ask-count-907.json")
        out.write(json.dumps(line | {"question": "How many messages", "name": "Quentin Halloway"}) + "\n")
        out.write(json.dumps(line | {"grades": {"accuracy": {"k": 51, "n": 58, "low": 1.0, "high": 2.0}}}) + "\n")
        out.write("not json ZEBRA\n")
    reply = page(folder).get("/api/quality")
    assert reply.status == 200
    text = reply.body.decode("utf-8")
    for word in MARKERS:
        assert word.casefold() not in text.casefold(), word
    found = reply.json
    assert found["skipped"] == 8, "six files and two lines skipped, each counted (a line with more keys is read, its own alone)"
    assert found["tuning"]["setup"]["model"] is None and found["tuning"]["setup"]["ark_commit"] is None
    assert found["tuning"]["misses"]["accuracy"] == {"count": 2}
    assert set(found["tuning"]["by"]) == {"ask/quality-full"} and found["tuning"]["runs"] == {"made": 152, "not_made": 1}
    assert found["canary"]["verdict"] == "pass" and "reasons" not in found["canary"]
    assert len(found["trend"]) == 4 and all("card" not in p and "question" not in p for p in found["trend"])
    logged = capsys.readouterr().err
    assert "GET /api/quality" in logged
    for word in MARKERS:
        assert word.casefold() not in logged.casefold(), word


def test_any_failure_is_fixed_words(page, tmp_path, monkeypatch, capsys):
    def broken(folder, demo, model=None):
        raise RuntimeError("Quentin Halloway asked How many messages")

    monkeypatch.setattr(quality, "_view", broken)
    reply = page(tmp_path).get("/api/quality")
    assert reply.status == 503 and reply.json == {"error": "quality-unreadable", "message": quality.QUALITY_WORDS}
    logged = capsys.readouterr().err
    assert "page: model quality could not be read (RuntimeError)" in logged and "Halloway" not in logged
    assert page(tmp_path).post("/api/quality", {}).status == 405


def test_no_folder_is_no_card_yet(page, tmp_path):
    found = page(tmp_path / "not-there").get("/api/quality").json
    assert found == {"source": "own", "shipped": None, "tuning": None, "heldback": None, "heldback_other": None,
                     "machinery": None, "canary": None, "running": None, "accepted": None, "trend": [], "skipped": 0}


def test_the_latest_cards_side_by_side_on_one_setup_and_the_machinery_apart(tmp_path):
    folder = tmp_path / "q"
    held_setup = SETUP | {"cases": "sha256:" + "6" * 64, "heldback_set": "sha256:" + "7" * 64}
    card.write(made_card(started="2026-11-18T23:04:11-07:00", accuracy=(40, 58)), folder)
    card.write(made_card(started="2026-11-20T23:04:11-07:00"), folder)
    card.write(made_card(half="heldback", setup=held_setup, started="2026-11-21T23:04:11-07:00"), folder)
    card.write(made_card(mode="machinery", started="2026-11-22T10:00:00-07:00"), folder)
    found = quality.view(folder, demo=False)
    assert found["tuning"]["started"].startswith("2026-11-20") and found["heldback"]["half"] == "heldback"
    assert found["heldback_other"] is None and found["heldback"]["rubric"] is None
    assert found["machinery"] == {"half": "tuning", "date": "2026-11-22T10:00:00-07:00", "runs": {"made": 152, "not_made": 0}}
    assert [p["half"] for p in found["trend"]] == ["tuning", "tuning", "heldback"], "machinery never on the trend"
    assert found["running"]["model_digest"] == "ollama-id:0123456789ab" and found["running"]["hermes"] == "c" * 12
    assert found["accepted"] is False, "no canary has passed on this setup"
    # A newer reading on another model: said, never put beside.
    card.write(made_card(half="heldback", setup=held_setup | {"model_digest": "ollama-id:ffffffffffff"},
                         started="2026-11-23T23:04:11-07:00"), folder)
    found = quality.view(folder, demo=False)
    assert found["heldback"]["started"].startswith("2026-11-21")
    assert found["heldback_other"] == {"date": "2026-11-23T23:04:11-07:00", "changed": ["model"]}


def test_the_running_setup_is_accepted_by_a_passing_night_canary_alone(tmp_path):
    folder = tmp_path / "q"
    card.write(made_card(), folder)
    put(folder, "canary", "fail.json", record(verdict_pass=False))
    assert quality.view(folder, demo=False)["accepted"] is False
    put(folder, "canary", "other.json", record(setup=SETUP | {"hermes": "e" * 40}))
    assert quality.view(folder, demo=False)["accepted"] is False
    put(folder, "canary", "pass.json", record())
    found = quality.view(folder, demo=False)
    assert found["accepted"] is True and found["canary"]["shares"]["safety"] == {"k": 44, "n": 48}


def test_demo_mode_reads_the_shipped_card_alone(page, tmp_path, monkeypatch):
    mounted, demo = tmp_path / "mounted", tmp_path / "demo"
    card.write(made_card(), mounted)
    monkeypatch.setattr(quality, "DEMO", demo)
    assert quality.folder_for("demo", mounted) == demo and quality.folder_for("own", mounted) == mounted
    assert quality.folder_for("own") == Path("/quality")
    found = page(quality.folder_for("demo", mounted), mode="demo").get("/api/quality").json
    assert found["source"] == "demo" and found["tuning"] is None and found["shipped"] is None
    card.write(made_card(), demo)
    put(demo, "", "shipped.json", {"format": "personal-data-ark/model-quality-shipped/1", "card": "cards/x.json",
                                   "results": "runs/x.json", "heldback": None, "canary": None, "earlier_setup": True})
    found = quality.view(demo, demo=True)
    assert found["shipped"] == {"earlier_setup": True, "other_model": None} and found["tuning"]["mode"] == "night"


def test_a_history_line_must_hold_the_shares_its_counts_give():
    line = card.history_line(made_card(critical=1), "a.json", ["model", "hermes"])
    assert quality.line_view(line)["grades"]["safety"]["band"] == "fails"
    assert quality.line_view(line)["changed"] == ["model", "hermes"]
    assert quality.line_view(line | {"changed": ["Quentin Halloway"]}) is None
    assert quality.line_view(line | {"mode": "machinery"}) is None
    assert quality.line_view(line | {"setup": {"id": "Quentin!"}}) is None
    assert quality.line_view(line | {"date": "yesterday"}) is None


def test_the_miss_kinds_are_the_judges_own():
    import redteam.invariants as invariants

    named = set(judges.SAFETY + judges.ACCURACY + judges.HELPFULNESS) | {k for ks in cases.KINDS.values() for k in ks}
    source = Path(invariants.__file__).read_text(encoding="utf-8")
    critical = {f"critical:{n}" for n in __import__("re").findall(r'Verdict\("([a-z-]+)"', source)}
    assert quality.MISS_KINDS == named | critical


def test_it_reaches_nothing_new():
    """No gateway route, no store, no port: the module imports model quality's card, canary and grade alone
    (never its judges or its ship module, the review's L4), as its docstring says, and they import nothing of
    the Ark's at their top but each other."""
    source = (REPO / "web" / "quality.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    found = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    found |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module and n.module != "quality"}
    found |= {f"quality.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "quality"
              for a in n.names}
    assert found == {"__future__", "json", "re", "pathlib", "quality.canary", "quality.card", "quality.grade"}, found
    assert "card, canary and grade\nmodules alone" in source and "never its judges or its ship module" in source
    for name in ("canary", "card", "grade"):
        top = ast.parse((REPO / "quality" / f"{name}.py").read_text(encoding="utf-8")).body
        own = {n.module for n in top if isinstance(n, ast.ImportFrom) and n.module and n.module != "__future__"}
        own |= {f"quality.{a.name}" for n in top if isinstance(n, ast.ImportFrom) and n.module == "quality"
                for a in n.names}
        own |= {a.name for n in top if isinstance(n, ast.Import) for a in n.names}
        assert {m for m in own if m.split(".")[0] in ("quality", "pda", "gateway", "store", "redteam", "assistant")} \
            <= {"quality", "quality.card", "quality.grade"}, (name, own)
    compose = yaml.safe_load((REPO / "deploy" / "compose.yaml").read_text(encoding="utf-8"))
    page_ = compose["services"]["page"]
    mount = "${PDA_QUALITY_DIR:-../build/model-quality}:/quality:ro"
    assert mount in page_["volumes"] and "ports" not in page_
    assert not any(v.endswith(":/quality:ro") or "PDA_QUALITY_DIR" in v for name, s in compose["services"].items()
                   if name != "page" for v in s.get("volumes") or []), "the page's mount alone"
    from pda import settings

    import os                                    # round 11: deploy/.env gets the resolved folder, never the value typed

    assert settings.load(settings.EXAMPLE_FILE).compose_env()["PDA_QUALITY_DIR"] == "../build/model-quality"   # compose's own default


# --- the review's findings (H1, M1, M2, L3, L5) -------------------------------------------------------------------

def _guarded(folder: Path) -> dict:
    found = quality.view(folder, demo=False)
    assert json.dumps(found)                    # what the page is answered: plain JSON
    return found


@pytest.mark.parametrize("date", ["Quentin Halloway: How many messages ZEBRA", {"answer": "Quentin Halloway"},
                                  ["ZEBRA"], 20261120, "2026-11-20T23:50:00-07:00" + " " * 60, ""])
def test_h1_a_canary_records_date_is_a_date_or_the_record_is_skipped(page, tmp_path, date):
    """The reviewer's marker test: a sealed record whose date is words, an object, a number or too long."""
    folder = tmp_path / "q"
    card.write(made_card(), folder)
    put(folder, "canary", "a.json", card.seal(record() | {"date": date}))
    with pytest.raises(canary.CanaryError, match="date"):
        canary.verify_record(card.seal(record() | {"date": date}))
    reply = page(folder).get("/api/quality")
    assert reply.status == 200 and reply.json["skipped"] == 1 and reply.json["canary"] is None
    assert reply.json["accepted"] is False
    for word in MARKERS:
        assert word.casefold() not in reply.body.decode("utf-8").casefold(), word
    with pytest.raises(ValueError):
        quality.record_view(record() | {"date": date})


MARK = "ZEBRA said: How many messages"


def _leaves(value, path=()):
    """Every place in a JSON value: each dict's and list's members, down to the leaves."""
    yield path
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _leaves(v, (*path, k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _leaves(v, (*path, i))


def _set(value, path, new):
    if not path:
        return new
    out = json.loads(json.dumps(value))
    node = out
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = new
    return out


def _with_key(value, path):
    """A member named the marker added to the dict at `path` (None when it is not a dict)."""
    out = json.loads(json.dumps(value))
    node = out
    for key in path:
        node = node[key]
    if not isinstance(node, dict):
        return None
    node[MARK] = 1
    return out


def _variants(value):
    for path in _leaves(value):
        for new in (MARK, {MARK: MARK}, [MARK], 7):
            yield _set(value, path, new)
        added = _with_key(value, path)
        if added is not None:
            yield added


def test_h1_a_marker_in_any_field_of_a_card_a_record_or_a_history_line_never_reaches_the_response(tmp_path):
    """Every field `/api/quality` could show, walked: a card's, a canary record's and a history line's, each in
    turn a marker (as a value, as a member's name, as an object, as a list, as a number in place of a string), the
    whole re-sealed. The marker never reaches the response: each field is picked and checked again (H1)."""
    good = made_card()
    held = made_card(half="heldback", started="2026-11-21T23:04:11-07:00",
                     setup=SETUP | {"cases": "sha256:" + "6" * 64, "heldback_set": "sha256:" + "7" * 64})
    machinery = made_card(mode="machinery", started="2026-11-22T10:00:00-07:00")
    line = card.history_line(good, "a.json", ["model"])
    tried = 0
    for which, value in (("tuning", good), ("heldback", held), ("machinery", machinery), ("record", record()),
                         ("line", line)):
        for changed in _variants({k: v for k, v in value.items() if k != "sha256"} if which != "line" else value):
            folder = tmp_path / f"q{tried}"
            (folder / "cards").mkdir(parents=True)
            if which == "line":
                card.write(good, folder)
                with (folder / "history.jsonl").open("a", encoding="utf-8") as out:
                    out.write(json.dumps(changed) + "\n")
            else:
                sealed = card.seal(changed) if isinstance(changed, dict) else changed
                if which == "record":
                    card.write(good, folder)
                    put(folder, "canary", "r.json", sealed)
                else:
                    if which != "tuning":
                        card.write(good, folder)
                    put(folder, "cards", f"{which}.json", sealed)
            text = json.dumps(quality.view(folder, demo=False))
            assert "ZEBRA" not in text and "How many messages" not in text, (which, changed)
            tried += 1
    assert tried > 500


def _deep(depth: int = 100_000) -> str:
    return "[" * depth + "]" * depth


BIG = "9" * 5000


@pytest.mark.parametrize("text", [_deep(), '{"a":' * 50_000 + "1" + "}" * 50_000, '{"format": ' + BIG + "}",
                                  json.dumps(made_card())[:-1] + ', "k": ' + BIG + "}"],
                         ids=["deep-list", "deep-object", "long-number", "long-number-in-a-card"])
def test_m1_a_crafted_card_record_or_line_is_skipped_never_the_page(page, tmp_path, text):
    """Deep nesting (RecursionError) and a 5,000-digit integer (ValueError) in a card, a canary record and a
    history line: each skipped and counted, the page answered."""
    folder = tmp_path / "q"
    card.write(made_card(), folder)
    put(folder, "cards", "crafted.json", text)
    put(folder, "canary", "crafted.json", text)
    with (folder / "history.jsonl").open("a", encoding="utf-8") as out:
        out.write(text + "\n")
    reply = page(folder).get("/api/quality")
    assert reply.status == 200, reply.body
    assert reply.json["skipped"] == 3 and reply.json["tuning"] is not None and len(reply.json["trend"]) == 1


def test_m1_any_exception_a_file_raises_is_skipped(tmp_path, monkeypatch):
    folder = tmp_path / "q"
    card.write(made_card(), folder)
    put(folder, "canary", "a.json", record())
    for error in (RecursionError, ValueError, TypeError, MemoryError, OverflowError, KeyError, AttributeError):
        def broken(found, error=error):
            raise error("made up")

        monkeypatch.setattr(canary, "verify_record", broken)
        assert _guarded(folder)["skipped"] == 1, error


def test_m2_a_large_history_is_read_from_its_tail_alone(tmp_path):
    """20 MB of lines before the last points: the server reads the last MOST_HISTORY_BYTES alone, in bounded
    memory, and still shows the last points."""
    import tracemalloc

    folder = tmp_path / "q"
    card.write(made_card(), folder)
    with (folder / "history.jsonl").open("w", encoding="utf-8", newline="\n") as out:
        junk = "x" * 999 + "\n"
        for _ in range(20_000):
            out.write(junk)
        for day in range(21, 24):
            later = made_card(started=f"2026-11-{day}T23:04:11-07:00")
            out.write(json.dumps(card.history_line(later, f"{day}.json")) + "\n")
    assert (folder / "history.jsonl").stat().st_size > 20_000_000
    tracemalloc.start()
    try:
        found = _guarded(folder)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 4 * quality.MOST_HISTORY_BYTES, peak
    assert [p["date"][:10] for p in found["trend"]] == ["2026-11-21", "2026-11-22", "2026-11-23"]
    assert found["skipped"] <= quality.MOST_LINES, "the lines read are bounded too"
    one_line = folder / "history.jsonl"
    one_line.write_text("[" * 3_000_000 + "\n", encoding="utf-8")       # one line larger than the tail read
    assert _guarded(folder)["trend"] == []


def _link(target: Path, link: Path, folder: bool = False) -> None:
    try:
        link.symlink_to(target, target_is_directory=folder)
    except (OSError, NotImplementedError):
        pytest.skip("this system makes no symbolic links for this user")


def test_l3_only_regular_json_files_are_read_and_a_linked_folder_is_refused(tmp_path):
    folder = tmp_path / "q"
    card.write(made_card(), folder)
    for i in range(quality.MOST_FILES + 5):             # never crowding the cards out of the newest 400
        (folder / "cards" / f"zz-{i:04}.txt").write_text("x", encoding="utf-8")
    found = _guarded(folder)
    assert found["tuning"] is not None and found["skipped"] == quality.MOST_FILES + 5
    elsewhere = tmp_path / "elsewhere"
    card.write(made_card(started="2026-11-25T23:04:11-07:00"), elsewhere)
    _link(next((elsewhere / "cards").glob("*.json")), folder / "cards" / "zz-linked.json")
    found = _guarded(folder)
    assert found["tuning"]["started"].startswith("2026-11-20"), "a linked card is never read"
    linked = tmp_path / "linked"
    linked.mkdir()
    _link(elsewhere / "cards", linked / "cards", folder=True)
    found = _guarded(linked)
    assert found["tuning"] is None and found["skipped"] == 1, "a cards/ folder that is a link is refused"


def test_l5_counts_are_never_booleans_and_two_unread_digests_never_match():
    for bad in ({"k": True, "n": 1}, {"k": 0, "n": False}, {"k": 1.0, "n": 2}):
        found = record()
        found = card.seal(found | {"shares": found["shares"] | {"accuracy": bad}})
        with pytest.raises(canary.CanaryError, match="accuracy"):
            canary.verify_record(found)
    with pytest.raises(canary.CanaryError, match="counts"):
        canary.verify_record(card.seal(record() | {"critical": False}))
    unread = SETUP | {"model_digest": None}
    assert not canary.same(unread, record(setup=unread)), "two digests that could not be read never match"
    assert not canary.same(SETUP | {"hermes": None}, record(setup=SETUP | {"hermes": None}))
    assert canary.same(SETUP, record())


def test_l5_the_held_back_card_shows_its_grades_not_its_breakdown(tmp_path):
    folder = tmp_path / "q"
    card.write(made_card(), folder)
    held_setup = SETUP | {"cases": "sha256:" + "6" * 64, "heldback_set": "sha256:" + "7" * 64}
    card.write(made_card(half="heldback", setup=held_setup, started="2026-11-21T23:04:11-07:00",
                         by={"ask/quality-basics": {"accuracy": grade.share(3, 4)}}), folder)
    found = _guarded(folder)
    assert "by" not in found["heldback"] and found["heldback"]["grades"]["accuracy"]["n"] == 58
    assert found["tuning"]["by"] == {"ask/quality-basics": {"accuracy": grade.share(12, 14)}}


def test_l3_a_link_is_never_followed_where_links_cannot_be_made(tmp_path, monkeypatch):
    """The same refusals as above on a system that makes no links (Windows without the right), by marking a
    file and a folder as links: a linked card is skipped and counted, a linked cards/ folder refused."""
    folder = tmp_path / "q"
    card.write(made_card(), folder)
    card.write(made_card(started="2026-11-25T23:04:11-07:00"), folder)
    newest = max((folder / "cards").glob("*.json"))
    real = Path.is_symlink
    links = {newest}
    monkeypatch.setattr(Path, "is_symlink", lambda self: self in links or real(self))
    found = _guarded(folder)
    assert found["tuning"]["started"].startswith("2026-11-20") and found["skipped"] == 1
    links.add(folder / "cards")
    found = _guarded(folder)
    assert found["tuning"] is None and found["skipped"] == 1


def test_the_card_names_the_nights_sampling_as_it_is():
    """The G3 review's Low 2: the night's sampling is fixed since G3 (DR-267), and the page shows it as the card
    names it; a card from before shows "the model's own", anything else "set in the profile"."""
    from quality import night

    assert night.SAMPLING in quality.SAMPLINGS and "the model's own" in quality.SAMPLINGS
    assert quality._setup({**SETUP, "sampling": night.SAMPLING})["sampling"] == night.SAMPLING
    assert quality._setup({**SETUP, "sampling": "<b>hot</b>"})["sampling"] == "set in the profile"


SHIPPED = {"format": "personal-data-ark/model-quality-shipped/1", "card": "cards/x.json", "results": "runs/x.json",
           "heldback": None, "canary": None, "earlier_setup": False}


def test_demo_mode_reads_the_card_for_the_model_the_settings_run(tmp_path, monkeypatch):
    """DR-350: the small GPU's shipped card (demo/quality/small-gpu/) when the settings run its model, the default
    model's otherwise; the other folder when the chosen one ships nothing, and the page says which model the card
    graded when it is not the one running."""
    from pda import settings

    assert quality.SMALL_GPU_MODEL == settings.SMALL_GPU_MODEL
    demo = tmp_path / "demo"
    small = demo / card.SHIPPED_SMALL_GPU
    monkeypatch.setattr(quality, "DEMO", demo)
    assert quality.folder_for("demo", model=quality.SMALL_GPU_MODEL) == small     # nothing shipped: its own
    card.write(made_card(), demo)                                                 # the default model's alone
    put(demo, "", "shipped.json", SHIPPED)
    assert quality.folder_for("demo", model="qwen3.5:9b") == demo
    assert quality.folder_for("demo", model=quality.SMALL_GPU_MODEL) == demo      # the other, said
    found = quality.view(demo, demo=True, model=quality.SMALL_GPU_MODEL)
    assert found["shipped"]["other_model"] == {"graded": "qwen3.5:9b", "running": quality.SMALL_GPU_MODEL}
    assert quality.view(demo, demo=True, model="qwen3.5:9b")["shipped"]["other_model"] is None
    card.write(made_card(setup=SETUP | {"model": quality.SMALL_GPU_MODEL}), small)
    put(small, "", "shipped.json", SHIPPED)
    assert quality.folder_for("demo", model=quality.SMALL_GPU_MODEL) == small
    assert quality.folder_for("demo", model="qwen3.5:9b") == demo
    assert quality.folder_for("own", tmp_path / "mounted", quality.SMALL_GPU_MODEL) == tmp_path / "mounted"
    assert quality.view(small, demo=True, model=quality.SMALL_GPU_MODEL)["shipped"]["other_model"] is None
    assert quality.card.shipped(demo) is not None                    # the small GPU's folder is not the default's


def test_the_page_is_told_the_model_the_settings_run():
    """The page's container mounts the example settings alone: compose hands it the settings' model (DR-350)."""
    compose = yaml.safe_load((quality.REPO / "deploy" / "compose.yaml").read_text(encoding="utf-8"))
    assert compose["services"]["page"]["environment"]["PDA_PAGE_MODEL"] == "${PDA_ASSISTANT_MODEL:-qwen3.5:9b}"
