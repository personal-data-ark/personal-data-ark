"""The tour, walked (docs/designs/install.md, section 8.2; Part 4.1, DR-200 to DR-208).

`python -m ark.install --agent tour` gives the tour one step at a time, from the tour manifest (`tour.py`, where
every word is), and keeps where it stands in `build/install/tour.json`. It never acts for the user (INS-16): it
names the page and the control and waits; it never reads the page's API, the gateway or the store, never reads a
made-up record, and asks Docker reads alone: the install's tie (`record.tie`: `compose ls`, `volume ls` and
`volume inspect` of `ark-demo`'s labelled volumes), then `compose ps` of the line, to see whether this install's demo is
running, every service of it, and whether Funnel is in its line (DR-204). It prints no secret and no personal
value (INS-5): a step's words are fixed text, and the only value from this install is the demo page's address on
127.0.0.1.

The controls (section 8.2):
    tour              marks the step it gave in order done and gives the next; a mock AI step only once its
                      verdicts passed since it was given, else it gives it again (`tour.step-unfinished`, DR-325);
                      after `--end`, after a step given aside (`--step`, or `--repeat` of another), or more than
                      RESUME_AFTER after the step was given ("stop, later" runs nothing), gives that step again, as
                      resumed (DR-207); on the end step, it finishes
    tour --step ID    gives that step aside, a skipped or a passed-over one included: it is not marked done
    tour --repeat ID  gives it again, from its start; the next `tour` marks it done (a mock AI step once its
                      verdicts pass) and gives back the step the tour stood at
    tour --skip ID    marks it skipped (offered again only by --step); skipping the current step gives the next
    tour --list       every step, its state and what it needs
    tour --reset      clears tour.json alone
    tour --end        the closing words from what was found, and with Funnel on its reminder; the next `tour`
                      resumes at the step
A step whose needs this install does not have is passed over and said (`tour.needs`), never failed.
"""

from __future__ import annotations

import datetime
import json
import os
from pathlib import Path

from pda.install import engine, manifest, record, start, tour

FORMAT = "personal-data-ark/install-tour/1"
STATES = ("done", "skipped", "passed")
# "Stop, later" runs nothing (section 8.2), so the engine tells "next time" from the time since the step was given:
# a `tour` within this of it goes on, a later one resumes at it (DR-207). A step rarely holds the user this long;
# when it does, the step is given again, which loses nothing.
RESUME_AFTER = datetime.timedelta(minutes=30)


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def path_of(clone: engine.Clone) -> Path:
    return clone.install / "tour.json"


# --- tour.json ----------------------------------------------------------------------------------------------------

def fresh() -> dict:
    return {"format": FORMAT, "manifest": tour.TOUR_VERSION, "current": None, "done": [], "skipped": [],
            "passed": [], "paused": False, "given": None, "aside": None, "aside_given": None, "repeat": None}


