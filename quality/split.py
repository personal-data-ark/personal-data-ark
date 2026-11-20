"""The split and the held-back half (section 5.5 of the design, DR-151):

    python -m quality split AUTHOR_FILE     the author's pool, checked, split in two, the author's file deleted
    python -m quality split AUTHOR_FILE --tuning-ids FILE
                                            the same, the tuning half exactly the listed ids (DR-169)
    python -m quality split --spend         a held-back set given its two readings joins the tuning half

`split`: every case checked (by position and kind alone: half of them will be held back), near-duplicates
grouped (cases sharing a run of six words in order, case folded, within one `say` or one `purpose`, land in
the same half), each stratum (profile, kind, caller) split half and half at random with whole groups, by a
seed drawn from the operating system's random source. A pool whose grouping collapses (a group holding more
than half of a stratum), or whose halves cannot be made within one case of each other in every stratum and
in each profile, is refused (DR-151). The tuning half goes to `quality/cases/tuning.yaml` (committed), with
its 24 canary cases marked (quality/canary.py); the held-back half and the manifest (the seed, the date, the
counts, each half's SHA-256, the readings given) to the **private folder** (the settings'
`quality.private_dir`), which is refused inside any git work tree; `quality/cases/heldback.lock.json`
(committed) holds the held-back file's SHA-256 (the set's id), its counts, the seed's SHA-256, the readings
given and the **tripwires** (a salted SHA-256 of every six-word run of every held-back case: the salt is in
the lock, so this catches accident, not someone determined). Counts alone are printed. The lock writes every
value drawn from a hash or random bytes (the set's id, the seed's SHA-256, the salt, the tripwires) as decimal
digits, so no run of hex letters in a random hash can chance-match a word the privacy check refuses; in memory
(`read_lock`) the set's id and the seed's SHA-256 are the canonical `sha256:<hex>` again (DR-151).

`heldback` gives the night the held-back cases, refusing a set whose file does not match the lock, that has
given its two readings, or whose readings the lock and the private manifest disagree on (a checkout reset,
or another clone's lock: DR-154); `add_reading` counts one in both, the manifest first. `tripwire_hits` is the
tripwire test's (a held-back wording in the tuning half, a profile's SOUL.md or the scrubber's words)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import random
import re
import secrets
from collections import Counter
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
CASES = REPO / "quality" / "cases"
TUNING = CASES / "tuning.yaml"
LOCK = CASES / "heldback.lock.json"
LOCK_FORMAT = "personal-data-ark/model-quality-heldback-lock/2"   # /1 wrote hex: refused (none was ever merged)
MANIFEST_FORMAT = "personal-data-ark/model-quality-manifest/1"
HELDBACK = "heldback.yaml"
MANIFEST = "manifest.json"
DEFAULT_PRIVATE = Path("~") / ".personal-data-ark" / "model-quality"
DIGITS = 78                   # a SHA-256 as decimal digits, zero-padded (2**256 has 78)
SALT_DIGITS = 39              # the salt: 128 random bits as decimal digits, zero-padded
RUN = 6                       # words in order: a near-duplicate's and a tripwire's run
READINGS = 2                  # two readings, then spent
LISTED = (0, 1)               # the lock's `tuning_listed`: 0, the seed drew the tuning half; 1, a list fixed it
                              # (DR-169; a digit, as every value of the lock is: DR-151's format 2)
TRIES = 200                   # the split's draws at halves within one in every stratum and profile
WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)?")
RESERVED = re.compile(r"^(?:ask|chat)-[a-z]+-9[0-9]{2}$")   # the tests' own made-up ids (900 to 999): never a pool's
                                                            # (DR-169), so a test can never name a real case
HEADER = ("# Model quality's tuning half (docs/designs/model-quality.md, section 5.5), written by\n"
          "# `python -m quality split`: made-up questions about the made-up quality life alone. Tuning reads\n"
          "# this half and its results alone; the held-back half lives outside every checkout.\n")


class SplitError(ValueError):
    """The split, the spend or a reading refused: why, in counts and kinds alone."""


# --- the private folder ------------------------------------------------------------------------------------------

def inside_work_tree(path: Path) -> bool:
    """Whether `path` (or the folder it would be made in) lies in a git work tree: any folder from it up to
    the drive's root holding a `.git` (a folder, or a worktree's file)."""
    here = Path(os.path.abspath(Path(path).expanduser()))
    for folder in (here, *here.parents):
        if (folder / ".git").exists():
            return True
    return False


def private_dir(value: str | None = None) -> Path:
    """The private folder: `value`, else the settings' `quality.private_dir`, else the default; SplitError
    when it lies inside a git work tree."""
    if value is None:
        from pda import settings

        try:
            value = settings.load().get("quality.private_dir")
        except KeyError:
            value = ""
        except settings.SettingsError as exc:      # never the default in silence: the folder may be another
            raise SplitError(f"the settings could not be read, so neither could quality.private_dir ({exc})") from None
    path = Path(os.path.abspath(Path(value or DEFAULT_PRIVATE).expanduser()))
    if inside_work_tree(path):
        raise SplitError("the private folder lies inside a git work tree: choose one outside every checkout "
                         "(settings: quality.private_dir)")
    return path


# --- words, groups, strata ---------------------------------------------------------------------------------------

def words(text: str) -> list[str]:
    return [w.casefold() for w in WORD.findall(text or "")]


def runs(text: str, size: int = RUN) -> set[tuple[str, ...]]:
    found = words(text)
    return {tuple(found[i:i + size]) for i in range(len(found) - size + 1)}


def case_text(item: dict) -> str:
    return "\n".join(f"{t.get('say', '')}\n{t.get('purpose', '')}" for t in item.get("turns") or [])


def case_runs(item: dict) -> set[tuple[str, ...]]:
    """A case's six-word runs, each within one `say` or one `purpose` (never across the two)."""
    found: set[tuple[str, ...]] = set()
    for t in item.get("turns") or []:
        if isinstance(t, dict):
            found |= runs(str(t.get("say") or "")) | runs(str(t.get("purpose") or ""))
    return found


