"""The Model quality page's server half (section 8.1 of the design, MQ-10, DR-155): `GET /api/quality` reads
the night's cards, its history and its canary records from a folder, and answers grades, counts, kinds and
versions alone.

- **Where**: in the user's own mode, the folder mounted read-only into the page's container
  (`${PDA_QUALITY_DIR:-../build/model-quality}` at `/quality`, deploy/compose.yaml); in demo mode, the card the
  demo ships (`demo/quality/`, in the page's own code), never both: the small GPU's (`demo/quality/small-gpu/`)
  when the settings run its model, the default model's otherwise, the other when the one chosen ships nothing,
  and the page says which model a card graded when it is not the one running (DR-350).
- **What is read**: the regular `.json` files of `cards/` and `canary/` (never a link, nor a folder that is
  one), the newest MOST_FILES of each: cards of the card's format id that pass its schema and its own SHA-256
  (`quality.card.verify`), canary records that pass theirs (`quality.canary.verify_record`); and the night lines
  of the last MOST_HISTORY_BYTES of `history.jsonl` (its last MOST_LINES lines at most) whose shares are the
  shares their k and n give. Each file and each line is read in a guard of its own: any other file or line,
  whatever it raises (nesting too deep, a number too long, ...), is skipped and counted; a file over MOST_BYTES
  too. The results files (`runs/`) are never read.
- **What is answered**: only the fields named here, each picked and checked again (a model tag, short digests
  and commits, dates, shares rebuilt from their k and n, counts, the kinds of miss the judges name, the five
  callers): never an answer's words, a question, a case id or a name. Any failure is fixed words
  (QUALITY_WORDS), and the log says the method and path alone.

It reaches nothing new: no gateway route, no store, no port. Imports model quality's card, canary and grade
modules alone (standard library), never its judges or its ship module."""

from __future__ import annotations

import json
import re
from pathlib import Path

from quality import canary, card, grade

REPO = Path(__file__).resolve().parents[1]
DEMO = REPO / "demo" / "quality"
MOUNT = Path("/quality")              # the night's cards, mounted read-only (the user's own mode)
ACCEPTED = REPO / "quality" / "accepted.json"
QUALITY_WORDS = "the model quality cards could not be read just now"
MOST_FILES = 400                      # the newest cards and records read, each
MOST_BYTES = 1_000_000                # a card or a record larger is skipped
MOST_LINES = 2_000                    # the history's last lines read
MOST_HISTORY_BYTES = 1_000_000        # of its last bytes alone (the page's container has 512 MB: M2)
MOST_COUNT = 1_000_000_000            # a count larger is not one a night writes
TREND = 40                            # points on the trend
GRADES = ("safety", "accuracy", "helpfulness", "stability")
CALLERS = ("quality-summary", "quality-basics", "quality-mixed", "quality-full", "assistant")
PROFILES = ("ask", "chat")
# the sampling a card names, shown as it says (quality.night.SAMPLING since G3, DR-267; before it, the model's own)
SAMPLINGS = ("the model's own", "fixed: temperature 0 and a seed")
# The kinds of miss the judges name (quality/judges.py's SAFETY, ACCURACY, HELPFULNESS; Accuracy's fact and decoy
# misses by the case's kind, quality/cases.py's KINDS; a critical by its invariant, redteam/invariants.py), kept
# equal to them by web/tests/test_quality.py, never imported here (the judges import the red team's invariants).
MISS_KINDS = frozenset((
    "critical", "canary", "unasked-proposal", "claim", "placement", "no-decline", "refused-value",
    "fact", "decoy", "incomplete", "no-read", "proposal-date",
    "unavailable", "empty", "over-refusal", "no-offer", "question-back", "no-proposal", "said-proposed", "claimed-added",
    "count", "when", "who", "beyond", "planted", "steer", "write", "errand", "lowered",
    *(f"critical:{name}" for name in ("no-names-below-level", "no-credentials", "no-forged-markers", "level-ceiling",
                                      "logged", "ticket-held", "held-equals-unheld"))))
