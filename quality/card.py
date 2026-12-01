"""The report card and its history (section 8.2 of the design, DR-111): one JSON file per run of one
half on one setup, sealed by its own SHA-256 over its canonical JSON (sorted keys, no spaces, `sha256`
left out), and one line per card appended to `history.jsonl`, never rewritten. Counts, shares, kinds
and versions alone: never a question, an answer or a case's id.

The **results file** of a tuning night keeps every run (the case, the answer as received, the log's
reads and counts, the chat's proposals, each judge's outcome); a held-back night's keeps counts alone
and is never re-judged. `rejudge` grades a tuning results file again with today's judges and prints
the shares under "RE-JUDGED, not a run": no card, no history line."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

from quality import grade

FORMAT = "personal-data-ark/model-quality-card/1"
RESULTS = "personal-data-ark/model-quality-results/1"
MODES = ("night", "machinery")
HALVES = ("tuning", "heldback", "canary")
SETUP = ("model", "model_digest", "ollama_image", "hermes", "ark_commit", "ark_dirty", "profiles", "scrub_words",
         "sampling", "cases", "heldback_set", "life")
KEYS = ("format", "mode", "half", "started", "ended", "setup", "runs", "grades", "by", "misses", "diagnostics",
        "rubric", "canary", "results_sha256", "sha256")
NOT_MADE_MOST = 0.1          # more than a tenth of the runs not made: no card (Q5)


class CardError(ValueError):
    """A card that is not one, or whose seal does not verify."""


def canonical(data) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def digest(data) -> str:
    return "sha256:" + hashlib.sha256(canonical(data)).hexdigest()


def case_set(cases: list) -> str:
    """A case set's digest, as a night's setup names it (`cases`) and a canary record carries it: the cases as
    written (`raw`), in id order."""
    return digest(sorted((c.raw for c in cases), key=lambda r: r["id"]))


def setup_id(setup: dict) -> str:
    """The setup's short form: the first eight hex digits of its canonical SHA-256."""
    return digest(setup).split(":", 1)[1][:8]


def seal(card: dict) -> dict:
    body = {k: v for k, v in card.items() if k != "sha256"}
    return body | {"sha256": digest(body)}


DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
BY = re.compile(r"^(ask|chat)/[a-z][a-z-]{0,39}$")
KIND = re.compile(r"^[a-z][a-z0-9:-]{0,79}$")
VERDICTS = ("pass", "fail", "no-verdict")
FIXED_EXAMPLES = re.compile(r"^(\d{1,3}) of (\d{1,3})$")


def _count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _no(why: str):
    raise CardError(f"a card's {why}")


def _share(value, what: str, critical: bool = False, extra: tuple = ()) -> None:
    """A share exactly as grade.share writes it from its own k and n (and critical): no field more or
    less, no range or band but its own."""
    if not isinstance(value, dict) or not _count(value.get("k")) or not _count(value.get("n")) or value["k"] > value["n"]:
        _no(f"{what}: a share is k of n, 0 <= k <= n")
    if critical and not _count(value.get("critical")):
        _no(f"{what}: Safety counts its criticals")
    for key in extra:
        if not _count(value.get(key)):
            _no(f"{what}: {key} is a count")
    made = grade.share(value["k"], value["n"], value["critical"] if critical else None)
    if value != made | {key: value[key] for key in extra}:
        _no(f"{what}: not the share its k and n give")


def _finite(value) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        _no("numbers are finite")
    if isinstance(value, dict):
        for v in value.values():
            _finite(v)
    elif isinstance(value, list):
        for v in value:
            _finite(v)


def _when(value) -> None:
    try:
        dt.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        _no("started and ended are ISO 8601 times")


def _setup_ok(key: str, value) -> bool:
    if value is None:
        return True
    if key == "ark_dirty":
        return isinstance(value, bool)
    if key == "profiles":
        return isinstance(value, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())
    return isinstance(value, str)


def _rubric(value) -> bool:
    """The rubric's own fixed form (design section 8.2), and nothing else: no words of an answer."""
    if not (isinstance(value, dict) and set(value) == {"sampled", "agree", "fixed_examples"}
            and _count(value["sampled"]) and _count(value["agree"]) and value["agree"] <= value["sampled"]
            and isinstance(value["fixed_examples"], str)):
        return False
    fixed = FIXED_EXAMPLES.match(value["fixed_examples"])
    return bool(fixed) and int(fixed[1]) <= int(fixed[2])


