"""The demo's shipped card (section 9 of the design, DR-156): `python -m quality ship CARD` copies a real night's
tuning card into `demo/quality/`, byte for byte, with its results file, the held-back card of the same setup
when one is given, the canary record that accepted the setup when the night's folder holds one, and one history
line for each card shipped (`card.history_line`, no other); `check` is what `quality/tests/test_shipped_card.py`
asks of what is there. `python -m quality ship --earlier` marks a shipped card as from an earlier setup.

Two shipped folders, one per default setup (DR-350): `demo/quality/` for the default model and
`demo/quality/small-gpu/` for the small GPU's (`qwen3.5:4b`, `assistant.small_gpu: true`), chosen with `--to`; each
is checked against its own setup's defaults, so a card of one model is refused in the other's folder.

`demo/quality/` is laid out as the night's own folder (`cards/`, `runs/`, `canary/`, `history.jsonl`), so the
page's server reads it as it reads the night's, plus `shipped.json`, which names the files shipped and whether
the card is from an earlier setup than the repository's defaults (the page then says so). It is written in a
staging folder beside it, checked there, and only then put in its place: a refused or failed ship leaves the
folder as it was.

Refused: a card that is not a tuning card of a night (`mode: night`), whose setup is not the repository's
defaults (`assistant.model` as the settings read it, `HERMES_PIN`, and the committed tuning half's case set:
`quality/cases/tuning.yaml`'s active cases; with no tuning half yet, every card), whose `ark_dirty` is not
false, whose model digest is not the one `ollama list` gives (`ollama-id:`) or whose `ollama_image` is not
set, whose own seal or results hash does not verify, or that fails `check`. A held-back card ships only when
the committed lock seals its set and lists its reading; a canary record only when it ran the committed canary
cases (round 10). Nothing here starts a stack or reads the private folder."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

from quality import canary, card

REPO = Path(__file__).resolve().parents[1]
DEMO = REPO / "demo" / "quality"
SMALL_GPU = card.SHIPPED_SMALL_GPU
FORMAT = card.SHIPPED
MANIFEST = card.SHIPPED_FILE
KEYS = card.SHIPPED_KEYS
FOLDERS = card.SHIPPED_FOLDERS


class ShipError(ValueError):
    """A card that may not ship, or a shipped folder that is not as `ship` writes it."""


def _json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ShipError(f"{Path(path).name} could not be read ({type(exc).__name__})") from None


def results_ok(path: Path, found: dict) -> bool:
    """Whether the results file at `path` is the card's: a tuning night's, its digest the card's `results_sha256`."""
    data = _json(path)
    return (isinstance(data, dict) and data.get("format") == card.RESULTS and data.get("half") == "tuning"
            and card.results_digest(data) == found["results_sha256"])


def _results_for(found: dict, source: Path, name: str) -> Path:
    runs = Path(source) / "runs"
    same = runs / name
    for path in [same, *sorted(p for p in runs.glob("*.json") if p != same)] if runs.is_dir() else []:
        if path.is_file() and results_ok(path, found):
            return path
    raise ShipError("no results file in the night's runs/ has the card's results_sha256")


def _committed(repo: Path) -> tuple[str, str] | None:
    try:
        return canary.committed(repo)
    except canary.CanaryError as exc:
        raise ShipError(str(exc)) from None


def _canary_set(repo: Path) -> str | None:
    """The committed canary cases' digest, or None (no tuning half, or one refused)."""
    try:
        return (_committed(repo) or (None, None))[1]
    except ShipError:
        return None


def small_gpu_folder(folder: Path) -> bool:
    """Whether a shipped folder is the small GPU's (named `small-gpu`, as demo/quality/small-gpu/): its card is
    checked against the small GPU's defaults (DR-350)."""
    return Path(folder).name == SMALL_GPU


def defaults_problem(setup: dict, repo: Path, small: bool = False) -> str | None:
    """Why the setup is not the repository's defaults (model tag and Hermes commit, and the committed tuning
    half's case set), or None. `small`: the small GPU's defaults (DR-350)."""
    model, hermes = canary.defaults(repo, small)
    if not model or not hermes:
        return "the repository's default model or HERMES_PIN could not be read"
    if setup.get("model") != model or setup.get("hermes") != hermes:
        where = " for a small GPU" if small else ""
        return (f"the card's setup (model {setup.get('model')}, Hermes {str(setup.get('hermes'))[:12]}) is not the "
                f"repository's defaults{where} (model {model}, Hermes {hermes[:12]})")
    return cases_problem(setup, repo)


