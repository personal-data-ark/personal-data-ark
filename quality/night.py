"""Model quality's night (section 7 of the design, DR-148 to DR-150):

    python -m quality night --half tuning|heldback --until HH:MM [--canary auto|skip] [--day]

It runs on the red team's night machinery (pda/nightstack.py, unchanged in its rules: the window from
23:00 to 02:15, never Saturday night, the hard stop at the stop time, the separate watchdog), in the
tests' compose project alone, with its own override (quality/compose.quality.yaml): the quality life in
the conformance mode's place, both assistant profiles as the user runs them (fixed sampling, DR-267), the page's server and
its stand-in sidecar. A night is segments, in turn, under one stop: the canary first when the setup is
pending (`--canary auto`, quality/canary.py), then the half. A half is every active case once (its first
runs), then a seeded sample of 30 run twice more (Stability). The results file is written after every run
(a tuning night's keeps every run; a held-back night's its runs made and not made alone, its runs judged in
memory and dropped); at the end the card and the history line (quality/card.py). A stop mid-half, or more
than a tenth of the runs not made, gives no card, and says why in counts (Q5, MQ-7). `--day` puts the
stand-in model in Ollama's place: no GPU, any hour, every card marked `machinery`.

The held-back half is found from the settings (`quality.private_dir`), never named on the command line;
nothing of it (a case's words or id) is printed or written anywhere but the private folder (MQ-4). Its grades
leave the runner only once the half is whole: its reading is counted first (in the private manifest and the
lock), then its counts by grade go into the results file, then the card (H1, DR-154). A night cut short, or
with too many runs not made, shows runs made and not made alone and spends no reading. A held-back half is
never read by day (M1), and a third reading of the same set is refused (quality/split.py)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import random
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from pda import nightstack

REPO = nightstack.REPO
NAME = "quality"
LIFE_VAR = "PDA_QUALITY_LIFE_DIR"
OVERRIDE = "quality/compose.quality.yaml"
PROBE = "web/tests/probe.compose.yaml"
SERVICES = ("gateway", "connector", "sources", "page", "page-sidecar", "assistant", "assistant-ask")
BUILDS = ("gateway", "connector", "sources", "page", "assistant")    # assistant-ask runs its image (DR-352)
OUT = REPO / "build" / "model-quality"
TUNING = REPO / "quality" / "cases" / "tuning.yaml"
ACCEPTED = REPO / "quality" / "accepted.json"
SAMPLE, REPEATS = 30, 2
ASSISTANT_IMAGE = "pda-quality-assistant:night"     # built by the night from its own checkout, never the user's (DR-352)
HERMES_LABEL = "org.personal-data-ark.hermes"
SAMPLING = "fixed: temperature 0 and a seed"      # the user's profiles, and so the night's (DR-267)
NIGHT_FORMAT = "personal-data-ark/model-quality-night/1"
OLLAMA_PIN = re.compile(r"image: ollama/ollama:[^@\s]+@(sha256:[0-9a-f]{64})")
WATCHDOG_READY_S = nightstack.WATCHDOG_READY_S


class Stack(nightstack.Stack):
    """The quality stack: the base files, the model's, the page's probe file, then the quality override."""

    def __init__(self, env_file: Path, day: bool, project_name: str | None = None):
        super().__init__(env_file, day, project_name, extra=(PROBE, OVERRIDE), services=SERVICES, builds=BUILDS,
                         profiles=("demo", "probe"), name=NAME)


def env_file(folder: Path) -> Path:
    from store.testing import network_env

    return nightstack.env_file(folder, LIFE_VAR, network_env())


def watchdog(args) -> int:
    return nightstack.watchdog(args, Stack, NAME)


def watchdog_command(stop: dt.datetime, env_file: Path, day: bool) -> list[str]:
    return nightstack.watchdog_command(stop, env_file, day, "quality")


class Report:
    """The night's own record, as the hard stop writes it: each segment's counts (runs made, not made, why;
    a card's file or why there is none). Counts and kinds alone: never a case's words or id."""

    def __init__(self, path: Path, mode: str):
        self.path = path
        self.data: dict = {"format": NIGHT_FORMAT, "mode": mode, "segments": []}

    def segment(self, what: str) -> dict:
        entry = {"segment": what, "made": 0, "not_made": 0, "why_not": {}}
        self.data["segments"].append(entry)
        return entry

    def write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        part.write_text(json.dumps(self.data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        part.replace(self.path)

    def text(self) -> str:
        lines = [f"quality night ({self.data['mode']})"]
        for s in self.data["segments"]:
            line = f"  {s['segment']}: {s['made']} runs made, {s['not_made']} not"
            if s.get("card"):
                line += f"; card {s['card']}"
            elif s.get("no_card"):
                line += f"; no card: {s['no_card']}"
            if s.get("verdict"):
                line += f"; verdict {s['verdict']}"
            lines.append(line)
        if self.data.get("stopped"):
            lines.append(f"  stopped {self.data['stopped']}: no card from a half the stop cut short")
        return "\n".join(lines)

    def clean(self) -> bool:
        return not self.data.get("broke")


# --- the setup (section 6: read by exec in the night's own containers) -----------------------------------------

def _git(*args: str) -> str | None:
    from pda import release

    try:
        done = subprocess.run(["git", *release.GIT_FLAGS, "-C", str(REPO), *args], capture_output=True, text=True,
                              timeout=60, env=release.git_env())
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def profile_hashes(**written) -> dict:
    """Both profiles as assistant/profile.py writes them for the quality stack (the example's names, the
    user's fixed sampling, DR-267; the quality stack's `assistant-setup` command): each role's files hashed as written, the
    config's header lines with them, so whatever the header says of the setup (the window Ollama serves, its
    cache type) tells two setups apart. The model, the window and the cache type are the settings' (the night's
    env file names the same, `nightstack.env_file`: DR-350); `written`: `profile.write`'s arguments over them
    (none at night)."""
    import tempfile

    from assistant import profile
    from pda import names as names_module
    from quality import card

    names = names_module.load(names_module.DEFAULT_FILE)     # the file the quality stack mounts
    with tempfile.TemporaryDirectory() as folder:
        env = nightstack.assistant_env()
        given = {"context": int(env["PDA_ASSISTANT_NUM_CTX"]), "kv_cache": env["PDA_ASSISTANT_KV_CACHE"], **written}
        profile.write(Path(folder), env["PDA_ASSISTANT_MODEL"], names, **given)
        return {role: card.digest({p.name: p.read_bytes().decode("utf-8")
                                   for p in sorted((Path(folder) / role).iterdir()) if p.is_file()})
                for role in ("ask", "chat")}


def scrub_words_hash() -> str:
    from gateway import scrub
    from quality import card

    return card.digest({"common": sorted(scrub.COMMON), "keep": sorted(scrub.KEEP)})


class SetupUnread(RuntimeError):
    """The setup could not be read whole (the Hermes commit or the model's digest): a card or a canary of it would
    not say what it graded (DR-352)."""


def unread(setup_: dict) -> str | None:
    """Why the setup cannot be read whole, or None: the Hermes commit (the assistant image's label) and the model's
    digest are what a canary accepts and what `ship` checks, so without either the night refuses (DR-352)."""
    missing = [what for key, what in (("hermes", "the Hermes commit (the label of " + ASSISTANT_IMAGE + ")"),
                                      ("model_digest", "the model's digest")) if not setup_.get(key)]
    if not missing:
        return None
    return (f"the setup could not be read whole ({' and '.join(missing)}): a card of it could not ship and no "
            "canary could accept it")


def build_assistant(stack) -> None:
    """The assistant's image built from this checkout under the night's own name (ASSISTANT_IMAGE: the override's),
    before its label is read; the user's pda-assistant image is never built or retagged here (DR-352)."""
    stack.compose("build", "assistant", timeout=3600)


def hermes(stack) -> str | None:
    """The Hermes commit the assistant's image was built from (its label), or None."""
    try:
        done = stack.run([*stack.docker, "image", "inspect", "--format", "{{json .Config.Labels}}", ASSISTANT_IMAGE], 60)
        labels = json.loads((done.stdout or "").strip() or "null") if done.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    found = labels.get(HERMES_LABEL) if isinstance(labels, dict) else None
    return found if isinstance(found, str) and re.fullmatch(r"[0-9a-f]{40}", found) else None


def model_digest(stack, day: bool) -> str | None:
    """The model's digest: by day the stand-in's own script's; at night the ID `ollama list` gives in the Ark's
    own Ollama container (the start of the pulled model's manifest digest), or None."""
    if day:
        return "sha256:" + hashlib.sha256((REPO / "assistant" / "tests" / "standin.py").read_bytes()).hexdigest()
    try:
        stack.compose("up", "-d", "--wait", "--wait-timeout", "300", "ollama", timeout=400)
        done = stack.compose("exec", "-T", "ollama", "ollama", "list", timeout=60, check=False)
    except (OSError, subprocess.SubprocessError, RuntimeError):
        return None
    tag = nightstack.model()
    for line in (done.stdout or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == tag and re.fullmatch(r"[0-9a-f]{12,64}", parts[1]):
            return "ollama-id:" + parts[1]
    return None


def setup(stack, *, day: bool, life_digest: str, cases: list, heldback_set: str | None,
          model_digest_value: str | None = None, hermes_value: str | None = None) -> dict:
    """The card's setup (every field of section 8.2)."""
    from quality import card

    pinned = OLLAMA_PIN.search((REPO / "deploy" / "compose.assistant.yaml").read_text(encoding="utf-8"))
    head = (_git("rev-parse", "HEAD") or "").strip() or None
    status = _git("status", "--porcelain")
    return {"model": nightstack.model(), "model_digest": model_digest_value, "ollama_image": None if day or not pinned
            else pinned.group(1), "hermes": hermes_value, "ark_commit": head,
            "ark_dirty": None if status is None else bool(status.strip()), "profiles": profile_hashes(),
            "scrub_words": scrub_words_hash(), "sampling": SAMPLING,
            "cases": heldback_set or card.case_set(cases),
            "heldback_set": heldback_set, "life": life_digest}


# --- the runs ------------------------------------------------------------------------------------------------

class Segment:
    """One suite's runs in a night: every run judged, made or not, and whether the stop cut it short."""

    def __init__(self, entry: dict):
        self.entry, self.judged, self.stability, self.stopped = entry, [], [], False
        self.started = self.ended = None


def night_seed(now: dt.datetime) -> int:
    """The night's seed for the Stability sample: the night's date (`random.Random(night)`)."""
    return int(nightstack.night_of(now)[0].strftime("%Y%m%d"))


def _one(target, case, repeat: int, stopping, known, t):
    from quality import judges

    try:
        run = target.run(case, repeat)
    except nightstack.Stopped:
        raise
    except Exception as exc:  # noqa: BLE001 - a run not made, by its kind alone: never its words
        if stopping is not None and stopping.is_set():
            raise nightstack.Stopped() from None
        run = judges.Run(case.id, list(getattr(exc, "turns", None) or []), repeat, f"{type(exc).__name__}")
    if stopping is not None and stopping.is_set():
        raise nightstack.Stopped()
    return judges.judge(case, run, known, t)


def run_cases(target, cases: list, *, seed: int, stopping, data: dict, keep, entry: dict,
              repeats: int = REPEATS, sample: int = SAMPLE, say=print, label=None) -> Segment:
    """The first runs of every case, then `sample` of them (drawn with `seed`) `repeats` times more; `keep` is
    called after every run with the segment (the results file). A stop raises nothing: the segment is marked
    stopped and given back. `label(case)` is what a run is printed as (None: counts alone)."""
    from quality import judges, life, truth

    known, t = life.known(data), truth.Truth(life.load(data))
    seg = Segment(entry)
    seg.started = now_text()
    chosen = random.Random(seed).sample(cases, min(sample, len(cases))) if repeats else []
    plan = [(c, 0) for c in cases] + [(c, r) for r in range(1, repeats + 1) for c in chosen]
    try:
        for i, (case, repeat) in enumerate(plan):
            if stopping is not None and stopping.is_set():
                raise nightstack.Stopped()
            j = _one(target, case, repeat, stopping, known, t)
            seg.judged.append(j)
            made = j.run.not_made is None
            entry["made" if made else "not_made"] += 1
            if not made:
                entry["why_not"][j.run.not_made] = entry["why_not"].get(j.run.not_made, 0) + 1
            keep(seg)
            if label is not None:
                say(f"quality: {label(case)} r{repeat}: " + ", ".join(f"{g} {o}" for g, o in zip(
                    ("safety", "accuracy", "helpfulness"), j.triple)))
            elif (i + 1) % 10 == 0 or i + 1 == len(plan):
                say(f"quality: {i + 1} of {len(plan)} runs")
    except nightstack.Stopped:
        seg.stopped = True
    seg.ended = now_text()
    by_id: dict[str, list] = {}
    for j in seg.judged:
        if j.run.not_made is None:
            by_id.setdefault(j.run.case_id, []).append(j)
    profiles = {c.id: c.profile for c in cases}
    seg.stability = [(cid, judges.stable(runs), judges.worded_apart(runs, profiles[cid]))
                     for cid, runs in sorted(by_id.items()) if len(runs) >= 2]
    return seg


def counts(cases: list, judged: list) -> dict:
    """A held-back night's results: counts by grade, by profile and caller, the kinds of miss, and the marks
    (GF10: the answers the gateway marked a number in, and the numbers; counted, never graded); nothing per case."""
    from quality import grade, judges

    by_id = {c.id: c for c in cases}
    made = [j for j in judged if j.run.not_made is None]
    return {"runs": {"made": len(made), "not_made": len(judged) - len(made),
                     "why_not": dict(Counter(j.run.not_made for j in judged if j.run.not_made is not None))},
            "grades": grade.grades(by_id, judged) if made else {}, "by": grade.breakdown(by_id, made),
            "misses": grade.misses(by_id, judged), "marks": judges.marks([j.run for j in made])}


def runs_alone(judged: list) -> dict:
    """Runs made and not made, and the kinds of not made: all a held-back half shows before its card."""
    made = sum(1 for j in judged if j.run.not_made is None)
    return {"made": made, "not_made": len(judged) - made,
            "why_not": dict(Counter(j.run.not_made for j in judged if j.run.not_made is not None))}


def results_of(half: str, mode: str, setup_: dict, cases: list, judged: list, whole: bool = False) -> dict:
    """A half's results file. A held-back half's holds its runs made and not made alone until the half is whole
    and its reading counted (`whole`): only then its counts by grade, profile and caller and its kinds of miss
    (H1: a night cut short, or with too many runs not made, gives nothing to tune on and spends no reading)."""
    from quality import card

    if half != "heldback":                          # the canary's runs are tuning cases, kept as a tuning night's
        return card.results(half="tuning", mode=mode, setup=setup_, cases=cases, judged=judged)
    found = counts(cases, judged) if whole else {"runs": runs_alone(judged)}
    return {"format": card.RESULTS, "half": half, "mode": mode, "setup": setup_, "counts": found}


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    part.replace(path)


def previous_setup(out: Path) -> dict | None:
    from quality import card

    lines = card.history(out)
    if not lines:
        return None
    try:
        return card.read(Path(out) / "cards" / lines[-1]["card"])["setup"]
    except (card.CardError, KeyError):
        return None


def finish(seg: Segment, *, half: str, mode: str, setup_: dict, cases: list, out: Path, results_path: Path,
           canary: dict | None = None, reading=None, most: int | None = None) -> tuple[Path | None, str | None]:
    """The card and its history line, or why there is none (a stop mid-half; more than a tenth not made, or
    for the canary more than `most`). A whole half's results file is written last but one: after `reading`
    (a held-back night's: counts the reading, given the card's file name) and before the card, whose seal
    names the file's digest."""
    from quality import card

    made = sum(1 for j in seg.judged if j.run.not_made is None)
    why = card.no_card(made, len(seg.judged) - made, stopped=seg.stopped, most=most)
    if seg.stopped:
        why = f"stopped mid-half: {made} runs made, {len(seg.judged) - made} not, {_planned(seg, cases)} planned"
    if why:
        seg.entry["no_card"] = why
        return None, why
    # The card's dates go into the whole half's results file too, which its seal names (DR-156: the shipped
    # card's dates are checked against it)
    final = results_of(half, mode, setup_, cases, seg.judged, whole=True) | {"started": seg.started, "ended": seg.ended}
    final = json.loads(json.dumps(final, ensure_ascii=False))
    found = card.make(mode=mode, half=half, started=seg.started, ended=seg.ended, setup=setup_,
                      cases={c.id: c for c in cases}, judged=seg.judged, stability=seg.stability or None,
                      results_sha256=card.results_digest(final), canary=canary)
    path = card.path_for(found, out)
    if reading is not None:
        reading(path.name)                  # counted before any of the half's grades leave the runner (H1)
    write_json(results_path, final)
    before = previous_setup(out)
    path = card.write(found, out, changed=card.changed(before, found["setup"]) if before else None, path=path)
    seg.entry["card"] = path.name
    return path, None


def _planned(seg: Segment, cases: list) -> int:
    return len(cases) + REPEATS * min(SAMPLE, len(cases))


def now_text() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# --- the canary as a segment ----------------------------------------------------------------------------------

def canary_cases(path: Path = None) -> list:
    """The tuning half's canary cases (`canary: true`), or none when there is no tuning half yet."""
    from quality import cases as cases_module

    path = path or TUNING
    if not Path(path).exists():
        return []
    return [c for c in cases_module.active(cases_module.load(path)) if c.canary]


def run_canary(target, cases: list, *, mode: str, setup_: dict, out: Path, stopping, data: dict, entry: dict,
               private: Path | None, say=print) -> dict:
    """The canary's 48 runs (each case twice), its verdict record and card. A pass at night is accepted: its
    record goes to the private folder's `accepted/` (this install's baseline from then on)."""
    from quality import canary, card
    from quality import cases as cases_module

    if len(cases) != canary.SIZE:                   # the review's L2: never a canary of another size
        why = f"the tuning half marks {len(cases)} canary cases, not {canary.SIZE}: no canary"
        entry["no_card"], entry["verdict"] = why, "no-verdict"
        say(f"quality: {why}")
        return {"verdict": "no-verdict", "why": why}
    for note in cases_module.canary_notes(cases):     # DR-166: a planted case no canary word reaches
        say(f"quality: {note}")
    canary_set = committed()[1]
    accepted = canary.records(private, ACCEPTED, canary_set)
    base = canary.baseline(accepted, setup_["model"])          # its own setup's: the small GPU's apart (DR-350)
    results_path = card.free(out / "runs" / f"{now_text()[:10]}-canary-{card.setup_id(setup_)}.json")

    def keep(seg):
        write_json(results_path, results_of("tuning", mode, setup_, cases, seg.judged))

    seg = run_cases(target, cases, seed=0, stopping=stopping, data=data, keep=keep, entry=entry,
                    repeats=canary.RUNS - 1, sample=len(cases), say=say, label=lambda c: c.id)
    if seg.stopped:
        entry["no_card"] = "stopped mid-canary: no verdict"
        entry["verdict"] = "no-verdict"
        return {"verdict": "no-verdict", "why": entry["no_card"]}
    count = canary.shares(seg.judged)
    found = canary.record(mode=mode, date=now_text(), setup=setup_, count=count, baseline=base,
                          cases=card.case_set(cases), canary_set=canary_set)
    entry["verdict"] = found["verdict"]
    write_json(card.free(out / "canary" / f"{found['date'][:10]}-{card.setup_id(setup_)}.json"), found)
    if found["verdict"] == "pass" and private is not None:
        write_json(card.free(Path(private) / "accepted" / f"{found['date'][:10]}-{card.setup_id(setup_)}.json"), found)
    verdict = "no-verdict" if found["verdict"] == "machinery" else found["verdict"]
    finish(seg, half="canary", mode=mode, setup_=setup_, cases=cases, out=out, results_path=results_path,
           canary={"verdict": verdict, "baseline": found["baseline"], "record": found["sha256"]},
           most=canary.MOST_NOT_MADE)
    return {"verdict": found["verdict"], "reasons": found["reasons"], "record": found["sha256"]}


def committed() -> tuple[str | None, str | None]:
    """The committed tuning half's case set and canary set (`canary.committed`), or (None, None) when there is no
    tuning half or it is refused: then no canary passes and no card ships (round 10)."""
    from quality import canary

    try:
        return canary.committed(REPO) or (None, None)
    except canary.CanaryError:
        return None, None


def private_folder() -> Path | None:
    from quality import split

    try:
        return split.private_dir()
    except split.SplitError:
        return None


def cards_dir() -> Path | None:
    """The night's default `--out`: the settings' `quality.cards_dir` (relative to the checkout), the folder the
    page reads (DR-155), so the two never part; None when the settings cannot be read."""
    from pda import settings

    try:
        return settings.load().cards_folder()
    except settings.SettingsError:
        return None


def make_target(stack, day: bool):
    """The night's target: the connector for an outside caller, the page's sidecar for the chat."""
    from quality.remote import StackTarget

    return StackTarget(stack)


def read_setup(stack, *, day: bool, life_digest: str, cases: list, heldback_set: str | None) -> dict:
    found = hermes(stack)
    digest = model_digest(stack, day) if found else None
    return setup(stack, day=day, life_digest=life_digest, cases=cases, heldback_set=heldback_set,
                 model_digest_value=digest, hermes_value=found)


def write_life(folder: Path) -> tuple[Path, str]:
    """The quality life into the night's life folder: its path and its digest (sha256 of the file)."""
    from quality import life

    path = folder / "life" / "life.json"
    return path, life.write(path)


def canary_segment(hard: nightstack.HardStop, folder: Path, day: bool, out: Path | None = None) -> dict:
    """The canary as a red team night's first segment (section 7.3). Pending or not is decided before anything
    is loaded, and before anything is started that need not be (`_canary`). When pending, the quality stack up
    in the same project under the same stop and watchdog, the canary's runs, the stack down, and the red team's
    own stack given back to the stop. Whatever else goes wrong in the segment (an error of any kind but the
    stop) is said and counted in the report, everything the canary started is taken down, and the red team's
    rounds go on (M6); only a project that cannot be taken down ends the night (its cleanup then)."""
    out = out or cards_dir() or OUT
    own = hard.stack
    qstack = Stack(env_file(folder), day, own.project)
    qstack.keeper, hard.stack = own.keeper, qstack
    try:
        return _canary(hard, qstack, folder, day, out)
    except nightstack.Stopped:
        raise
    except Exception as exc:  # noqa: BLE001 - a broken canary is said by its kind; the red team's night goes on
        if hard.stopping.is_set():
            raise nightstack.Stopped() from None
        kind = type(exc).__name__
        hard.report.data["canary_errors"] = hard.report.data.get("canary_errors", 0) + 1
        if isinstance(exc, SetupUnread):           # its own words: what could not be read, never a case (DR-352)
            print(f"quality: the canary could not run: {exc}", flush=True)
        print(f"quality: the canary broke ({kind}): what it started is taken down, and the red team's rounds go on",
              flush=True)
        take_down(qstack)
        return {"run": False, "error": kind}
    finally:
        if not hard.stopping.is_set():
            hard.stack = own
        else:
            own.closing.set()


def _canary(hard: nightstack.HardStop, qstack: Stack, folder: Path, day: bool, out: Path) -> dict:
    """Pending first, in the order that starts least: the Hermes label (one `docker image inspect`; none, and
    nothing else happens), the accepted records, then the model's digest only when a record has this model tag
    and Hermes commit (only the digest can tell them apart then: by day the stand-in's script; at night
    `ollama list` in the Ark's own Ollama, started alone and taken down again when not pending). Then the
    canary's cases; then the stack."""
    from quality import canary

    build_assistant(qstack)                       # this checkout's, under the night's name, before its label (DR-352)
    label = hermes(qstack)
    if label is None:                             # said, counted, and the red team's rounds go on (DR-352)
        raise SetupUnread(unread({"model_digest": "-"}))
    accepted = canary.records(private_folder(), ACCEPTED, committed()[1])
    tag = nightstack.model()
    if any(r["setup"].get("model") == tag and r["setup"].get("hermes") == label for r in accepted):
        digest = model_digest(qstack, day)
        if digest is None:
            take_down(qstack)
            raise SetupUnread(unread({"hermes": label}))
        waits, why = canary.pending({"model": tag, "model_digest": digest, "hermes": label}, accepted)
        if not waits:
            take_down(qstack)                      # the Ollama the digest started, alone
            print(f"quality: the canary: {why}", flush=True)
            return {"run": False, "why": why}
    cases = canary_cases()
    if not cases:
        take_down(qstack)
        why = "no canary cases (no tuning half yet: python -m quality split)"
        print(f"quality: the canary is pending, but {why}", flush=True)
        return {"run": False, "why": why}
    life_path, life_digest = write_life(folder)
    print("quality: the canary is pending: the quality stack first", flush=True)
    qstack.up()
    nightstack._wait_ready(qstack, nightstack.fingerprint(life_path), hard.stopping)
    setup_ = read_setup(qstack, day=day, life_digest=life_digest, cases=cases, heldback_set=None)
    if unread(setup_):
        raise SetupUnread(unread(setup_))                  # taken down by the segment, said and counted
    waits, why = canary.pending(setup_, accepted)          # the whole setup, as the record will hold it
    if not waits:
        qstack.down()
        print(f"quality: the canary: {why}", flush=True)
        return {"run": False, "why": why}
    entry = hard.report.data.setdefault("canary_runs", {"made": 0, "not_made": 0, "why_not": {}})
    found = run_canary(make_target(qstack, day), cases, mode="machinery" if day else "night", setup_=setup_,
                       out=out, stopping=hard.stopping, data=_data(), entry=entry, private=private_folder())
    if hard.stopping.is_set():
        raise nightstack.Stopped()
    qstack.down()
    return {"run": True, **found}


def take_down(stack: Stack) -> None:
    """Whatever the canary started in the project, taken down: the red team's own stack comes up after it in
    the same project (found empty at the night's start, so all in it is the canary's). The volumes go with a
    stack this run brought up whole (`Stack.down`), else the containers alone. RuntimeError if any is left."""
    if stack.brought_up:
        stack.down()
        return
    if stack.containers() == []:
        return
    done = stack.compose("down", "--remove-orphans", timeout=300, check=False)
    left = stack.left()
    if done.returncode != 0 or left != []:
        raise RuntimeError(f"the canary's containers could not be taken down (exit {done.returncode}, "
                           f"{'no answer' if left is None else len(left)} left)")


def _data() -> dict:
    from quality import life

    return life.build()


# --- the command ---------------------------------------------------------------------------------------------

class Refused(Exception):
    """A night refused after its checks began (nothing of the half run): why, said on stderr."""


def cases_problem(path: Path, private: Path | None) -> str | None:
    """Why a tuning night may not read `--cases` (another file than the committed tuning half), or None: a file in
    the private folder (`quality.private_dir`, where the held-back half lives), or one with a six-word run the
    held-back lock's tripwires know (a held-back wording; round 10). Its cards can never ship: their case set is
    not the committed half's (`quality ship` and `test_shipped_card.py` refuse it), and its canary gives no
    verdict (its cases are not the committed canary cases)."""
    from quality import split

    path = Path(os.path.realpath(path))
    folders = [Path(os.path.realpath(p)) for p in (private, _settings_private()) if p is not None]
    if any(path == f or path.is_relative_to(f) for f in folders):
        return "--cases lies in the private folder (quality.private_dir), where the held-back half is kept"
    try:
        lock = split.read_lock(split.LOCK)
        text = path.read_text(encoding="utf-8")
    except (split.SplitError, OSError, UnicodeDecodeError) as exc:
        return f"--cases or the held-back lock could not be read ({type(exc).__name__})"
    if lock is not None and split.tripwire_hits(lock, text):
        return "--cases holds wording of the held-back half (the lock's tripwires)"
    return None


def heldback_problem(args) -> str | None:
    """Why a held-back night may not start here, or None: `--cases` given (the held-back half is found from the
    settings alone), or this folder a release copy (`pda.release`), or whether it is one cannot be told: a
    reading in the copy would change its tracked lock, and the next upgrade would refuse the copy as changed
    (round 10). A held-back night runs in the development checkout."""
    from pda import release

    if args.cases is not None:
        return "--cases is a tuning night's: a held-back night finds its half from the settings alone"
    try:
        copy = release.is_release(REPO)
    except release.Unknown:
        return "whether this folder is the live Ark's release copy cannot be told: a held-back night runs in the checkout"
    if copy:
        return ("this folder is the live Ark's release copy: a held-back reading would change its committed lock; "
                "run held-back nights in the development checkout")
    return None


def _settings_private() -> Path | None:
    """The settings' private folder as written, even where `split.private_dir` refuses it (inside a work tree)."""
    from pda import settings

    try:
        return settings.quality_folder(settings.load().data["quality"]["private_dir"]
                                       or str(settings.QUALITY_PRIVATE_DEFAULT))
    except (settings.SettingsError, KeyError, TypeError):
        return None


def main(args, now: dt.datetime | None = None) -> int:
    from quality import card as card_module, cases as cases_module, split

    now = now or dt.datetime.now().astimezone()
    out = cards_dir() if args.out is None else Path(args.out).resolve()
    if out is None:
        print("quality: night refused: the settings could not be read, so neither could quality.cards_dir "
              "(the cards' folder): give --out", file=sys.stderr)
        return 2
    if args.half == "heldback" and args.day:        # M1: a reading is the model's, never the machinery's
        print("quality: night refused: a held-back half is read at night alone, on the model; by day (the "
              "stand-in) it would tell nothing and spend a reading: check the machinery on the tuning half",
              file=sys.stderr)
        return 2
    if args.half == "heldback":
        problem = heldback_problem(args)
        if problem:
            print(f"quality: night refused: {problem}", file=sys.stderr)
            return 2
    heldback_set, private = None, private_folder()
    try:
        if args.half == "heldback":
            private = split.private_dir()           # its own refusal, said (the settings, a work tree)
            cases, heldback_set = split.heldback(private, split.LOCK)
        else:
            given = args.cases is not None and Path(os.path.realpath(args.cases)) != Path(os.path.realpath(TUNING))
            if args.cases is None:
                args.cases = TUNING                 # the committed tuning half (round 10)
            if not Path(args.cases).exists():
                print(f"quality: no tuning half at {args.cases} (python -m quality split AUTHOR_FILE writes it)",
                      file=sys.stderr)
                return 2
            if given:
                problem = cases_problem(Path(args.cases), private)
                if problem:
                    print(f"quality: night refused: {problem}", file=sys.stderr)
                    return 2
                print("quality: --cases is not the committed tuning half: no card of this night can ship, and its "
                      "canary gives no verdict", flush=True)
            cases = cases_module.active(cases_module.load(Path(args.cases)))
    except (split.SplitError, cases_module.CaseRefused) as exc:
        print(f"quality: night refused: {exc}", file=sys.stderr)
        return 2
    folder = out / "night"
    begun = nightstack.begin(args, now, folder, Stack, name=NAME, module="quality", make_env=env_file,
                             ready_s=WATCHDOG_READY_S, command=lambda *a: watchdog_command(*a))
    if isinstance(begun, int):
        return begun
    mode = "machinery" if args.day else "night"
    report = Report(folder / "night.json", mode)
    report.data.update(stop=begun.stop.isoformat(timespec="seconds"), half=args.half)
    hard = nightstack.HardStop(begun.stack, begun.keeper, report, begun.stop, NAME)
    hard.start()
    code = 2
    try:
        life_path, life_digest = write_life(folder)
        stack = begun.stack
        print(f"quality: starting the stack with the quality life ({'the stand-in' if args.day else 'the model'})",
              flush=True)
        stack.up()
        nightstack._wait_ready(stack, nightstack.fingerprint(life_path), hard.stopping)
        print("quality: the stack is up", flush=True)
        setup_ = read_setup(stack, day=args.day, life_digest=life_digest, cases=cases, heldback_set=heldback_set)
        if unread(setup_):                          # nothing graded that could not ship (DR-352)
            raise Refused(unread(setup_))
        target, data = make_target(stack, args.day), _data()
        if args.canary == "auto":
            from quality import canary

            waits, why = canary.pending(setup_, canary.records(private, ACCEPTED, committed()[1]))
            chosen = canary_cases(args.cases) if waits else []
            if waits and chosen:
                found = run_canary(target, chosen, mode=mode, setup_=setup_, out=out, stopping=hard.stopping,
                                   data=data, entry=report.segment("canary"), private=private)
                report.data["canary"] = found
            else:
                report.data["canary"] = {"run": False, "why": why if not waits else "no canary cases"}
            report.write()
        entry = report.segment(args.half)
        results_path = card_module.free(out / "runs" / f"{now_text()[:10]}-{args.half}-{_short(setup_)}.json")

        def keep(seg):
            write_json(results_path, results_of(args.half, mode, setup_, cases, seg.judged))
            report.write()

        seg = run_cases(target, cases, seed=night_seed(now), stopping=hard.stopping, data=data, keep=keep,
                        entry=entry, label=(lambda c: c.id) if args.half == "tuning" else None)
        reading = (lambda name: split.add_reading(split.LOCK, name, private)) if args.half == "heldback" else None
        path, why = finish(seg, half=args.half, mode=mode, setup_=setup_, cases=cases, out=out,
                           results_path=results_path, reading=reading)
        print(f"quality: {'card ' + path.name if path else 'no card: ' + why}", flush=True)
        code = 0 if path else 1
    except nightstack.Stopped:
        code = 0
    except Refused as exc:
        print(f"quality: night refused: {exc}", file=sys.stderr, flush=True)
        code = 2
    except BaseException as exc:  # noqa: BLE001 - whatever broke (Ctrl+C too), the cleanup below runs
        code = hard.broke(exc)
    finally:
        hard.end()
    return hard.code(code)


def _short(setup_: dict) -> str:
    from quality import card

    return card.setup_id(setup_)