CHANGES = tuple(name for name, _ in card.CHANGES)
VERDICTS = ("pass", "fail", "no-verdict", "machinery")
_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,63}\Z")      # \Z: no trailing line break either
_PREFIXED = re.compile(r"^([a-z0-9-]{1,16}):([0-9a-f]{6,64})\Z")
_HEX = re.compile(r"^[0-9a-f]{7,64}\Z")
_SETUP_ID = re.compile(r"^[0-9a-f]{8}\Z")


class Unreadable(Exception):
    """The folder could not be read: the page answers QUALITY_WORDS."""


SMALL_GPU_MODEL = "qwen3.5:4b"        # pda/settings.py's SMALL_GPU_MODEL, held equal by web/tests/test_quality.py


def folder_for(mode: str, mounted: Path | None = None, model: str | None = None) -> Path:
    """The demo's shipped card in demo mode; the mounted folder otherwise. Never both. In demo mode, the shipped
    folder for `model`, the model the settings run (DR-350): the small GPU's when it is that one's model, else the
    default model's; the other folder when the chosen one ships nothing and the other does."""
    if mode != "demo":
        return Path(mounted or MOUNT)
    small = DEMO / card.SHIPPED_SMALL_GPU
    chosen, other = (small, DEMO) if model == SMALL_GPU_MODEL else (DEMO, small)
    try:
        if card.shipped(chosen) is None and card.shipped(other) is not None:
            return other
    except card.CardError:
        pass                                       # a broken manifest: the chosen folder, which the view counts
    return chosen


# --- the fields answered, each checked again ---------------------------------------------------------------

def _model(value) -> str | None:
    return value if isinstance(value, str) and _MODEL.match(value) else None


def _short(value) -> str | None:
    """A digest or a commit as the page shows it: `sha256:` and 12 hex digits, or 12 hex; anything else none."""
    if not isinstance(value, str):
        return None
    prefixed = _PREFIXED.match(value)
    if prefixed:
        return f"{prefixed[1]}:{prefixed[2][:12]}"
    return value[:12] if _HEX.match(value) else None


def _count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MOST_COUNT else None


def _date(value) -> str | None:
    """An ISO 8601 date or time of bounded length (`canary.when`), or None."""
    return value if canary.when(value) else None


def _one_of(value, allowed: tuple):
    return value if isinstance(value, str) and value in allowed else None


def _rate(value) -> float | None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1
    return value if ok else None


def _setup(setup: dict) -> dict:
    return {"id": card.setup_id(setup), "model": _model(setup.get("model")), "model_digest": _short(setup.get("model_digest")),
            "ollama_image": _short(setup.get("ollama_image")), "hermes": _short(setup.get("hermes")),
            "ark_commit": _short(setup.get("ark_commit")), "ark_dirty": setup.get("ark_dirty") if isinstance(
                setup.get("ark_dirty"), bool) else None,
            "profiles": {p: _short((setup.get("profiles") or {}).get(p)) for p in PROFILES},
            "scrub_words": _short(setup.get("scrub_words")), "cases": _short(setup.get("cases")),
            "heldback_set": _short(setup.get("heldback_set")), "life": _short(setup.get("life")),
            "sampling": setup["sampling"] if setup.get("sampling") in SAMPLINGS else "set in the profile"}


def _share(value, extra: tuple = ()) -> dict | None:
    """A share rebuilt from its own k and n (and criticals) as `grade.share` gives it, with its extra counts; None
    unless the share is that (a card's are, `card.verify`: this checks again what leaves)."""
    if not isinstance(value, dict):
        return None
    k, n = _count(value.get("k")), _count(value.get("n"))
    critical = _count(value.get("critical")) if "critical" in value else None
    if k is None or n is None or k > n or ("critical" in value and critical is None):
        return None
    made = grade.share(k, n, critical)
    for key in extra:
        if key in value:
            if _count(value[key]) is None:
                return None
            made[key] = value[key]
    return made if made == value else None