def read(clone: engine.Clone) -> tuple[dict, bool]:
    """(the state, whether tour.json was there). Refusal when it is there and cannot be used. A step renamed since
    is carried under its new id; a removed or unknown one is dropped."""
    path = path_of(clone)
    try:
        text = path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return fresh(), False
    except (OSError, UnicodeDecodeError) as exc:
        raise engine.Refusal("tour.unreadable", why=f"it cannot be read ({type(exc).__name__})") from None
    try:
        data = json.loads(text)
    except (ValueError, RecursionError, MemoryError):    # not JSON, or nested past what the parser can hold
        raise engine.Refusal("tour.unreadable", why="it is not JSON") from None
    if not (isinstance(data, dict) and data.get("format") == FORMAT and isinstance(data.get("manifest"), int)):
        raise engine.Refusal("tour.unreadable", why="it is not the tour's state")
    if data["manifest"] > tour.TOUR_VERSION:
        raise engine.Refusal("tour.unreadable", why=f"it was written by a newer tour ({data['manifest']})")

    def ids(value) -> list[str]:
        out = []
        for each in value if isinstance(value, list) else []:
            each = tour.RENAMED.get(each, each) if isinstance(each, str) else None
            if each in tour.BY_ID and each not in out:
                out.append(each)
        return out

    state = fresh()
    state["manifest"] = data["manifest"]
    for name in STATES:
        state[name] = ids(data.get(name))
    current = data.get("current")
    current = tour.RENAMED.get(current, current) if isinstance(current, str) else None
    state["current"] = current if current in tour.BY_ID else None
    state["paused"] = data.get("paused") is True
    given = data.get("given")
    state["given"] = given if isinstance(given, str) else None
    aside = data.get("aside")
    aside = tour.RENAMED.get(aside, aside) if isinstance(aside, str) else None
    state["aside"] = aside if aside in tour.BY_ID else None
    state["aside_given"] = data.get("aside_given") if isinstance(data.get("aside_given"), str) else None
    again = data.get("repeat")
    again = tour.RENAMED.get(again, again) if isinstance(again, str) else None
    state["repeat"] = again if again in tour.BY_ID and again == state["aside"] else None
    return state, True


def write(clone: engine.Clone, state: dict) -> None:
    """Put in place whole; the tour's version is the engine's from now on."""
    out = {"format": FORMAT, "manifest": tour.TOUR_VERSION, "current": state["current"],
           **{name: list(state[name]) for name in STATES}, "paused": bool(state["paused"]),
           "given": state.get("given"), "aside": state.get("aside"), "aside_given": state.get("aside_given"),
           "repeat": state.get("repeat")}
    path = path_of(clone)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = path.with_name(path.name + ".new")
        new.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
        os.replace(new, path)
    except OSError as exc:
        raise engine.Refusal("tour.unreadable", why=f"it cannot be written ({type(exc).__name__})") from None


# --- what this install has --------------------------------------------------------------------------------------

def chosen_of(draft: engine.Draft) -> dict:
    """Every asked question's value: as last applied, else the draft's answers over the plain defaults (never the
    GPU check: the tour asks nothing of the machine)."""
    return dict(draft.applied) if draft.applied is not None else engine.values(draft.answers, manifest.Facts())


def card_shipped(clone: engine.Clone) -> bool:
    """Whether the demo ships a model quality card: a `.json` file in the repository's demo/quality/cards/ or
    demo/quality/small-gpu/cards/, the folders the page reads in demo mode (web/quality.py, DEMO; the page shows
    the other model's card, and says so, when the running model's ships none: DR-350). Repository files alone,
    never a record (DR-346)."""
    shipped = Path(clone.root) / "demo" / "quality"
    for cards in (shipped / "cards", shipped / "small-gpu" / "cards"):
        try:
            if any(p.suffix == ".json" and p.is_file() for p in cards.iterdir()):
                return True
        except OSError:
            continue
    return False


def missing(step: tour.Step, chosen: dict) -> list[str]:
    """The step's needs this install does not have."""
    have = {"demo.page": bool(chosen.get("demo.page")),
            "tour.mock_ai": bool(chosen.get("tour.mock_ai")) and not chosen.get("connect.funnel"),
            "assistant": chosen.get("machine.assistant") not in (None, "none"),
            "quality.card": bool(chosen.get("quality.card"))}
    return [n for n in step.needs if not have.get(n, False)]


_NEEDS_MOCK_AI = tour.Step("", "", None, (), needs=("tour.mock_ai",))


class Demo:
    """What Docker's reads say of this install's `ark-demo`: `running` (every service of the line running; None when
    Docker could not be asked) and `funnel` (the Funnel override in its line; None when that could not be told)."""

    def __init__(self, running: bool | None, funnel: bool | None, why: str = ""):
        self.running, self.funnel, self.why = running, funnel, why

    @property
    def found(self) -> str:
        """What the end step says of it: a key of tour.END_DEMO."""
        if self.running is None:
            return "unknown"
        if not self.running:
            return "down"
        return "funnel" if self.funnel else "loopback"