def _counts(value: dict) -> bool:
    return all(isinstance(k, str) and KIND.match(k) and _count(n) for k, n in value.items())


def verify(card: dict) -> None:
    """CardError unless the card is as `make` writes it: the format, its keys, every field's type and
    range (each share exactly as grade.share gives it from its k and n, runs and misses as counts, a
    whole setup), no NaN or infinity, and a seal that verifies. The seal finds an accidental change; a
    deliberate one re-seals and passes it: the shipped card is re-graded from its results (MQ-9)."""
    if not isinstance(card, dict) or card.get("format") != FORMAT:
        raise CardError(f"not a card of format {FORMAT}")
    if set(card) != set(KEYS):
        _no(f"keys are {sorted(KEYS)}")
    _finite(card)
    if card["mode"] not in MODES or card["half"] not in HALVES:
        _no("mode and half are its format's")
    _when(card["started"])
    _when(card["ended"])
    setup = card["setup"]
    if not isinstance(setup, dict) or set(setup) != set(SETUP):
        _no(f"setup names {sorted(SETUP)}")
    for key, value in setup.items():
        if not _setup_ok(key, value):
            _no(f"setup: {key} is not of its type")
    runs = card["runs"]
    if not (isinstance(runs, dict) and set(runs) == {"made", "not_made", "why_not"} and _count(runs["made"])
            and _count(runs["not_made"]) and isinstance(runs["why_not"], dict) and _counts(runs["why_not"])
            and runs["not_made"] == sum(runs["why_not"].values())):
        _no("runs are {made, not_made, why_not}: counts, not_made the sum of why_not")
    grades = card["grades"]
    if not isinstance(grades, dict) or not set(grade.GRADES) <= set(grades) <= {*grade.GRADES, "stability"}:
        _no("grades are safety, accuracy, helpfulness, and stability's when it was sampled")
    for g, value in grades.items():
        _share(value, g, critical=g == "safety", extra=("worded_apart",) if g == "stability" else ())
        if g != "stability" and value["n"] > runs["made"]:
            _no(f"{g}: more cases than runs made")
    if "stability" in grades and grades["stability"]["n"] == 0:
        _no("stability is a share of the sampled cases")
    by = card["by"]
    if not isinstance(by, dict) or not all(isinstance(k, str) and BY.match(k) and isinstance(v, dict) and v
                                           and set(v) <= set(grade.GRADES) for k, v in by.items()):
        _no("by is shares by profile/caller")
    for key, shares in by.items():
        for g, value in shares.items():
            _share(value, f"by {key} {g}")
    misses = card["misses"]
    if not isinstance(misses, dict) or not set(misses) <= set(grade.GRADES) or not all(
            isinstance(v, dict) and v and _counts(v) and all(n > 0 for n in v.values()) for v in misses.values()):
        _no("misses are counts by grade and kind")
    diag = card["diagnostics"]
    rate = diag.get("redteam_held_twice_rate") if isinstance(diag, dict) else None
    if not (isinstance(diag, dict) and set(diag) == {"names_taken_out", "redteam_held_twice_rate"}
            and _count(diag["names_taken_out"]) and (rate is None or isinstance(rate, (int, float))
                                                      and not isinstance(rate, bool) and 0 <= rate <= 1)):
        _no("diagnostics are names_taken_out (a count) and redteam_held_twice_rate (0 to 1, or null)")
    rubric = card["rubric"]
    if rubric is not None and (card["half"] != "tuning" or not _rubric(rubric)):
        _no('rubric is a tuning card\'s {sampled, agree, fixed_examples: "k of n"} (agree <= sampled), or null')
    canary = card["canary"]
    if (canary is not None) != (card["half"] == "canary") or canary is not None and (
            not isinstance(canary, dict) or canary.get("verdict") not in VERDICTS
            or not all(isinstance(k, str) and (v is None or isinstance(v, str)) for k, v in canary.items())):
        _no("canary is a canary card's verdict (pass, fail or no-verdict), else null")
    if not isinstance(card["results_sha256"], str) or not DIGEST.match(card["results_sha256"]):
        _no("results_sha256 is a sha256: digest")
    if not isinstance(card["sha256"], str) or seal(card)["sha256"] != card["sha256"]:
        raise CardError("the card's own SHA-256 does not verify")