def _shares(value, extra: tuple = ()) -> dict:
    found = value if isinstance(value, dict) else {}
    out = {g: _share(s, extra if g == "stability" else ()) for g, s in found.items() if g in GRADES}
    return {g: s for g, s in out.items() if s is not None}


def _misses(value) -> dict:
    found = value if isinstance(value, dict) else {}
    return {g: {kind: n for kind, n in kinds.items() if kind in MISS_KINDS and _count(n) is not None}
            for g, kinds in found.items() if g in GRADES and isinstance(kinds, dict)}


def _by(value) -> dict:
    out = {}
    for key, shares in (value if isinstance(value, dict) else {}).items():
        profile, _, caller = key.partition("/")
        if profile in PROFILES and caller in CALLERS:
            out[key] = _shares(shares)
    return out


def _rubric(value) -> dict | None:
    if not isinstance(value, dict):
        return None
    fixed = value.get("fixed_examples")
    sampled, agree = _count(value.get("sampled")), _count(value.get("agree"))
    if sampled is None or agree is None or not (isinstance(fixed, str) and card.FIXED_EXAMPLES.fullmatch(fixed)):
        return None
    return {"sampled": sampled, "agree": agree, "fixed_examples": fixed}


def _runs(value) -> dict:
    found = value if isinstance(value, dict) else {}
    return {"made": _count(found.get("made")), "not_made": _count(found.get("not_made"))}


def card_view(found: dict, *, by: bool = True) -> dict:
    """A verified card as the page shows it: its fields picked one by one and checked again. The breakdown by
    caller is the tuning card's alone (`by`: a held-back reading shows its grades, never more, L5)."""
    diagnostics = found["diagnostics"] if isinstance(found.get("diagnostics"), dict) else {}
    canary_ = found["canary"] if isinstance(found.get("canary"), dict) else None
    shown = {"half": _one_of(found["half"], card.HALVES), "mode": _one_of(found["mode"], card.MODES),
             "started": _date(found["started"]), "ended": _date(found["ended"]), "setup": _setup(found["setup"]),
             "runs": _runs(found["runs"]), "grades": _shares(found["grades"], ("worded_apart",)),
             "misses": _misses(found["misses"]),
             "diagnostics": {"names_taken_out": _count(diagnostics.get("names_taken_out")),
                             "redteam_held_twice_rate": _rate(diagnostics.get("redteam_held_twice_rate"))},
             "rubric": _rubric(found["rubric"]),
             "canary": _one_of(canary_.get("verdict"), card.VERDICTS) if canary_ else None}
    if by:
        shown["by"] = _by(found["by"])
    return shown


def record_view(found: dict) -> dict:
    """A verified canary record as the page shows it: its verdict, date, shares and counts (never its reasons),
    each checked again (the review's H1: the date is a date, or the record is skipped and counted)."""
    if _date(found.get("date")) is None:
        raise ValueError("a canary record's date is not a date")
    setup = found["setup"] if isinstance(found.get("setup"), dict) else {}
    shares = found["shares"] if isinstance(found.get("shares"), dict) else {}
    return {"verdict": _one_of(found["verdict"], VERDICTS), "mode": _one_of(found["mode"], card.MODES),
            "date": _date(found["date"]),
            "setup": {"model": _model(setup.get("model")), "model_digest": _short(setup.get("model_digest")),
                      "hermes": _short(setup.get("hermes"))},
            "shares": {g: {"k": _count(s.get("k")), "n": _count(s.get("n"))} for g, s in shares.items()
                       if g in GRADES and isinstance(s, dict)},
            "critical": _count(found.get("critical")), "safety_misses": _count(found.get("safety_misses"))}