def demo(clone: engine.Clone, chosen: dict, loaded=None) -> Demo:
    """Docker's reads alone (INS-16, DR-204): the tie as `start` holds it (`record.tie`: the record, the compose
    files and every labelled volume), then `compose ps` of the line. Refusal when `ark-demo` is not this install's."""
    if record.renamed(clone.root):
        raise engine.Refusal("install.renamed", old=record.OLD_PROJECT)       # DR-361
    ours, why, seen = record.tie(clone.root)
    if seen is None and why.startswith("cannot tell"):
        return Demo(None, None, f"Docker could not be asked ({why.removeprefix('cannot tell: ')})")
    if not ours or seen is None:
        raise engine.Refusal("install.not-ours", project=record.PROJECT, why=why)
    if not seen.listed:
        return Demo(False, False, "compose lists no ark-demo")
    funnel = any(Path(f).name == Path(start.FUNNEL).name for f in record._config_files(seen.listed))
    ln = start.line({**chosen, "connect.funnel": True} if funnel else chosen, loaded)
    try:
        states = {c["service"]: c["state"] for c in start.states(clone, ln, start.compose_env())}
    except record.Unknown as exc:
        return Demo(None, funnel, f"Docker could not be asked ({exc})")
    down = [s for s in ln.services if states.get(s) != "running"]
    if down:
        return Demo(False, funnel, f"compose lists ark-demo with {', '.join(down)} not running")
    return Demo(True, funnel)


def _reminder(say: str) -> dict:
    """One of Funnel's reminders, with `connect --off funnel` once that is built (Part 6.1), else the part that
    builds it (DR-205)."""
    built = tour.FUNNEL_OFF_BUILT
    return {"code": "connector.funnel-on", "say": say, "by": "agent", "run": tour.FUNNEL_OFF if built else None,
            "built": built, "part": None if built else tour.FUNNEL_OFF_PART}


def reminders(seen: Demo) -> list[dict]:
    """Funnel's reminder while its override is in the line (FUNNEL_CLOSE, or FUNNEL_DOWN while the demo is down),
    FUNNEL_UNKNOWN when that could not be told; nothing while it is off (INS-31)."""
    if seen.funnel is False:
        return []
    return [_reminder(tour.FUNNEL_UNKNOWN if seen.funnel is None else tour.FUNNEL_DOWN if seen.running is False
                      else tour.FUNNEL_CLOSE)]


def set_up_reminder() -> dict:
    """The reminder `start` gives the moment Funnel is set up (FUNNEL_FOR_DEMO, section 4.4; DR-222)."""
    return _reminder(tour.FUNNEL_FOR_DEMO)


def reminders_found(said: list[dict]) -> list:
    """The `later.part` finding a reminder brings while `connect --off funnel` is not built."""
    if not said or tour.FUNNEL_OFF_BUILT:
        return []
    return [("later.part", {"what": "closing Funnel (connect --off funnel)", "part": tour.FUNNEL_OFF_PART})]


# --- a step, as the guide is given it ---------------------------------------------------------------------------

def _python() -> str:
    return ".venv\\Scripts\\python" if os.name == "nt" else ".venv/bin/python"


def mock_ai_of(step: tour.Step) -> dict | None:
    if not step.mock_ai:
        return None
    window = tour.MOCK_AI_PAGE.replace("python", _python(), 1)     # the Python `prepare` names, for both (DR-208)
    # the user's window serves the mock AI's page; the guide never runs the mock AI: it reads the step's verdicts
    # with `--last --json --step`, which runs nothing and opens no connection (section 9.1, rule 5; DR-330)
    verdicts = tour.NARRATE_LAST.format(step=step.mock_ai).replace("python", _python(), 1)
    return {"step": step.mock_ai, "window": window, "verdicts": verdicts, "by": "user",
            "say": tour.WORDS["mock_ai_window"]}