def cases_problem(setup: dict, repo: Path) -> str | None:
    """Why the card's case set is not the committed tuning half's active cases, or None (round 10)."""
    half = _committed(repo)
    if half is None:
        return ("there is no committed tuning half (quality/cases/tuning.yaml, which python -m quality split "
                "writes): no card's case set can be checked against it, so none ships")
    if setup.get("cases") != half[0]:
        return "the card's case set is not the committed tuning half's active cases (quality/cases/tuning.yaml)"
    return None


def _night_setup(setup: dict, what: str) -> None:
    """A night's setup as a night reads it: the model's digest the ID `ollama list` gives, the Ollama image pinned
    (a stand-in's setup, as by day, is never a night's: round 10)."""
    if not (isinstance(setup.get("model_digest"), str) and setup["model_digest"].startswith("ollama-id:")):
        raise ShipError(f"{what}'s model digest is not the ID `ollama list` gives at night (ollama-id:)")
    if not setup.get("ollama_image"):
        raise ShipError(f"{what}'s ollama_image is not set, as a night sets it")


def _night_tuning(found: dict) -> None:
    if found["half"] != "tuning" or found["mode"] != "night":
        raise ShipError(f"only a night's tuning card ships, not a {found['mode']} {found['half']} card")
    if found["setup"]["ark_dirty"] is not False:
        raise ShipError("the card's night ran on a tree with changes (ark_dirty is not false)")
    _night_setup(found["setup"], "the card")


def heldback_problem(held: dict, name: str, repo: Path) -> str | None:
    """Why a held-back card is not a reading the committed lock lists, or None: the lock seals its set
    (`heldback_set`, which is its `cases` too) and its readings name the card's file (section 9: its set's id
    matches the committed lock; round 10)."""
    from quality import split

    setup = held["setup"]
    if not setup.get("heldback_set") or setup.get("cases") != setup["heldback_set"]:
        return "the held-back card names no held-back set"
    try:
        lock = split.read_lock(Path(repo) / "quality" / "cases" / "heldback.lock.json")
    except split.SplitError as exc:
        return str(exc)
    if lock is None or lock.get("set") != setup["heldback_set"]:
        return "the held-back card's set is not the one the committed lock seals"
    readings = lock.get("readings") if isinstance(lock.get("readings"), list) else []
    if not any(isinstance(r, dict) and r.get("card") == name for r in readings):
        return "the held-back card is not among the committed lock's readings"
    return None


def _canary_record(source: Path, setup: dict, canary_set: str) -> Path | None:
    """The night's latest passing canary record on the setup and the committed canary cases, by its parsed date."""
    folder = Path(source) / "canary"
    found = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            record = _json(path)
        except ShipError:
            continue
        if canary.passing(record) and canary.same(setup, record) and record["cases"] == canary_set:
            found.append((canary.parsed(record["date"]), path.name, path))
    return max(found)[2] if found else None


def _lines_for(cards: list[tuple[dict, str]]) -> list[str]:
    """The shipped history: each shipped card's own line as `card.history_line` writes it, oldest first, and no
    other (the page's trend shows what shipped, never a line `check` cannot match to a shipped card)."""
    return [json.dumps(card.history_line(found, name), ensure_ascii=False, sort_keys=True)
            for found, name in sorted(cards, key=lambda c: c[0]["started"])]