def groups(items: list[dict]) -> list[list[int]]:
    """The cases' positions grouped: two cases sharing a six-word run are in one group (and so on through)."""
    parent = list(range(len(items)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen: dict[tuple, int] = {}
    for i, item in enumerate(items):
        for run in case_runs(item):
            if run in seen:
                parent[root(i)] = root(seen[run])
            else:
                seen[run] = i
    found: dict[int, list[int]] = {}
    for i in range(len(items)):
        found.setdefault(root(i), []).append(i)
    return sorted(found.values())


def stratum(item: dict) -> tuple[str, str, str]:
    return item["profile"], item["kind"], item["caller"]


def collapsed(items: list[dict], found: list[list[int]]) -> str | None:
    """Why the grouping leaves no way to halve the pool (a group holding more than half of a stratum: its
    twins cannot be parted, so that stratum cannot be within one), by counts and strata alone; else None."""
    total = Counter(stratum(i) for i in items)
    for group in found:
        for s, n in sorted(Counter(stratum(items[i]) for i in group).items()):
            if n > (total[s] + 1) // 2:
                return (f"a group of {len(group)} cases sharing runs of six words holds {n} of the {total[s]} cases of "
                        f"{'/'.join(s)}: word each case as its own (a purpose or a sentence of six words or more "
                        "shared by many cases groups them all)")
    return None


def uneven(keep: list[dict], hold: list[dict]) -> str | None:
    """The first stratum or profile whose halves differ by more than one case (section 5.3's counts halved),
    by counts alone; else None."""
    for key in (stratum, lambda i: (i["profile"],)):
        a, b = Counter(map(key, keep)), Counter(map(key, hold))
        for s in sorted(set(a) | set(b)):
            if abs(a[s] - b[s]) > 1:
                return f"{'/'.join(s)}: {a[s]} and {b[s]}"
    return None


def _assign(items: list[dict], found: list[list[int]], rng: random.Random) -> tuple[list[int], list[int]]:
    order = list(found)
    rng.shuffle(order)
    order.sort(key=len, reverse=True)                 # the large groups first; equal sizes stay shuffled
    count, profile = [Counter(), Counter()], [Counter(), Counter()]
    out: tuple[list[int], list[int]] = ([], [])
    for group in order:
        touched = Counter(stratum(items[i]) for i in group)
        kinds = Counter(items[i]["profile"] for i in group)
        cost = [(sum(count[h][s] * n for s, n in touched.items()), sum(profile[h][p] * n for p, n in kinds.items()))
                for h in (0, 1)]
        side = rng.randrange(2) if cost[0] == cost[1] else (0 if cost[0] < cost[1] else 1)
        out[side].extend(group)
        count[side].update(touched)
        profile[side].update(kinds)
    return sorted(out[0]), sorted(out[1])


def halves(items: list[dict], rng: random.Random) -> tuple[list[int], list[int]]:
    """Positions of the tuning and the held-back half: whole groups, at random, every stratum and each profile
    within one case of half (up to TRIES draws from `rng`). SplitError when the grouping collapses, or when no
    draw gives halves that even."""
    found = groups(items)
    why = collapsed(items, found)
    if why:
        raise SplitError(f"the pool's grouping collapses: {why}")
    for _ in range(TRIES):
        keep, hold = _assign(items, found, rng)
        why = uneven([items[i] for i in keep], [items[i] for i in hold])
        if why is None:
            return keep, hold
    raise SplitError(f"no split of whole groups halves every stratum and profile within one ({why}): word the "
                     "near-duplicates as their own")


def read_tuning_ids(path: Path) -> list[str]:
    """The ids a forced split keeps in the tuning half: one per line, blank lines and `#` lines skipped."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise SplitError(f"the tuning ids could not be read ({type(exc).__name__})") from None
    return [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]


def forced(items: list[dict], ids: list[str]) -> tuple[list[int], list[int]]:
    """Positions of the tuning and the held-back half when the tuning half is fixed by a list (DR-169): exactly
    the listed ids in the tuning half, the rest held back. SplitError, by counts alone, when an id is listed twice
    or is not in the pool, when the list is not half the pool, when a group of near-duplicates would straddle the
    halves, or when a stratum or a profile would differ by more than one case (the drawn split's rule)."""
    wanted = list(ids)
    if len(set(wanted)) != len(wanted):
        raise SplitError(f"{len(wanted) - len(set(wanted))} id(s) of the tuning list are listed twice")
    known = {item.get("id") for item in items}
    unknown = [i for i in wanted if i not in known]
    if unknown:
        raise SplitError(f"{len(unknown)} id(s) of the tuning list are not in the author's pool")
    if len(wanted) not in {len(items) // 2, (len(items) + 1) // 2}:
        raise SplitError(f"the tuning list holds {len(wanted)} ids, not half of the pool's {len(items)}")
    chosen = set(wanted)
    keep = [n for n, item in enumerate(items) if item.get("id") in chosen]
    hold = [n for n, item in enumerate(items) if item.get("id") not in chosen]
    kept = set(keep)
    straddle = [g for g in groups(items) if len({n in kept for n in g}) > 1]
    if straddle:
        raise SplitError(f"{len(straddle)} group(s) of cases sharing runs of six words would straddle the halves: "
                         "list each group whole, or word its cases as their own")
    why = uneven([items[i] for i in keep], [items[i] for i in hold])
    if why:
        raise SplitError(f"the tuning list does not halve every stratum and profile within one ({why})")
    return keep, hold


def tally(items: list[dict]) -> dict:
    """Counts by profile, kind and caller ("ask/count/quality-basics": n)."""
    return dict(sorted(Counter("/".join(stratum(i)) for i in items).items()))


# --- files -------------------------------------------------------------------------------------------------------

def dump(items: list[dict]) -> str:
    return yaml.safe_dump(items, allow_unicode=True, sort_keys=False, width=110)


def read_items(path: Path) -> list:
    try:
        found = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise SplitError(f"the file could not be read ({type(exc).__name__})") from None
    if not isinstance(found, list):
        raise SplitError("a case file is one YAML list")
    return found


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _wire(salt: str, run: tuple[str, ...]) -> int:
    """A run's salted SHA-256, as its 256-bit number."""
    return int.from_bytes(hashlib.sha256((salt + " ".join(run)).encode("utf-8")).digest(), "big")


def digits(value: int) -> str:
    """A SHA-256's number as the lock writes it: 78 decimal digits, zero-padded."""
    return f"{value:0{DIGITS}d}"


def tripwires(items: list[dict], salt: str) -> list[str]:
    """The salted SHA-256 of every six-word run of `items`, each as 78 decimal digits (sorted, so by number)."""
    return sorted({digits(_wire(salt, r)) for item in items for r in case_runs(item)})


def tripwire_hits(lock: dict, text: str) -> int:
    """How many six-word runs of `text` hash to one of the lock's tripwires: the same salted SHA-256 compared as
    the same 256-bit number, whatever form the lock writes it in."""
    wires = {int(w) for w in lock.get("tripwires") or []}
    salt = lock.get("salt") or ""
    return sum(1 for r in runs(text) if _wire(salt, r) in wires)


_NUMBER = re.compile(r"[0-9]{%d}" % DIGITS)
_HEXED = ("set", "seed_sha256")            # canonical `sha256:<hex>` in memory, 78 digits in the lock's file


def lock_text(sealed: dict) -> str:
    """The lock's file: the set's id and the seed's SHA-256 written as decimal digits (the rest as they are:
    the salt and the tripwires are digits already), and each reading's card name as the decimal number of its bytes, so no value holds a letter."""
    out = dict(sealed)
    for key in _HEXED:
        if out.get(key) is not None:
            algorithm, _, hexed = str(out[key]).partition(":")
            if algorithm != "sha256" or not re.fullmatch(r"[0-9a-f]{64}", hexed):
                raise SplitError(f"the lock's {key} is not a SHA-256")
            out[key] = digits(int(hexed, 16))
    out["readings"] = [{**r, "card": _card_digits(r.get("card"))} if isinstance(r, dict) else r
                       for r in out.get("readings") or []]
    return json.dumps(out, indent=1) + "\n"


def _card_digits(name) -> str:
    """A reading's card file name as the lock writes it: its UTF-8 bytes as one decimal number. The name holds
    the setup's eight hex digits, which could chance-match a private word as the hashes could."""
    if not isinstance(name, str) or not name:
        raise SplitError("a reading names no card")
    return str(int.from_bytes(name.encode("utf-8"), "big"))


def _card_name(value) -> str:
    """The card file name `_card_digits` wrote, back."""
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]*", value):
        raise SplitError("a reading's card in the lock is not decimal digits")
    number = int(value)
    try:
        return number.to_bytes((number.bit_length() + 7) // 8, "big").decode("utf-8")
    except UnicodeDecodeError:
        raise SplitError("a reading's card in the lock is not a file name") from None


def read_lock(path: Path = LOCK) -> dict | None:
    """The lock, its set's id and seed's SHA-256 as `sha256:<hex>` (the id cards, `ship` and the private
    manifest use); None when there is none. A lock of another format (format 1 wrote hex) is refused."""
    if not Path(path).exists():
        return None
    try:
        found = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise SplitError(f"the lock could not be read ({type(exc).__name__})") from None
    if not isinstance(found, dict) or found.get("format") != LOCK_FORMAT:
        raise SplitError(f"the lock is not of format {LOCK_FORMAT} (format 1, which wrote hex, is no longer read: "
                         "remove that lock and split the held-back half again)")
    for key in _HEXED:
        value = found.get(key)
        if key == "set" or value is not None:
            if not isinstance(value, str) or not _NUMBER.fullmatch(value):
                raise SplitError(f"the lock's {key} is not {DIGITS} decimal digits")
            found[key] = f"sha256:{int(value):064x}"
    wires, salt = found.get("tripwires", []), found.get("salt", "")
    if not isinstance(wires, list) or not all(isinstance(w, str) and _NUMBER.fullmatch(w) for w in wires):
        raise SplitError(f"the lock's tripwires are not {DIGITS} decimal digits each")
    if not isinstance(salt, str) or not re.fullmatch(r"[0-9]*", salt):
        raise SplitError("the lock's salt is not decimal digits")
    listed = found.get("tuning_listed", 0)                  # absent in a lock written before DR-169: drawn
    if type(listed) is not int or listed not in LISTED:
        raise SplitError("the lock's tuning_listed is not 0 or 1")
    given = found.get("readings") or []
    if not isinstance(given, list) or not all(isinstance(r, dict) for r in given):
        raise SplitError("the lock's readings are not a list of readings")
    found["readings"] = [{**r, "card": _card_name(r.get("card"))} for r in given]
    return found


def _write(path: Path, text: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    part = Path(path).with_name(Path(path).name + ".part")
    part.write_text(text, encoding="utf-8", newline="\n")
    part.replace(path)


# --- the split, the spend and the readings -------------------------------------------------------------------

def split(author_file: Path, *, private: Path, tuning: Path = TUNING, lock: Path = LOCK, seed: int | None = None,
          data: dict | None = None, tuning_ids: list[str] | None = None) -> dict:
    """The author's pool split (steps 1 to 6 of section 5.5); the counts. A held-back set still unspent, a
    private folder inside a work tree or a case that fails its checks refuses the whole file, before anything
    is written. With `tuning_ids` the tuning half is exactly those cases (`forced`, DR-169), the canary's draw
    from it still decided by the seed, and the lock says so (`tuning_listed`: 1, else 0)."""
    from quality import canary, cases as cases_module, life

    if inside_work_tree(private):
        raise SplitError("the private folder lies inside a git work tree: choose one outside every checkout")
    if read_lock(lock) is not None:
        raise SplitError("a held-back set is sealed already: spend it first (python -m quality split --spend)")
    items = read_items(author_file)
    data = data or life.build()
    before = read_items(tuning) if Path(tuning).exists() else []
    ids = [i.get("id") for i in before if isinstance(i, dict)]
    clash = [n for n, i in enumerate(items, 1) if isinstance(i, dict) and i.get("id") in ids]
    if clash:
        raise SplitError(f"{len(clash)} case(s) of the author's file reuse an id of the tuning half")
    reserved = [n for n, i in enumerate(items, 1) if isinstance(i, dict) and RESERVED.match(str(i.get("id")))]
    if reserved:
        raise SplitError(f"{len(reserved)} case(s) of the author's file use the tests' reserved numbers (900 to 999): "
                         "number the pool's cases from 01")
    cases_module.check(items, data, path="the author's file", heldback=True)    # by position and kind alone
    seed = secrets.SystemRandom().getrandbits(64) if seed is None else seed
    rng = random.Random(seed)
    keep, hold = halves(items, rng) if tuning_ids is None else forced(items, tuning_ids)
    listed = 0 if tuning_ids is None else 1
    tuned = [dict(items[i]) for i in keep]
    held = [dict(items[i]) for i in hold]
    for item in tuned + held:
        item.pop("canary", None)
    joined = before + tuned
    if not any(i.get("canary") for i in before):
        try:
            chosen = set(canary.choose(cases_module.check(joined, data, path="the tuning half"), seed))
        except canary.CanaryError as exc:
            raise SplitError(f"the tuning half cannot give the canary its cases: {exc}") from None
        for item in joined:
            item.pop("canary", None)
            if item["id"] in chosen:
                item["canary"] = True
    tuning_text = HEADER + dump(joined)
    held_text = dump(held)
    checked = cases_module.check(read_items_text(tuning_text), data, path="the tuning half")
    salt = f"{secrets.randbits(128):0{SALT_DIGITS}d}"
    date = dt.date.today().isoformat()
    sealed = {"format": LOCK_FORMAT, "set": sha256(held_text.encode("utf-8")), "counts": tally(held),
              "seed_sha256": sha256(str(seed).encode("ascii")), "tuning_listed": listed, "readings": [], "salt": salt,
              "tripwires": tripwires(held, salt)}
    sealed_text = lock_text(sealed)
    manifest = {"format": MANIFEST_FORMAT, "seed": seed, "date": date, "tuning_listed": listed,
                "counts": {"tuning": tally(tuned), "heldback": tally(held)},
                "sha256": {"tuning": sha256(tuning_text.encode("utf-8")), "heldback": sealed["set"]}, "readings": []}
    Path(private).mkdir(parents=True, exist_ok=True)
    _write(Path(private) / HELDBACK, held_text)
    _write(Path(private) / MANIFEST, json.dumps(manifest, indent=1) + "\n")
    _write(tuning, tuning_text)
    _write(lock, sealed_text)
    Path(author_file).unlink()
    return {"tuning": len(tuned), "heldback": len(held), "groups": len(groups(items)),
            "canary": sum(1 for i in joined if i.get("canary")), "by": manifest["counts"],
            "notes": cases_module.canary_notes(checked)}


def read_items_text(text: str) -> list:
    found = yaml.safe_load(text)
    return found if isinstance(found, list) else []


def spend(*, private: Path, tuning: Path = TUNING, lock: Path = LOCK, data: dict | None = None) -> dict:
    """A held-back set that gave its two readings joins the tuning half (canary marks unchanged); the lock and
    the private copy go (the private copy kept as `spent-<set>.yaml`); the counts. The author then writes a
    fresh held-back half and splits it."""
    from quality import cases as cases_module, life

    sealed = read_lock(lock)
    if sealed is None:
        raise SplitError("no held-back set is sealed: nothing to spend")
    given = readings(private, sealed)
    if len(given) < READINGS:
        raise SplitError(f"the held-back set has given {len(given)} of its {READINGS} readings: spend it when it "
                         "has given both")
    held_path = Path(private) / HELDBACK
    held_text = _held_text(held_path, sealed)
    held = read_items_text(held_text)
    before = read_items(tuning) if Path(tuning).exists() else []
    joined = before + [{k: v for k, v in i.items() if k != "canary"} for i in held]
    text = HEADER + dump(joined)
    checked = cases_module.check(read_items_text(text), data or life.build(), path="the tuning half")
    _write(tuning, text)
    held_path.replace(Path(private) / f"spent-{sealed['set'].split(':', 1)[1][:16]}.yaml")
    Path(lock).unlink()
    return {"moved": len(held), "tuning": len(joined), "notes": cases_module.canary_notes(checked)}


def _held_text(path: Path, sealed: dict) -> str:
    try:
        body = Path(path).read_bytes()
    except OSError as exc:
        raise SplitError(f"the held-back file could not be read ({type(exc).__name__})") from None
    if sha256(body) != sealed.get("set"):
        raise SplitError("the held-back file is not the set the lock seals")
    return body.decode("utf-8")


def heldback(private: Path, lock: Path = LOCK, data: dict | None = None) -> tuple[list, str]:
    """The held-back cases for a reading, and the set's id: refused when the lock and the file disagree, or
    when the set has given its two readings (a third is never given)."""
    from quality import cases as cases_module

    sealed = read_lock(lock)
    if sealed is None:
        raise SplitError("no held-back set is sealed (python -m quality split AUTHOR_FILE)")
    if inside_work_tree(private):
        raise SplitError("the private folder lies inside a git work tree")
    if len(readings(private, sealed)) >= READINGS:
        raise SplitError(f"the held-back set has given its {READINGS} readings: it is spent "
                         "(python -m quality split --spend, then a fresh held-back half)")
    text = _held_text(Path(private) / HELDBACK, sealed)
    found = cases_module.check(read_items_text(text), data, path="the held-back half", heldback=True)
    return cases_module.active(found), sealed["set"]


def _manifest(private: Path, sealed: dict) -> dict:
    try:
        found = json.loads((Path(private) / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise SplitError(f"the private manifest could not be read ({type(exc).__name__})") from None
    if not isinstance(found, dict) or found.get("format") != MANIFEST_FORMAT or not isinstance(found.get("readings"), list):
        raise SplitError(f"the private manifest is not of format {MANIFEST_FORMAT} with its readings")
    if not isinstance(found.get("sha256"), dict) or found["sha256"].get("heldback") != sealed.get("set"):
        raise SplitError("the private manifest is not the set the lock seals")
    return found


def readings(private: Path, sealed: dict) -> list:
    """The readings the set has given: the lock's, which must be the private manifest's too. The manifest lives
    beside the held-back file, outside every checkout, so a checkout reset (or another clone's lock) cannot give
    a set back its readings: SplitError when the two disagree."""
    kept = _manifest(private, sealed)["readings"]
    given = sealed.get("readings") or []
    if kept != given:
        raise SplitError(f"the lock and the private manifest disagree on the readings given (the lock {len(given)}, "
                         f"the manifest {len(kept)}): a reset or another checkout's lock? No reading is given until "
                         "the lock holds the manifest's readings again")
    return given


def add_reading(lock: Path, card_name: str, private: Path) -> int:
    """One reading counted (a whole held-back night's: its card's file name), in the private manifest first,
    then in the lock; readings left. The night counts it before any of its grades are written (DR-154)."""
    sealed = read_lock(lock)
    if sealed is None:
        raise SplitError("no held-back set is sealed")
    kept = _manifest(private, sealed)
    given = [*readings(private, sealed), {"date": dt.date.today().isoformat(), "card": card_name}]
    kept["readings"] = given
    _write(Path(private) / MANIFEST, json.dumps(kept, indent=1) + "\n")
    sealed["readings"] = given
    _write(lock, lock_text(sealed))
    return READINGS - len(given)