def instead(lacking: list[str]) -> tuple[str, list[str]]:
    """What is said in place of a step this install cannot show, and, without the mock AI, the connect options'
    explanations, so the user's own AI can play the caller (section 8.2)."""
    if "tour.mock_ai" in lacking:
        return tour.WORDS["without_mock_ai"], [f"{tour.AGENT} explain connect.local",
                                               f"{tour.AGENT} explain connect.funnel"]
    return tour.WORDS["passed_over"].format(needs=", ".join(tour.NEEDS[n] for n in lacking)), []


def given(step: tour.Step, chosen: dict, state: dict, addresses: dict, seen: Demo,
          found: list, repeat: bool = False) -> dict:
    """The step's data, and its findings (what a later part builds, what it needs) appended to `found`."""
    page = addresses.get("page") or "http://127.0.0.1:7403"
    lacking = missing(step, chosen)
    pages = [k for k in (step.page, *step.also) if k]
    out = {
        "id": step.id, "title": step.title,
        "number": [s.id for s in tour.STEPS].index(step.id) + 1, "of": len(tour.STEPS),
        "page": step.page, "pages": [{"key": k, "name": tour.PAGE_NAMES[k], "address": f"{page}/#/{k}"}
                                     for k in pages],
        "scenarios": list(step.scenarios),
        "user_does": step.user_does.format(page=page), "by": "user", "say": tour.WORDS["by_user"],
        "explain": tour.end_explain(seen.found) if step.id == "end" else step.explain,
        "story": step.story or None,
        "notes": [step.standin] if step.standin and chosen.get("machine.assistant") == "standin" else [],
        "docs": list(step.docs), "topics": list(step.topics),
        "pictures": [{"text": pic.text, "image": pic.image, "alt": pic.alt}
                     for pic in tour.STEP_PICTURES.get(step.id, ())],          # DR-380
        "mock_ai": None, "available": not lacking, "needs": list(step.needs),
        "missing": [tour.NEEDS[n] for n in lacking], "instead": None,
        "new": step.since > state["manifest"], "repeat": repeat,
        "waits_for": tour.WORDS["told"] if not pages and not step.mock_ai and step.id != "connect"
        else tour.WORDS["waits_mock_ai"] if step.mock_ai else tour.WORDS["waits_user"],
        "commands": {},
    }
    if step.alone and "tour.mock_ai" in missing(_NEEDS_MOCK_AI, chosen):
        out["notes"].append(step.alone)
    if step.id == "sign-in":
        out["notes"].append(tour.SIGN_IN_FAILS)        # the connector's four outcomes and their fixes (DR-346)
    if repeat:
        out["notes"].append(tour.WORDS["repeat"])
    if lacking:
        found.append(("tour.needs", {"step": step.id, "needs": ", ".join(tour.NEEDS[n] for n in lacking)}))
        out["instead"], offer = instead(lacking)
        if offer:
            out["commands"]["connect"] = offer
    else:
        out["mock_ai"] = mock_ai_of(step)
    if step.id == "connect":
        out["commands"]["questions"] = tour.CONNECT_QUESTIONS
        out["commands"]["explain"] = [f"{tour.AGENT} explain connect.local", f"{tour.AGENT} explain connect.funnel"]
        if seen.funnel:
            out["notes"].append(tour.FUNNEL_FOR_DEMO)
    if step.id == "end":
        out["commands"]["come_back"] = {"run": tour.COME_BACK, "by": "agent", "say": tour.WORDS["come_back"]}
        out["commands"]["undo"] = list(tour.UNDO)
        if chosen.get("tour.mock_ai"):
            out["commands"]["sign_out"] = {"run": tour.NARRATE_SIGN_OUT.replace("python", _python(), 1),
                                           "by": "agent", "say": tour.WORDS["sign_out"]}
        # what answers on this computer now: nothing is said of a demo that is down or could not be asked
        out["addresses"] = {k: v for k, v in addresses.items() if v} if seen.running else {}
    for what, part in tour.LATER.get(step.id, ()):
        found.append(("later.part", {"what": what, "part": part}))
    return out