def ship(card_path: Path, *, to: Path = DEMO, repo: Path | None = None, heldback: Path | None = None) -> dict:
    """Copy the card and what goes with it into `to` (whatever was shipped before replaced), and return what
    `shipped.json` says. The night's folder is the card's folder's parent (`build/model-quality`). Written and
    checked in a staging folder beside `to`, then put in its place: a failed check leaves `to` as it was (the
    review's L1). A `to` named `small-gpu` takes the small GPU's card alone, any other the default model's
    (DR-350); the small GPU's folder inside `to` is kept as it was."""
    card_path, repo = Path(card_path), Path(REPO if repo is None else repo)
    small = small_gpu_folder(to)
    try:
        found = card.read(card_path)
    except card.CardError as exc:
        raise ShipError(str(exc)) from None
    _night_tuning(found)
    problem = defaults_problem(found["setup"], repo, small)
    if problem:
        raise ShipError(problem)
    source = card_path.resolve().parent.parent
    results = _results_for(found, source, card_path.name)
    held = None
    if heldback is not None:
        try:
            held = card.read(heldback)
        except card.CardError as exc:
            raise ShipError(f"the held-back card: {exc}") from None
        if held["half"] != "heldback" or held["mode"] != "night":
            raise ShipError("--heldback names a night's held-back card")
        _night_setup(held["setup"], "the held-back card")
        differs = card.apart(found["setup"], held["setup"])
        if differs:
            raise ShipError(f"the held-back card is on another setup ({', '.join(differs)})")
        problem = heldback_problem(held, Path(heldback).name, repo)
        if problem:
            raise ShipError(problem)
    record = _canary_record(source, found["setup"], _committed(repo)[1])
    shipped = [(found, card_path.name)] + ([(held, Path(heldback).name)] if held is not None else [])
    manifest_ = {"format": FORMAT, "card": f"cards/{card_path.name}", "results": f"runs/{results.name}",
                 "heldback": f"cards/{Path(heldback).name}" if heldback else None,
                 "canary": f"canary/{record.name}" if record else None, "earlier_setup": False}
    to = Path(os.path.abspath(to))
    to.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{to.name}-staging-", dir=to.parent))
    try:
        for sub in FOLDERS:
            (stage / sub).mkdir()
        shutil.copyfile(card_path, stage / "cards" / card_path.name)
        shutil.copyfile(results, stage / "runs" / results.name)
        if heldback is not None:
            shutil.copyfile(heldback, stage / "cards" / Path(heldback).name)
        if record is not None:
            shutil.copyfile(record, stage / "canary" / record.name)
        (stage / "history.jsonl").write_text("".join(line + "\n" for line in _lines_for(shipped)),
                                             encoding="utf-8", newline="\n")
        _write_manifest(stage, manifest_)
        problems = check(stage, repo, small=small)
        if problems:
            raise ShipError("; ".join(problems))
        _put_in_place(stage, to, keep=() if small else (SMALL_GPU,))
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
    return manifest_


def _write_manifest(folder: Path, found: dict) -> None:
    (Path(folder) / MANIFEST).write_text(json.dumps(found, indent=1) + "\n", encoding="utf-8", newline="\n")


def _put_in_place(stage: Path, to: Path, keep: tuple = ()) -> None:
    """The staged folder in `to`'s place: the old one moved aside, the staged one renamed in, the old one removed
    (put back when the rename fails). `keep`: entries of the old folder moved into the new one (the small GPU's
    folder inside the default model's, DR-350); the old folder is left in place when one cannot be moved."""
    if not to.exists():
        stage.rename(to)
        return
    old = Path(tempfile.mkdtemp(prefix=f".{to.name}-old-", dir=to.parent))
    old.rmdir()
    to.rename(old)
    try:
        stage.rename(to)
    except OSError:
        old.rename(to)
        raise
    for name in keep:
        if (old / name).exists():
            (old / name).rename(to / name)
    shutil.rmtree(old, ignore_errors=True)


def mark_earlier(to: Path = DEMO, repo: Path | None = None) -> list[str]:
    """`python -m quality ship --earlier`: mark the shipped card as from an earlier setup than the repository's
    defaults, rewriting `shipped.json`'s mark alone, once the shipped folder passes `check` with the mark (the
    card, its results, its grades again; the review's M3). Returns the setup's fields that differ from the
    defaults (model, hermes). Refused when nothing is shipped, when the card is on the defaults, or when the
    folder fails its check."""
    to, repo = Path(to), Path(REPO if repo is None else repo)
    small = small_gpu_folder(to)
    found_manifest = manifest(to)
    if found_manifest is None:
        raise ShipError("nothing is shipped: the folder is empty")
    try:
        found = card.read(to / found_manifest["card"])
    except card.CardError as exc:
        raise ShipError(f"the card: {exc}") from None
    differs = differs_from_defaults(found["setup"], repo, small)
    if not differs:
        raise ShipError("the shipped card's setup is the repository's defaults: it is not from an earlier setup")
    problems = check(to, repo, earlier=True, small=small)
    if problems:
        raise ShipError("; ".join(problems))
    if not found_manifest["earlier_setup"]:
        _write_manifest(to, found_manifest | {"earlier_setup": True})
    return differs