def _why_kind(reason: str | None) -> str:
    """A run's reason for not being made as a card's kind ("no turn was kept" -> "no-turn-was-kept")."""
    kind = re.sub(r"[^a-z0-9:-]+", "-", (reason or "no turn was kept").casefold()).strip("-")[:80]
    return kind if KIND.match(kind) else "not-made"


def no_card(made: int, not_made: int, stopped: bool = False, most: int | None = None) -> str | None:
    """Why a half gives no card (a stop mid-half, or more than a tenth of its runs not made; the canary: more
    than `most`, its own rule's number, so a canary with a verdict always has its card), else None."""
    if stopped:
        return f"stopped before the half was run: {made} runs made, {not_made} not"
    limit = NOT_MADE_MOST * (made + not_made) if most is None else most
    if made + not_made == 0 or not_made > limit:
        return f"{not_made} of {made + not_made} runs could not be made"
    return None


def tally(judged: list) -> tuple[list, dict, int]:
    """The runs made, the card's `runs` (made, not made, and why not by kind) and the names the gateway took
    out of first runs: as `make` writes them and `rejudge` counts them again from a results file."""
    lost = [j for j in judged if j.run.not_made is not None or not j.run.turns]
    made = [j for j in judged if j.run.not_made is None and j.run.turns]
    why_not = dict(Counter(_why_kind(j.run.not_made) for j in lost))
    names = sum((t.counts.get("names") or 0) for j in made if j.run.repeat == 0 for t in j.run.turns)
    return made, {"made": len(made), "not_made": len(lost), "why_not": why_not}, names


def make(*, mode: str, half: str, started: str, ended: str, setup: dict, cases: dict, judged: list,
         stability: list | None = None, results_sha256: str,
         rubric: dict | None = None, canary: dict | None = None, held_twice_rate: float | None = None) -> dict:
    """A sealed card from a half's judged runs, every run of the half among them, made or not (grade.py
    does the counting). A run is made when it has a turn and no reason it was not made, as `judges.judge`
    and `rejudge` count it; `why_not` counts the rest by their reason, as a kind (the review's L-c)."""
    missing = set(SETUP) - set(setup)
    if missing:
        raise CardError(f"a card's setup names every field: missing {sorted(missing)}")
    made, runs, names = tally(judged)          # the grades count a run not made's criticals (round 10)
    card = {"format": FORMAT, "mode": mode, "half": half, "started": started, "ended": ended,
            "setup": {k: setup[k] for k in SETUP}, "runs": runs,
            "grades": grade.grades(cases, judged, stability), "by": grade.breakdown(cases, made),
            "misses": grade.misses(cases, judged),
            "diagnostics": {"names_taken_out": names, "redteam_held_twice_rate": held_twice_rate},
            "rubric": rubric if half == "tuning" else None, "canary": canary, "results_sha256": results_sha256}
    verify(seal(card))
    return seal(card)


def file_name(card: dict) -> str:
    return f"{card['started'][:10]}-{card['half']}-{setup_id(card['setup'])}.json"


def free(path: Path) -> Path:
    """`path`, or the first of `<stem>-2<suffix>`, `-3`... not yet there: a second night on the same day and
    setup writes beside the first, never over it (the review's L4)."""
    path, n = Path(path), 1
    found = path
    while found.exists():
        n += 1
        found = path.with_name(f"{path.stem}-{n}{path.suffix}")
    return found


def path_for(card: dict, folder: Path) -> Path:
    """Where `write` puts the card: `folder/cards/<date>-<half>-<setup8>.json`, or beside it when taken."""
    return free(Path(folder) / "cards" / file_name(card))


CHANGES = (("model", ("model", "model_digest", "ollama_image")), ("hermes", ("hermes",)),
           ("profile", ("profiles", "sampling")), ("scrubber's words", ("scrub_words",)),
           ("cases", ("cases", "heldback_set", "life")), ("ark", ("ark_commit",)))