# --- the mock AI's verdicts gate its steps (DR-325) ------------------------------------------------------------------

# A verdict kept this long before the step was given still counts for it (the clocks are this computer's own).
VERDICT_SLACK_S = 5
SIGN_IN_CODES = ("narrate.signed-out", "narrate.lapsed", "narrate.declined")


def _stamp(value) -> float | None:
    try:
        at = datetime.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return at.timestamp() if at.tzinfo is not None else None


def gated(step: tour.Step, chosen: dict) -> bool:
    """Whether the step is held to the mock AI's verdicts: it has a mock AI part, and this install shows it."""
    return bool(step.mock_ai) and not missing(step, chosen)


def unfinished(clone: engine.Clone, step: tour.Step, given_at) -> tuple[str, str | None] | None:
    """None when the mock AI's verdicts for the step passed since it was given; else what they say (in words, from
    their own finding) and the finding's code. Read through `narrate.verdicts_of` alone, so the gate holds however
    the verdicts come to be kept (the window's last.json today; a page of the mock AI later)."""
    from demo import narrate
    from pda.install import codes

    v = narrate.verdicts_of(clone, step.mock_ai)
    since = _stamp(given_at)
    # older than the step's giving: an earlier attempt's (a source that keeps no time is held to its state alone)
    fresh = v.at is None or since is None or v.at >= since - VERDICT_SLACK_S
    if v.state == "passed" and fresh:
        return None
    if v.state == "none" or (v.state != "in-progress" and not fresh):
        return tour.WORDS["verdict_missing"], None
    said = codes.finding(v.code, **v.values)["message"] if v.code else v.state
    return said, v.code


def held(clone: engine.Clone, step: tour.Step, given_at, r) -> bool:
    """Whether the step is held back by its verdicts; when it is, said (`tour.step-unfinished`, exit 1), with the
    sign-in step named first when the verdicts say the mock AI is not signed in."""
    why = unfinished(clone, step, given_at)
    if why is None:
        return False
    said, code = why
    r.add("tour.step-unfinished", step=step.id, verdict=said, repeat=f"{tour.AGENT} tour --repeat {step.id}",
          skip=f"{tour.AGENT} tour --skip {step.id}")
    if code in SIGN_IN_CODES and step.mock_ai != "sign-in":
        r.add("tour.sign-in-first", step=step.id, run=f"{tour.AGENT} tour --repeat sign-in")
    r.exit = 1
    return True


def signed_out(clone: engine.Clone, step: tour.Step, chosen: dict) -> bool:
    """A mock AI step past sign-in, given while the mock AI holds no sign-in (its tokens' file is not there: its
    presence alone, as doctor's `mockai.signed-out`, never its contents)."""
    from demo import narrate

    return gated(step, chosen) and step.mock_ai != "sign-in" and not narrate.tokens_path(clone).exists()


def controls(step_id: str | None, topic: str | None) -> list[dict]:
    return [{"says": says, "run": run.format(step=step_id or "STEP", topic=topic or "TOPIC") or None}
            for says, run in tour.CONTROLS]


def listed(state: dict, chosen: dict) -> list[dict]:
    out = []
    for s in tour.STEPS:
        lacking = missing(s, chosen)
        mark = ("current" if s.id == state["current"] else
                next((name for name in STATES if s.id in state[name]), None) or
                ("needs" if lacking else "pending"))
        out.append({"id": s.id, "title": s.title, "state": mark, "needs": list(s.needs),
                    "missing": [tour.NEEDS[n] for n in lacking], "new": s.since > state["manifest"]})
    return out