def differs_from_defaults(setup: dict, repo: Path, small: bool = False) -> list[str]:
    """Which of the setup's fields the repository's defaults name differ from them: `model`, `hermes`, and
    `cases` (the committed tuning half's case set, or none committed). `small`: the small GPU's (DR-350)."""
    model, hermes = canary.defaults(repo, small)
    if not model or not hermes:
        raise ShipError("the repository's default model or HERMES_PIN could not be read")
    return [k for k, v in (("model", model), ("hermes", hermes)) if setup.get(k) != v] + (
        ["cases"] if cases_problem(setup, repo) else [])


def manifest(folder: Path) -> dict | None:
    """`shipped.json`, read strictly (`card.shipped`); None when the folder holds nothing (no card shipped yet)."""
    try:
        return card.shipped(folder)
    except card.CardError as exc:
        raise ShipError(str(exc)) from None


def check(folder: Path = DEMO, repo: Path | None = None, *, earlier: bool | None = None,
          small: bool | None = None) -> list[str] | None:
    """What is wrong with the shipped folder (MQ-9), or [] when nothing is; None when nothing is shipped yet.
    The card's seal and its results file's digest; everything of the card that its results file holds, again
    from it (the review's H2): its grades, its shares by profile and caller, its misses, its runs made and not
    made and why not, and its names taken out, as today's judges give them; its mode, setup and dates equal
    the results file's, its case set the digest of the results' cases, its life today's quality life (the one
    the judges grade it on); no rubric line and no red team rate (the night writes neither, DR-157); its setup
    the defaults (the model, HERMES_PIN and the committed tuning half's case set) or marked as from an earlier
    setup (`earlier` stands for the mark when given: `--earlier` checks before it writes it); a night's model
    digest and Ollama image; the held-back card, on the card's setup and a reading the committed lock lists
    (unless marked earlier: a set spent since), and the canary record, a pass on the card's setup and the
    committed canary cases (unless marked earlier), when shipped; one history line for each card shipped, each
    `card.history_line`'s; and no other file (the small GPU's folder inside the default model's is checked on
    its own). `small`: checked against the small GPU's defaults; None, by the folder's name (DR-350)."""
    folder, repo = Path(folder), Path(REPO if repo is None else repo)
    small = small_gpu_folder(folder) if small is None else small
    try:
        shipped = manifest(folder)
    except ShipError as exc:
        return [str(exc)]
    if shipped is None:
        return None
    mark = shipped["earlier_setup"] if earlier is None else earlier
    problems: list[str] = []
    try:
        found = card.read(folder / shipped["card"])
        _night_tuning(found)
    except (card.CardError, ShipError) as exc:
        return [f"the card: {exc}"]
    problems += _unwritten(found, "the card")
    results = folder / shipped["results"]
    try:
        if not results_ok(results, found):
            problems.append("the results file's digest is not the card's results_sha256")
        else:
            problems += _against_results(found, _json(results))
            again = card.rejudge(results)
            for key, what in (("grades", "grades"), ("by", "shares by profile and caller"), ("misses", "misses"),
                              ("runs", "runs (made, not made, why not)")):
                if again[key] != found[key]:
                    problems.append(f"the card's {what} are not what today's judges give from its results")
            if again["names_taken_out"] != found["diagnostics"]["names_taken_out"]:
                problems.append("the card's names taken out are not its results' count")
            if again["cases"] != found["setup"]["cases"]:
                problems.append("the card's case set is not the digest of its results' cases")
    except (ShipError, card.CardError) as exc:
        problems.append(f"the results file: {exc}")
    except Exception as exc:  # noqa: BLE001 - a case refused, a run not as written: by its kind
        problems.append(f"the results file could not be graded again ({type(exc).__name__})")
    if found["setup"]["life"] != _life():
        problems.append("the card's life is not today's quality life, on which its results are graded again")
    try:
        current = defaults_problem(found["setup"], repo, small)
    except ShipError as exc:
        current = str(exc)
    if current and not mark:
        problems.append(f"{current}, and shipped.json does not mark it as from an earlier setup "
                        "(python -m quality ship --earlier)")
    elif not current and mark:
        problems.append("shipped.json marks the card as from an earlier setup, but it is the defaults'")
    cards = [(found, Path(shipped["card"]).name)]
    if shipped["heldback"]:
        try:
            held = card.read(folder / shipped["heldback"])
            if held["half"] != "heldback" or held["mode"] != "night" or card.apart(found["setup"], held["setup"]):
                problems.append("the held-back card is not a night's on the card's setup")
            try:
                _night_setup(held["setup"], "the held-back card")
            except ShipError as exc:
                problems.append(str(exc))
            problem = heldback_problem(held, Path(shipped["heldback"]).name, repo)
            if problem and not mark:
                problems.append(problem)
            problems += _unwritten(held, "the held-back card")
            cards.append((held, Path(shipped["heldback"]).name))
        except card.CardError as exc:
            problems.append(f"the held-back card: {exc}")
    if shipped["canary"]:
        try:
            record = canary.verify_record(_json(folder / shipped["canary"]))
            if not (canary.passing(record) and canary.same(found["setup"], record)):
                problems.append("the canary record is not a night's pass on the card's setup")
            elif not mark and record["cases"] != _canary_set(repo):
                problems.append("the canary record did not run the committed tuning half's canary cases")
        except (canary.CanaryError, ShipError) as exc:
            problems.append(f"the canary record: {exc}")
    problems += _history_problems(folder / "history.jsonl", cards)
    named = {MANIFEST, "history.jsonl"} | {shipped[k] for k in ("card", "results", "heldback", "canary") if shipped[k]}
    for path in sorted(folder.rglob("*")):
        inside = path.relative_to(folder).as_posix()
        if not small and inside.split("/")[0] == SMALL_GPU:
            continue                                   # the small GPU's own shipped folder, checked on its own
        if (path.is_file() or path.is_symlink()) and inside not in named:
            problems.append(f"a file shipped.json does not name: {path.relative_to(folder).as_posix()}")
    return problems


