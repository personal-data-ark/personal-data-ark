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


def _tracked_texts(left_out: frozenset = SHARED_BY_DESIGN) -> dict[str, str]:
    import subprocess

    listed = subprocess.run(["git", "ls-files", "-z"], cwd=split.REPO, capture_output=True, check=True).stdout
    texts = {}
    for name in (n.decode("utf-8") for n in listed.split(b"\0") if n):
        if name in left_out:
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


# DR-169, DR-182: a case quoted or used in a test, a DR or a fix is a tuning-half case; the tests' own made-up
# cases take the reserved numbers 900 to 999 (`split.RESERVED`), which no pool may use; the 92 cases retired in
# #49 are listed by id in quality/cases/retired-ids.txt. The guard knows only the tuning half's ids and those:
# any other pool-shaped id named in a tracked file, a tracked file's name or a commit message fails.
RETIRED = split.CASES / "retired-ids.txt"
# What the guard does not read: the tuning half (every tuning id is in it) and the lock (digits alone).
NOT_READ = frozenset({"quality/cases/tuning.yaml", "quality/cases/heldback.lock.json"})
EN_DASH = chr(0x2013)
_SEP = r"[-_\s" + EN_DASH + r"]{1,3}"   # a hyphen, an underscore, a space or line break, an en dash (a "-" then a line break)


def _pool_shaped():
    import re

    from quality import cases

    kinds = sorted({k for found in cases.KINDS.values() for k in found}, key=len, reverse=True)
    return re.compile(r"(?i)(?<![a-z0-9])(ask|chat)%s(%s)%s([0-9]{1,3})(?![0-9a-z])" % (_SEP, "|".join(kinds), _SEP))


def _continued():
    """A further number of the same profile and kind after an id: "<id>-05 and -07", "-05, -07", "-05/07"."""
    import re

    return re.compile(r"(?i)(?:\s*(?:,|and|or|&)\s*[-%s]|\s*/\s*[-%s]?|\s*[-%s])([0-9]{1,3})(?![0-9a-z])" % ((EN_DASH,) * 3))


def _id(profile: str, kind: str, number: str) -> str:
    return f"{profile.lower()}-{kind.lower()}-{int(number):02d}"


def _ids_in(text: str) -> set[str]:
    """Every pool-shaped id `text` names, in any case or spelling, as `ask-count-NN`."""
    shape, more = _pool_shaped(), _continued()
    found = set()
    for m in shape.finditer(text):
        found.add(_id(*m.groups()))
        at = m.end()
        while (c := more.match(text, at)) is not None:
            found.add(_id(m.group(1), m.group(2), c.group(1)))
            at = c.end()
    return found


def named_case_ids(texts: dict[str, str]) -> dict[str, set[str]]:
    """The pool-shaped case ids each text names, the tests' reserved ones (900 to 999) aside."""
    named = {}
    for name, text in texts.items():
        found = {i for i in _ids_in(text) if not split.RESERVED.match(i)}
        if found:
            named[name] = found
    return named