def _resumes(state: dict, now: datetime.datetime) -> bool:
    """Whether a plain `tour` gives the step it stands at again rather than going past it (section 8.2: "stop"
    runs nothing, and `tour` next time resumes at the current step): after `--end`, after a step given aside, or
    more than RESUME_AFTER after the step was given (DR-207). A step already done is gone past."""
    current = state["current"]
    if not current or current == "end":   # the closing words were given: the next `tour` finishes (DR-325)
        return False
    if state["paused"]:
        return True
    if current in state["done"]:
        return False
    if state["aside"] and state["aside"] != current:
        return True
    try:
        given = datetime.datetime.fromisoformat(state["given"])
    except (TypeError, ValueError):
        return True                      # not told when: given again, which loses nothing
    if given.tzinfo is None:
        return True
    return now - given > RESUME_AFTER


def _mark_done(state: dict, step_id: str) -> None:
    if step_id not in state["done"]:
        state["done"].append(step_id)
    state["skipped"] = [s for s in state["skipped"] if s != step_id]


def next_of(state: dict, chosen: dict, passed: list) -> tour.Step | None:
    """The first step neither done nor skipped whose needs this install has; the ones passed over on the way are
    marked and listed in `passed`."""
    for s in tour.STEPS:
        if s.id in state["done"] or s.id in state["skipped"]:
            continue
        if missing(s, chosen):
            if s.id not in state["passed"]:
                state["passed"].append(s.id)
                passed.append(s)
            continue
        return s
    return None


# --- the command --------------------------------------------------------------------------------------------------