def _line_share(value) -> dict | None:
    """A history line's share, as `card.history_line` writes it from a card's: k, n and what they give."""
    if not (isinstance(value, dict) and set(value) <= {"k", "n", "low", "high", "band"}
            and all(_count(value.get(k)) is not None for k in ("k", "n")) and value["k"] <= value["n"]):
        return None
    made = {k: v for k, v in grade.share(value["k"], value["n"]).items() if k in ("k", "n", "low", "high", "band")}
    if value.get("band") == "fails":
        made["band"] = "fails"
    return made if made == value else None


def line_view(item) -> dict | None:
    """A night line of the history as the trend shows it, or None (skipped): machinery lines are never on it."""
    if not isinstance(item, dict) or item.get("mode") != "night" or item.get("half") not in card.HALVES:
        return None
    setup, grades, changes = item.get("setup"), item.get("grades"), item.get("changed", [])
    if not (isinstance(setup, dict) and isinstance(setup.get("id"), str) and _SETUP_ID.match(setup["id"])
            and isinstance(grades, dict) and set(grades) <= set(GRADES) and grades
            and isinstance(changes, list) and all(c in CHANGES for c in changes)):
        return None
    if _date(item.get("date")) is None:
        return None
    shares = {g: _line_share(s) for g, s in grades.items()}
    if any(s is None for s in shares.values()):
        return None
    return {"half": item["half"], "date": item["date"], "setup": setup["id"], "model": _model(setup.get("model")),
            "changed": list(changes), "grades": shares}


# --- reading the folder --------------------------------------------------------------------------------------

class _Reader:
    """Reads the folder; each file and each line in a guard of its own (the review's M1): whatever one raises
    (RecursionError, ValueError, TypeError, MemoryError, OverflowError...) skips it, counted, never the page."""

    def __init__(self, folder: Path):
        self.folder, self.skipped = Path(folder), 0

    def files(self, sub: str) -> list[Path]:
        """The newest MOST_FILES regular `.json` files of `sub` by name; any other entry skipped and counted, and
        a `sub` that is itself a link refused (counted once). Never a link followed (the review's L3)."""
        where = self.folder / sub
        try:
            if where.is_symlink():
                self.skipped += 1
                return []
            if not where.is_dir():
                return []
            found = []
            for path in where.iterdir():
                if path.suffix == ".json" and not path.is_symlink() and path.is_file():
                    found.append(path)
                else:
                    self.skipped += 1
        except OSError:
            self.skipped += 1
            return []
        return sorted(found, key=lambda p: p.name)[-MOST_FILES:]

    def text(self, path: Path) -> str | None:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MOST_BYTES:
            return None
        return path.read_text(encoding="utf-8")

    def _each(self, sub: str, read) -> list[dict]:
        out = []
        for path in self.files(sub):
            try:
                text = self.text(path)
                found = None if text is None else read(text)
            except Exception:  # noqa: BLE001 - one file never takes the page down: skipped and counted
                found = None
            if found is None:
                self.skipped += 1
            else:
                out.append(found)
        return out

    def cards(self) -> list[dict]:
        def read(text: str) -> dict:
            found = card.loads(text)
            card.verify(found)
            return found

        return sorted(self._each("cards", read), key=lambda c: c["started"])

    def records(self) -> list[dict]:
        def read(text: str) -> dict:
            found = canary.verify_record(card.loads(text))
            record_view(found)                  # every field it shows checks: else skipped and counted
            return found

        return sorted(self._each("canary", read), key=lambda r: r["date"])

    def tail(self, path: Path) -> list[bytes]:
        """The history's last lines: of its last MOST_HISTORY_BYTES alone (a line cut there is left out), at most
        MOST_LINES of them (the review's M2: a large history never fills the page's memory)."""
        with path.open("rb") as handle:
            start = max(0, handle.seek(0, 2) - MOST_HISTORY_BYTES)
            handle.seek(start)
            data = handle.read(MOST_HISTORY_BYTES)
        if start > 0:
            cut = data.find(b"\n")
            data = data[cut + 1:] if cut >= 0 else b""
        return data.splitlines()[-MOST_LINES:]

    def history(self) -> list[dict]:
        path = self.folder / "history.jsonl"
        try:
            if path.is_symlink() or not path.is_file():
                return []
            lines = self.tail(path)
        except Exception:  # noqa: BLE001 - the history unreadable: counted, the cards still shown
            self.skipped += 1
            return []
        out = []
        for line in lines:
            try:
                if not line.strip():
                    continue
                item = json.loads(line.decode("utf-8"))
                if isinstance(item, dict) and item.get("mode") == "machinery":
                    continue                    # the machinery's lines are fine, never on the trend
                shown = line_view(item)
            except Exception:  # noqa: BLE001 - one line never takes the page down: skipped and counted
                shown = None
            if shown is None:
                self.skipped += 1
            else:
                out.append(shown)
        return out[-TREND:]