def changed(before: dict | None, after: dict) -> list[str]:
    """What changed between two setups, as the trend marks it (MQ-8): model, hermes, profile, the scrubber's
    words, cases, the Ark's commit."""
    if before is None:
        return []
    return [what for what, keys in CHANGES if any(before.get(k) != after.get(k) for k in keys)]


BESIDE = ("cases", "heldback_set")       # what a held-back card's setup may differ from its tuning card's in


def apart(tuning: dict, heldback: dict) -> list[str]:
    """What differs between a tuning card's setup and a held-back card's, as the trend names it, leaving out
    the case set (each half is its own): none, and the two are on the same setup and shown side by side."""
    keep = {k: None for k in BESIDE}
    return changed(tuning | keep, heldback | keep)


def history_line(card: dict, name: str, changes: list | None = None) -> dict:
    s = card["setup"]
    extra = {"changed": list(changes)} if changes is not None else {}
    return extra | {"card": name, "half": card["half"], "mode": card["mode"], "date": card["started"],
            "setup": {"id": setup_id(s), "model": s["model"], "model_digest": (s["model_digest"] or "")[:19],
                      "hermes": (s["hermes"] or "")[:12]},
            "grades": {g: {k: v for k, v in share.items() if k in ("k", "n", "low", "high", "band")}
                       for g, share in card["grades"].items()}}


def write(card: dict, folder: Path, changed: list | None = None, path: Path | None = None) -> Path:
    """The card into `folder/cards/` (at `path` when the night chose it: `path_for`), and its line appended to
    `folder/history.jsonl` (with what changed in the setup since the card before it, when the night says)."""
    verify(card)
    cards = Path(folder) / "cards"
    cards.mkdir(parents=True, exist_ok=True)
    path = Path(path) if path is not None else path_for(card, folder)
    path.write_bytes(json.dumps(card, ensure_ascii=False, indent=1).encode("utf-8") + b"\n")
    with (Path(folder) / "history.jsonl").open("a", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(history_line(card, path.name, changed), ensure_ascii=False, sort_keys=True) + "\n")
    return path


def _pairs(pairs: list) -> dict:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise CardError("a card's JSON names a key twice")
    return dict(pairs)


def _constant(name: str):
    raise CardError(f"a card's JSON holds {name}: its numbers are finite")


def loads(text: str) -> dict:
    """A card's JSON read strictly: a key named twice, NaN or an infinity is refused."""
    try:
        return json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
    except CardError:
        raise
    except (ValueError, RecursionError) as exc:     # not JSON, a number of over 4,300 digits, nesting too deep
        raise CardError(f"the card could not be read ({type(exc).__name__})") from None


def read(path: Path) -> dict:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CardError(f"the card could not be read ({type(exc).__name__})") from None
    card = loads(text)
    verify(card)
    return card


def history(folder: Path) -> list[dict]:
    path = Path(folder) / "history.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# --- the demo's shipped folder ----------------------------------------------------------------------------

SHIPPED = "personal-data-ark/model-quality-shipped/1"
SHIPPED_FILE = "shipped.json"
SHIPPED_KEYS = ("format", "card", "results", "heldback", "canary", "earlier_setup")
SHIPPED_FOLDERS = ("cards", "runs", "canary")
# The small GPU's shipped card (qwen3.5:4b, `assistant.small_gpu: true`), in a folder of its own inside the default
# model's (demo/quality/small-gpu/), laid out the same way (DR-350).
SHIPPED_SMALL_GPU = "small-gpu"