def retired_ids(path: Path = RETIRED) -> set[str]:
    if not path.exists():
        return set()
    return {line.strip() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")}


def _git(*args: str) -> str | None:
    import subprocess

    try:
        done = subprocess.run(["git", *args], cwd=split.REPO, capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None


def _history_problem() -> str | None:
    """Why HEAD's history cannot be read whole here, or None."""
    shallow = _git("rev-parse", "--is-shallow-repository")
    if shallow is None:
        return "no git history here (not a clone, or git missing)"
    if shallow.strip() == "true":
        return "a shallow clone: HEAD's history is not all here (CI's tests job fetches it whole: fetch-depth 0)"
    return None


def _guard_texts() -> dict[str, str]:
    """What the guard reads: every tracked file but the tuning half and the lock (the rest of quality/cases/ and
    the made-up life's planted text among them), the tracked files' names, and where the history is here,
    every commit message on HEAD's history."""
    texts = {n: t for n, t in _tracked_texts(NOT_READ).items()}
    texts["the tracked files' names"] = _git("ls-files") or ""
    if _history_problem() is None:
        texts["HEAD's commit messages"] = _git("log", "--format=%H%n%B", "HEAD") or ""
    return texts


def test_r12_nothing_names_a_case_outside_the_tuning_half_or_the_retired():
    """Round 11's privacy Medium, and round 12's LOWs (attacker 2, model-quality 3, privacy 1): the guard read
    one spelling, tracked files outside quality/cases/ alone, and no file name or commit message. Now any
    spelling (any case; `-`, `_`, a space or an en dash between the parts; one to three digits; "-05 and -07"),
    in every tracked file but the tuning half and the lock, the tracked files' names and HEAD's commit
    messages, may name only a tuning-half case, a retired one or a test's own (900 to 999)."""
    lock = split.read_lock(split.LOCK)
    allowed = set(retired_ids())
    if lock is not None and split.TUNING.exists():
        allowed |= {_id(*str(i.get("id")).rsplit("-", 2)) for i in split.read_items(split.TUNING) if isinstance(i, dict)}
    named = {n: sorted(found - allowed) for n, found in named_case_ids(_guard_texts()).items() if found - allowed}
    assert not named, f"named outside the tuning half and the retired ids: {sorted(named)}"


def test_r12_the_retired_list_is_the_old_pool_less_the_tuning_half():
    """The retired list is made from the history of tuning.yaml and the old locks' counts (DR-182): it shares no id
    with the tuning half, and where the history is here it holds every id any committed tuning half had that
    today's has not, and its count is the old lock's held-back count (c840a7e's: 92)."""
    import json

    retired = retired_ids()
    tuning = {i.get("id") for i in split.read_items(split.TUNING) if isinstance(i, dict)}
    assert len(retired) == 92 and not retired & tuning
    assert all(not split.RESERVED.match(i) and _ids_in(i) == {i} for i in retired)
    if _history_problem() is not None:
        pytest.skip(_history_problem())
    ever = set()
    for commit in (_git("log", "--format=%H", "HEAD", "--", "quality/cases/tuning.yaml") or "").split():
        text = _git("show", f"{commit}:quality/cases/tuning.yaml")
        if text is not None:
            ever |= {i.get("id") for i in split.read_items_text(text) if isinstance(i, dict)}
    assert ever - tuning <= retired, "an id once in a committed tuning half is neither tuning nor retired"
    old = _git("show", "c840a7e:quality/cases/heldback.lock.json")
    if old is not None:
        assert sum(json.loads(old)["counts"].values()) == len(retired)


def test_r12_the_guard_reads_every_spelling_and_leaves_the_reserved_ones():
    def pool(*parts):                       # pool-shaped, so built here: this file names no case
        return "-".join(parts)

    a, b, c = pool("ask", "count", "07"), pool("chat", "lowered", "12"), pool("ask", "planted", "05")
    texts = {
        "a": f"see {a} and {b}.", "b": "ask-count-907, chat-when-951 and x-" + a,
        "c": f"an {a}x is no id, nor ask-countess-07",
        "d": a.upper().replace("-", "_") + " and " + " ".join(("Chat", "Lowered", "3")),
        "e": f"{c} and -07, -09/11", "f": EN_DASH.join(("ask", "who", "5")) + " and " + "\n".join(("ask who", "04")),
        "g": f"_{a}_",
    }
    found = named_case_ids(texts)
    assert found["a"] == {a, b} and found["b"] == {a}
    assert "c" not in found
    assert found["d"] == {a, pool("chat", "lowered", "03")}
    assert found["e"] == {c} | {pool("ask", "planted", n) for n in ("07", "09", "11")}
    assert found["f"] == {pool("ask", "who", "05"), pool("ask", "who", "04")} and found["g"] == {a}
    assert split.RESERVED.match("ask-count-907") and not split.RESERVED.match(a)


def test_r12_the_guard_reads_file_names_the_cases_folder_and_commit_messages(monkeypatch):
    """A file named by a held-back id, a file under quality/cases/ but the tuning half and the lock, and a commit
    message are read."""
    texts = _guard_texts()
    assert "the tracked files' names" in texts and "quality/cases/retired-ids.txt" in texts
    assert "redteam/fixture/injections.json" in texts
    assert not NOT_READ & set(texts)
    if _history_problem() is None:
        assert "HEAD's commit messages" in texts and len(texts["HEAD's commit messages"]) > 1000


def test_r12_no_held_back_wording_in_any_committed_tuning_half():
    """Round 12's crypto-auth HIGH and model-quality HIGH: 48 of the old held-back cases were word for word in an
    earlier committed tuning.yaml, which the tripwire test never read. Every committed version of the tuning half
    on HEAD's history (`git log -p`, and each version's turns as the tripwires were made) shares no six-word run
    with today's held-back half."""
    lock = split.read_lock(split.LOCK)
    if lock is None:
        pytest.skip("no held-back set is sealed yet (the author's pool is the user's step: python -m quality split)")
    if _history_problem() is not None:
        pytest.skip(_history_problem())
    path = "quality/cases/tuning.yaml"
    patches = _git("log", "-p", "--format=commit %H", "HEAD", "--", path)
    assert patches, "the tuning half's history could not be read"
    hits = {"git log -p": split.tripwire_hits(lock, patches)}
    for commit in (_git("log", "--format=%H", "HEAD", "--", path) or "").split():
        text = _git("show", f"{commit}:{path}")
        if text is None:
            continue                                   # the file deleted in that commit
        turns = [str(t.get(f) or "") for i in split.read_items_text(text) if isinstance(i, dict)
                 for t in i.get("turns") or [] if isinstance(t, dict) for f in ("say", "purpose")]
        hits[commit[:12]] = split.tripwire_hits(lock, text) + sum(split.tripwire_hits(lock, t) for t in turns)
    assert not any(hits.values()), f"a held-back wording in a committed tuning half: {[c for c, h in hits.items() if h]}"


def test_r12_a_held_back_wording_in_an_old_tuning_half_would_be_found(tmp_path):
    """That the history test reads what it says: a made-up held-back wording in a made-up file's patch is found."""
    wording = "who wrote to me about the parcel on thursday"
    lock = {"salt": "made-up", "tripwires": split.tripwires([{"turns": [{"say": wording}]}], "made-up")}
    patch = f"commit 0\n--- a/quality/cases/tuning.yaml\n+++ b/quality/cases/tuning.yaml\n+  - say: {wording.capitalize()}?\n"
    assert split.tripwire_hits(lock, patch) >= 1