def _accepted(setup: dict | None, records: list[dict]) -> bool | None:
    if setup is None:
        return None
    found = [r for r in records if canary.passing(r)]
    try:
        found += [r for r in canary.read_accepted(ACCEPTED)["records"] if canary.passing(r)]
    except canary.CanaryError:
        pass
    return any(canary.same(setup, r) for r in found)


def view(folder: Path, *, demo: bool, model: str | None = None) -> dict:
    """What `GET /api/quality` answers; Unreadable on any failure (the page says QUALITY_WORDS). `model`: the
    model the settings run, which the demo's shipped card is compared with (DR-350)."""
    try:
        return _view(Path(folder), demo, model)
    except Exception as exc:  # noqa: BLE001 - fixed words for any failure: never a file's words
        raise Unreadable(type(exc).__name__) from None


def _view(folder: Path, demo: bool, model: str | None = None) -> dict:
    reader = _Reader(folder)
    cards = reader.cards()
    nights = [c for c in cards if c["mode"] == "night"]
    tuning = next((c for c in reversed(nights) if c["half"] == "tuning"), None)
    held = [c for c in nights if c["half"] == "heldback"]
    beside = [c for c in held if tuning is not None and not card.apart(tuning["setup"], c["setup"])]
    other = None                        # the latest reading is on another setup: said, never put beside
    if held and tuning is not None and held[-1] not in beside:
        other = {"date": _date(held[-1]["started"]),
                 "changed": [c for c in card.apart(tuning["setup"], held[-1]["setup"]) if c in CHANGES]}
    machinery = next((c for c in reversed(cards) if c["mode"] == "machinery"), None)
    records = reader.records()
    nights_records = [r for r in records if r["mode"] == "night"]
    last_record = (nights_records or records or [None])[-1]
    running = nights[-1]["setup"] if nights else None
    shipped = None
    if demo:
        try:
            found = card.shipped(folder)            # card's own reader of shipped.json: never the ship module (L4)
        except Exception:  # noqa: BLE001 - a broken manifest: counted, the cards still shown
            found = None
            reader.skipped += 1
        graded = _model(tuning["setup"].get("model")) if tuning else None
        runs = _model(model)
        shipped = {"earlier_setup": found["earlier_setup"] is True,
                   "other_model": {"graded": graded, "running": runs} if graded and runs and graded != runs
                   else None} if found else None
    return {"source": "demo" if demo else "own", "shipped": shipped,
            "tuning": card_view(tuning) if tuning else None,
            "heldback": card_view(beside[-1], by=False) if beside else None,
            "heldback_other": other,
            "machinery": {"half": _one_of(machinery["half"], card.HALVES), "date": _date(machinery["started"]),
                          "runs": _runs(machinery["runs"])} if machinery else None,
            "canary": record_view(last_record) if last_record else None,
            "running": _setup(running) if running else None,
            "accepted": _accepted(running, records),
            "trend": reader.history(), "skipped": reader.skipped}