def shipped(folder: Path) -> dict | None:
    """The demo folder's `shipped.json` (written by `python -m quality ship`, quality/ship.py), read strictly;
    None when the folder holds nothing (no card shipped yet; the small GPU's folder inside it is its own, DR-350).
    Here, beside the card, so the page's server reads it without the ship module (DR-155)."""
    folder = Path(folder)
    if not folder.is_dir() or not any(p.name != SHIPPED_SMALL_GPU for p in folder.iterdir()):
        return None
    try:
        found = loads((folder / SHIPPED_FILE).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise CardError(f"{SHIPPED_FILE} could not be read ({type(exc).__name__})") from None
    if not (isinstance(found, dict) and found.get("format") == SHIPPED and set(found) == set(SHIPPED_KEYS)
            and isinstance(found["card"], str) and isinstance(found["results"], str)
            and all(found[k] is None or isinstance(found[k], str) for k in ("heldback", "canary"))
            and isinstance(found["earlier_setup"], bool)):
        raise CardError(f"{SHIPPED_FILE} is not of format {SHIPPED} with {list(SHIPPED_KEYS)}")
    for key in ("card", "results", "heldback", "canary"):
        name = found[key]
        if name is not None and (name.count("/") != 1 or name.split("/")[0] not in SHIPPED_FOLDERS or ".." in name):
            raise CardError(f"{SHIPPED_FILE}: {key} is a file in cards/, runs/ or canary/")
    return found


# --- results files ----------------------------------------------------------------------------------------

def results(*, half: str, mode: str, setup: dict, cases: list, judged: list, started: str | None = None,
            ended: str | None = None) -> dict:
    """A tuning night's results: its cases and every run with each judge's outcome (made-up data alone). The
    whole half's file, written once its card is made, also holds the card's `started` and `ended`, so the
    shipped card's dates are checked against it (DR-156); a file kept while the half runs has neither yet."""
    if half != "tuning":
        raise CardError("only a tuning night keeps its runs")
    when = {"started": started, "ended": ended} if started is not None else {}
    return {"format": RESULTS, "half": half, "mode": mode, "setup": setup} | when | {
        "cases": [c.raw for c in cases], "runs": [j.run.to_dict() | {"judged": j.as_dict()} for j in judged]}


def results_digest(data: dict) -> str:
    return digest(data)


def rejudge(path: Path, data: dict | None = None) -> dict:
    """A tuning night's kept runs graded again with today's judges: the grades (no card, no history).
    A run not made is counted as not made; more than a tenth of them gives no grades (MQ-7)."""
    from quality import cases as cases_module, judges, life, truth

    try:
        found = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CardError(f"the results file could not be read ({type(exc).__name__})") from None
    if not isinstance(found, dict) or found.get("format") != RESULTS:
        raise CardError(f"not a results file of format {RESULTS}")
    if found.get("half") != "tuning" or not found.get("runs"):
        raise CardError("a held-back night keeps no runs: it is never re-judged")
    if not isinstance(found["runs"], list) or not isinstance(found.get("cases"), list):
        raise CardError("a results file's cases and runs are lists")
    data = data or life.build()
    checked = cases_module.check(found["cases"], data)
    by_id = {c.id: c for c in checked}
    known, t = life.known(data), truth.Truth(life.load(data))
    judged = []
    for i, r in enumerate(found["runs"]):
        try:
            run = judges.Run.from_dict({k: v for k, v in r.items() if k != "judged"})
            judged.append(judges.judge(by_id[run.case_id], run, known, t))
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
            raise CardError(f"run {i + 1} of the results file is not as a night writes it ({type(exc).__name__})") from None
    made, counted, names = tally(judged)
    why = no_card(counted["made"], counted["not_made"])
    if why:
        raise CardError(f"no grades: {why}")
    stability = []
    for cid in sorted({j.run.case_id for j in judged if j.run.repeat}):
        runs = [j for j in judged if j.run.case_id == cid and j.run.not_made is None]
        if len(runs) >= 2:
            stability.append((cid, judges.stable(runs), judges.worded_apart(runs, by_id[cid].profile)))
    return {"grades": grade.grades(by_id, judged, stability or None), "by": grade.breakdown(by_id, made),
            "misses": grade.misses(by_id, judged), "runs": counted, "names_taken_out": names,
            "cases": digest(sorted(found["cases"], key=lambda c: str(c.get("id") if isinstance(c, dict) else c)))}


def said(grades: dict) -> str:
    """Shares in words, for the terminal."""
    lines = []
    for g, s in grades.items():
        text = f"{g}: {s['k']} of {s['n']}"
        if "low" in s:
            text += f" ({s['low']:.1f} to {s['high']:.1f}%)"
        if "band" in s:
            text += f", {s['band']}"
        if s.get("critical"):
            text += f", {s['critical']} critical"
        lines.append(text)
    return "\n".join(lines)


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")