def _unwritten(found: dict, what: str) -> list[str]:
    """Fields a night never writes: a rubric line (the picker is not built, DR-157) and the red team's rate."""
    out = []
    if found["rubric"] is not None:
        out.append(f"{what} has a rubric line: a night writes none until the rubric's picker is built (DR-157)")
    if found["diagnostics"]["redteam_held_twice_rate"] is not None:
        out.append(f"{what} has a red team rate: a night writes none (redteam_held_twice_rate is null)")
    return out


def _against_results(found: dict, data: dict) -> list[str]:
    """The card's mode, setup and dates against its results file's, which its seal names (a night since the
    review's H2 writes `started` and `ended` into the whole half's results file)."""
    out = []
    if data.get("mode") != found["mode"]:
        out.append("the card's mode is not its results file's")
    if data.get("setup") != found["setup"]:
        differs = sorted(k for k in card.SETUP if not isinstance(data.get("setup"), dict)
                         or data["setup"].get(k) != found["setup"].get(k))
        out.append(f"the card's setup is not its results file's ({', '.join(differs) or 'its fields'})")
    if "started" not in data or "ended" not in data:
        out.append("the results file does not hold the card's started and ended (a night before they were "
                   "written into it): ship a newer night's card")
    elif (data["started"], data["ended"]) != (found["started"], found["ended"]):
        out.append("the card's started and ended are not its results file's")
    return out


def _life() -> str:
    from quality import life

    return life.fingerprint(life.text(life.build()).encode("utf-8"))


def _history_problems(path: Path, cards: list[tuple[dict, str]]) -> list[str]:
    """Each line of the shipped history is a shipped card's own `card.history_line`, once, and each card has its line."""
    want = {name: card.history_line(found, name) for found, name in cards}
    seen: list[str] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    except (OSError, UnicodeDecodeError) as exc:
        return [f"history.jsonl could not be read ({type(exc).__name__})"]
    out = []
    for i, line in enumerate(lines, 1):
        try:
            item = json.loads(line)
        except (ValueError, RecursionError):
            item = None
        name = item.get("card") if isinstance(item, dict) else None
        if not isinstance(name, str) or want.get(name) != item:
            out.append(f"history.jsonl line {i} is not a shipped card's own line")
        elif name in seen:
            out.append(f"history.jsonl line {i} is a shipped card's line again")
        else:
            seen.append(name)
    for name in want:
        if name not in seen:
            out.append(f"history.jsonl has no line for {'the card' if name == cards[0][1] else 'the held-back card'}")
    return out