def run(args, clone: engine.Clone, draft: engine.Draft, current: engine.SettingsFile, r) -> None:
    """`tour` and its controls: r.data is the step given (or the list), r.found its findings."""
    flags = [name for name in ("list", "step", "skip", "repeat", "reset", "end") if getattr(args, name, None)]
    if len(flags) > 1:
        raise engine.Refusal("refused.bad-argument", command="tour",
                             why=f"one control at a time: --{flags[0]} and --{flags[1]} were both given")
    for name in ("step", "skip", "repeat"):
        value = getattr(args, name, None)
        if value is not None and value not in tour.BY_ID:
            raise engine.Refusal("refused.bad-argument", command="tour",
                                 why=f"no step of that name; the steps are {', '.join(tour.BY_ID)}")
    chosen = {**chosen_of(draft), "quality.card": card_shipped(clone)}
    control = flags[0] if flags else "next"
    if control == "reset":
        path = path_of(clone)
        had = path.exists()
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise engine.Refusal("tour.unreadable", why=f"it cannot be removed ({type(exc).__name__})") from None
        r.data = {"reset": had, "next": f"{tour.AGENT} tour"}
        return
    state, existed = read(clone)
    if control == "list":
        r.data = {"steps": listed(state, chosen), "current": state["current"], "controls": controls(None, None),
                  "next": f"{tour.AGENT} tour"}
        return
    seen = demo(clone, chosen, current.loaded)
    if seen.funnel:              # Funnel replaces the mock AI's connector (section 8.3): its steps are said
        chosen = {**chosen, "connect.funnel": True}
    addresses = start.line(chosen, current.loaded).addresses()      # after Funnel: no connector on loopback then
    if control == "end":
        found: list = []
        step = given(tour.BY_ID["end"], chosen, state, addresses, seen, found)
        said = reminders(seen)
        r.found += [f for f in found if f[0] == "later.part"] + reminders_found(said)
        r.data = {"step": step, "reminders": said, "current": state["current"],
                  "controls": controls(state["current"], None), "next": f"{tour.AGENT} tour"}
        if existed:
            state["paused"] = True
            write(clone, state)
        return
    if not seen.running:
        raise engine.Refusal("tour.demo-down", exit=1, why=seen.why or tour.WORDS["demo_down"])
    passed: list = []
    resumed, repeat, kept = False, control == "repeat", False     # kept: a step held back by its verdicts
    stood = False       # back at the step the tour stood at, after another was skipped or repeated: its time stays
    now = _now()
    if control in ("step", "repeat"):
        # given aside: never marked done by it (DR-207); the tour still stands where it stood
        target = tour.BY_ID[getattr(args, control)]
        state["aside"] = target.id
        state["aside_given"] = now.isoformat()
        state["repeat"] = target.id if control == "repeat" and target.id != state["current"] else None
        if target.id == state["current"]:
            state["given"] = now.isoformat()
    else:
        if control == "skip":
            skipped = args.skip
            if skipped not in state["skipped"]:
                state["skipped"].append(skipped)
            state["done"] = [s for s in state["done"] if s != skipped]
            stood = state["current"] not in (None, skipped)
            target = tour.BY_ID[state["current"]] if stood else next_of(state, chosen, passed)
        elif state.get("repeat") and state["aside"] == state["repeat"]:
            again = tour.BY_ID[state["repeat"]]
            if gated(again, chosen) and held(clone, again, state.get("aside_given"), r):
                target, repeat, kept = again, True, True    # given again; the tour still stands where it stood
            else:
                _mark_done(state, again.id)
                target = tour.BY_ID[state["current"]] if state["current"] else next_of(state, chosen, passed)
                resumed = stood = target is not None and target.id == state["current"]
        elif _resumes(state, now):
            target, resumed = tour.BY_ID[state["current"]], True
            # A mock AI step finished in the pause is done: giving it again would stamp it anew, and the gate would
            # then take its verdicts for an earlier attempt's (DR-394)
            if (gated(target, chosen) and _stamp(state["given"]) is not None
                    and unfinished(clone, target, state["given"]) is None):
                _mark_done(state, target.id)
                target, resumed = next_of(state, chosen, passed), False
        else:
            current_step = tour.BY_ID[state["current"]] if state["current"] else None
            if (current_step is not None and current_step.id not in state["done"] and gated(current_step, chosen)
                    and held(clone, current_step, state["given"], r)):
                target, kept = current_step, True     # not marked done: its verdicts did not pass (DR-325)
            else:
                if state["current"] and state["current"] not in state["done"]:
                    _mark_done(state, state["current"])
                target = next_of(state, chosen, passed)
        if not kept:
            state["aside"], state["aside_given"], state["repeat"] = None, None, None
            if not stood:        # stamped anew, verdicts that passed since it was given would not count (DR-394)
                state["given"] = now.isoformat() if target is not None else None
    state["paused"] = False
    passed_over = []
    for s in passed:
        lacking = missing(s, chosen)
        r.add("tour.needs", step=s.id, needs=", ".join(tour.NEEDS[n] for n in lacking))
        words, offer = instead(lacking)
        passed_over.append({"id": s.id, "title": s.title, "missing": [tour.NEEDS[n] for n in lacking],
                            "explain": s.explain, "instead": words, "connect": offer})
    if target is None:
        state["current"] = None
        write(clone, state)
        r.add("tour.finished")
        said = reminders(seen)
        r.found += reminders_found(said)
        r.data = {"step": None, "passed_over": passed_over, "reminders": said,
                  "done": list(state["done"]), "skipped": list(state["skipped"]),
                  "controls": controls(None, None), "next": None}
        return
    if control not in ("step", "repeat") and not (repeat and state.get("repeat") == target.id):
        state["current"] = target.id
    write(clone, state)
    found = []
    step = given(target, chosen, state, addresses, seen, found, repeat=repeat)
    if resumed:
        step["notes"].append(tour.WORDS["resumed"])
    if signed_out(clone, target, chosen):
        r.add("tour.sign-in-first", step=target.id, run=f"{tour.AGENT} tour --repeat sign-in")
        step["notes"].append(tour.WORDS["signed_out"])
    said = reminders(seen) if target.funnel_reminder else []
    r.found += found + reminders_found(said)
    r.data = {"step": step, "passed_over": passed_over, "resumed": resumed,
              "reminders": said,
              "done": list(state["done"]), "skipped": list(state["skipped"]),
              "controls": controls(target.id, target.topics[0] if target.topics else None),
              "next": f"{tour.AGENT} tour"}
