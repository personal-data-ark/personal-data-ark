"""The terminal wizard, `change ID`, and the terminal's half of `adopt` and `restore` (docs/designs/install.md,
sections 4.00, 5.3 and 5.7, scenario T; Part 8.1, DR-254 to DR-257).

**A second driver of the same engine.** The wizard asks in the terminal what an agent asks in conversation, and
it does so through the agent's own subcommands, run in process by `dispatch` (`pda.install.__main__`): `plan`,
`questions`, `explain`, `answer`, `apply`, `secrets`, `start` and `tour`, each with its gate, its checks and every
refusal it has on the command line. It holds no rule, writes no file and validates no answer of its own; it turns
what the person types into `answer ID=VALUE` and prints each envelope in words. So the same answers make the same
bytes, whichever driver gave them (INS-4), and nothing the agent's path refuses is let through here.

- **The orientation first, every run** (section 4.00, INS-35): its four parts from `pda.install.tour`'s
  `ORIENTATION`, then "Ready to start, or would you like to hear more first?"; "more" gives one topic at a time,
  each quoted from the docs. Nothing is checked, asked, run or written until the person says ready, which is
  recorded as `answer orientation.done=true`, the agent's own step.
- **The opt-in and the preflight**: `plan`'s what-it-will-and-won't-touch, its rules and its checks, then a yes.
- **Each stage in order**: its words, each question's explanation, its default and why, and the value now; the
  advanced ones on request. An option that needs its explanation's ack (`connect.local`, `connect.funnel`) is
  explained first by `explain`, the agent's own (what it does, what it exposes in full, how to undo it), and its
  answer carries the ack `explain` handed out (INS-21).
- **Never a secret, never a personal value said back.** The one secret is typed into Part 6's own prompt alone
  (`secrets`, without echo); a key typed at a question is refused by `answer` and not repeated. A value of the
  person's own (`tunnel.tailnet`, the connector's name) is never printed: once given it is shown as "given".
- **Then apply, the secret, start and the tour's first step**, each after the person's yes.

The wizard needs a terminal: without one `python -m ark.install` refuses (`refused.no-terminal`), and so does
`change`. In agent mode there is no wizard: `--agent` alone is `plan`, and an agent runs `answer`, `apply` and
`start` in place of `change`.
"""

from __future__ import annotations

import sys
import textwrap
from typing import Callable

from pda.install import engine, manifest, tour

WIDTH = 100
PERSON = "python -m ark.install"          # the person's own commands, said as theirs
Dispatch = Callable[[list], dict]


class Stopped(Exception):
    """The person stopped (end of input, or Ctrl-C): what was answered stays in the draft."""


class Terminal:
    """The person's terminal: words out (stdout, or stderr when --json keeps stdout for the envelope), lines in."""

    def __init__(self, out=None, stdin=None):
        self.out = out if out is not None else sys.stdout
        self.stdin = stdin

    def say(self, text: str = "", indent: str = "", wrap: bool = True) -> None:
        """Words, wrapped; a passage quoted from the docs (`wrap=False`) keeps its own lines."""
        if not text:
            print(file=self.out)
            return
        for para in text.split("\n"):
            if not wrap:
                print(f"{indent}{para}".rstrip(), file=self.out)
                continue
            print(textwrap.fill(para, WIDTH, initial_indent=indent, subsequent_indent=indent) if para else "",
                  file=self.out)

    def ask(self, prompt: str) -> str:
        self.out.write(prompt)
        self.out.flush()
        stdin = self.stdin if self.stdin is not None else sys.stdin
        try:
            line = stdin.readline()
        except KeyboardInterrupt:
            raise Stopped() from None
        if not line:
            raise Stopped()
        return line.rstrip("\r\n")

    def yes(self, question: str, default: bool) -> bool:
        hint = "Y/n" if default else "y/N"
        while True:
            said = self.ask(f"{question} [{hint}] ").strip().lower()
            if not said:
                return default
            if said in ("y", "yes"):
                return True
            if said in ("n", "no"):
                return False
            self.say("Please answer yes or no.")

    def findings(self, env: dict, quiet: tuple = ()) -> None:
        """An envelope's findings in words, as `python -m ark.install COMMAND` prints them for a person."""
        for f in env["findings"]:
            if f["code"] in quiet:
                continue
            self.say(f"{f['level']}: {f['message']}")
            if f["fix"]:
                self.say(f"fix ({f['fix']['by']}): {f['fix'].get('run') or f['fix'].get('say')}", indent="  ")


# --- the orientation (section 4.00) -----------------------------------------------------------------------------

def orientation(term: Terminal) -> None:
    """The four parts, then the question; "more" gives one topic at a time from the docs. Returns on ready;
    Stopped otherwise. Nothing is run or written here."""
    from pda.install import docs

    o = tour.ORIENTATION
    term.say("The Personal Data Ark's demo installer")
    term.say()
    for part in o.parts:
        term.say(part.title)
        term.say(part.text, indent="  ")
        if part.picture:                                  # its text as it is, never wrapped (DR-271)
            term.say()
            term.say(part.picture.text, indent="  ", wrap=False)
        term.say()
    more = list(o.more)
    while True:
        said = term.ask(f"{o.ask} [ready/more] ").strip().lower()
        if said in ("ready", "r", "start", "yes", "y"):
            return
        if said in ("more", "m"):
            if not more:
                term.say("That is all there is to hear first. Type ready when you are.")
                continue
            topic = more.pop(0)
            term.say()
            term.say(topic.title)
            for p in topic.passages:
                term.say(docs.passage_text(p), indent="  ", wrap=False)
                term.say(f"(from {p.path}, \"{p.heading}\")", indent="  ")
            term.say()
            continue
        term.say("Type ready to start, or more to hear more first.")


def opt_in(term: Terminal, plan: dict) -> None:
    steps = plan["data"].get("steps") or []
    o = next((s for s in steps if s.get("kind") == "opt-in"), None)
    if not o:
        return
    term.say()
    term.say("What this installer will touch:")
    for each in o["will_touch"]:
        term.say(f"- {each}", indent="  ")
    term.say("What it will never touch:")
    for each in o["will_not_touch"]:
        term.say(f"- {each}", indent="  ")


# --- one question -------------------------------------------------------------------------------------------------

def _shown(value) -> str:
    if value is None:
        return "null (empty)"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ",".join(str(v) for v in value) or "(none)"
    return str(value)


def _typed(q: dict, said: str) -> str | None:
    """What the person typed as the answer's text on the command line, or None when it is not of the kind (the
    engine checks the rest)."""
    text = said.strip()
    if q["kind"] == "bool":
        low = text.lower()
        return {"y": "true", "yes": "true", "true": "true", "n": "false", "no": "false", "false": "false"}.get(low)
    if q["kind"] == "choice":
        return text if text in q["choices"] else None
    if q["kind"] == "int":
        return text if text.lower() == "null" or text.lstrip("-").isdigit() else None
    return text


def _cli(value) -> str:
    """A value the person kept (the default, or the one now) as `answer` takes it on its command line."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ",".join(value)
    return str(value)


def _hint(q: dict) -> str:
    return {"bool": "yes/no", "int": "a whole number, or null", "text": "text, or null",
            "list": "names, separated by commas"}.get(q["kind"], "/".join(q["choices"]) or "a value")


def ask_one(term: Terminal, dispatch: Dispatch, q: dict, draft: engine.Draft) -> None:
    """Explain one question, ask it, and answer it through `answer` until the engine takes the answer."""
    term.say()
    term.say(f"{q['id']}{' (advanced)' if q['advanced'] else ''}")
    ack: list = []
    if q["needs_ack"]:
        # the agent's own explanation, whole, and the ack it hands out for this draft (INS-21, DR-232)
        told = dispatch(["explain", q["id"]])
        if told["exit"] != 0:
            term.findings(told)
            raise Stopped()
        data = told["data"]
        term.say(data["text"], indent="  ")
        term.say("What it exposes:", indent="  ")
        term.say(data["exposes"], indent="    ", wrap="\n" not in data["exposes"])
        term.say("How to undo it:", indent="  ")
        term.say(data["undo"], indent="    ")
        ack = ["--ack", data["ack"]] if data.get("ack") else []
    else:
        term.say(q["explain"], indent="  ")
    if q["docs"]:
        term.say("More in: " + ", ".join(q["docs"]), indent="  ")
    given = q["id"] in draft.answers
    if q["personal"]:
        # the person's own value: never printed, said to be given (section 6.3)
        if given and draft.answers[q["id"]] is not None:
            default_words, keep = "keep what you gave", _cli(draft.answers[q["id"]])
        elif q["current"] == "given":
            default_words, keep = "type it again: the draft no longer holds it", None
        else:
            default_words, keep = _shown(q["default"]), _cli(q["default"])
    else:
        value = draft.answers[q["id"]] if given else q["current"] if q["current"] is not None else q["default"]
        keep = _cli(value)
        default_words = _shown(value)
        if q.get("default_why") and not given and q["current"] is None:
            term.say(f"Default: {_shown(q['default'])}: {q['default_why']}", indent="  ")
    while True:
        said = term.ask(f"{q['id']} ({_hint(q)}) [Enter: {default_words}] ")
        if said.strip() == "":
            if keep is None:
                term.say("There is nothing to keep here: please type a value.", indent="  ")
                continue
            text = keep
        else:
            text = _typed(q, said)
            if text is None:
                term.say(f"Please type {_hint(q)}.", indent="  ")
                continue
        done = dispatch(["answer", f"{q['id']}={text}", *ack])
        text = said = ""
        term.findings(done)
        if done["exit"] == 0:
            return
        if done["exit"] == 2 and any(f["code"] in ("refused.orientation", "refused.release-copy", "refused.elevated")
                                     for f in done["findings"]):
            raise Stopped()


# --- the stages ------------------------------------------------------------------------------------------------

def _draft(clone: engine.Clone) -> engine.Draft:
    return engine.read_draft(clone)


def stage(term: Terminal, dispatch: Dispatch, clone: engine.Clone, stage_id: str, only: set | None = None,
          named: str | None = None) -> None:
    """A stage's questions in order, re-read after each answer (a condition reads what came before); the advanced
    ones when the person asks for them. `only`: these questions alone (`change`: the one `named`, asked even when
    advanced, and those that depend on it)."""
    asked: set = set()
    advanced = None
    gpu_said = False
    intro_said = only is not None
    while True:
        env = dispatch(["questions", "--stage", stage_id, "--advanced"])
        if env["exit"] != 0:
            term.findings(env)
            raise Stopped()
        data = env["data"]
        if not intro_said:
            title = next((s.title for s in manifest.STAGES if s.id == stage_id), stage_id)
            term.say()
            term.say(f"== {title} ==")
            if data.get("intro"):
                term.say(data["intro"], indent="  ")
            intro_said = True
        gpu = [f for f in env["findings"] if f["code"].startswith("gpu.")]
        if not gpu_said and gpu:
            term.say()
            term.say("The GPU check says:")
            term.findings({"findings": gpu})
            gpu_said = True
        pending = [q for q in data["questions"] if q["id"] not in asked
                   and (only is None or q["id"] in only)
                   and (not q["advanced"] or advanced or q["id"] == named)]
        if not pending:
            extra = [q for q in data["questions"] if q["advanced"] and q["id"] not in asked
                     and (only is None or q["id"] in only)]
            if extra and advanced is None:
                term.say()
                advanced = term.yes("There are advanced questions here too (" +
                                    ", ".join(q["id"] for q in extra) + "): set them?", False)
                continue
            return
        q = pending[0]
        asked.add(q["id"])
        ask_one(term, dispatch, q, _draft(clone))


def finish(term: Terminal, dispatch: Dispatch, clone: engine.Clone, r) -> int:
    """Apply, the secret, start: each shown first, each after the person's yes. Returns the exit."""
    dry = dispatch(["apply", "--dry-run"])
    term.say()
    term.say("== The files ==")
    if dry["exit"] == 2:
        term.findings(dry)
        return 2
    for f in dry["data"]["files"]:
        term.say(f"{f['path']}: {f['state']}", indent="  ")
    term.findings(dry)
    if not term.yes("Write these files now?", True):
        r.data["next"] = f"{PERSON} apply"
        term.say(f"Nothing was written. When you are ready: {PERSON} apply")
        return 1
    done = dispatch(["apply"])
    term.findings(done)
    if done["exit"] != 0:
        return done["exit"]
    r.data["applied"] = True
    chosen = engine.values(_draft(clone).answers, manifest.Facts())
    if chosen.get("connect.funnel"):
        term.say()
        term.say("== The Funnel node's key ==")
        # Part 6's own prompt, in this terminal: without echo, checked, written locked (section 6.2)
        said = dispatch(["secrets"])
        term.findings(said, quiet=("secrets.secured",))
        states = (said["data"] or {}).get("secrets") or []
        if said["exit"] != 0 or any(s.get("state") != "set" for s in states):
            r.data["next"] = f"{PERSON} secrets"
            term.say(f"The demo waits for the key. When you have it: {PERSON} secrets, then {PERSON} start")
            return 1
    dry = dispatch(["start", "--dry-run"])
    term.say()
    term.say("== Starting the demo ==")
    if dry["exit"] != 0:
        term.findings(dry)
        return dry["exit"]
    term.say("It runs: " + dry["data"]["line"], indent="  ")
    term.say("Services: " + ", ".join(dry["data"]["services"]), indent="  ")
    if dry["data"]["publishes"]:
        term.say("Published on this computer alone: " + ", ".join(dry["data"]["publishes"]), indent="  ")
    term.findings(dry)
    if not term.yes("Start the demo now? The first start builds and downloads, and takes a while.", True):
        r.data["next"] = f"{PERSON} start"
        term.say(f"Nothing was started. When you are ready: {PERSON} start")
        return 1
    started = dispatch(["start"])
    term.findings(started)
    if started["exit"] == 0:
        r.data["started"] = True
    return started["exit"]


def first_step(term: Terminal, dispatch: Dispatch, r) -> None:
    """The tour's first step, and the command for the next (scenario T)."""
    env = dispatch(["tour"])
    term.say()
    term.say("== The tour ==")
    step = (env["data"] or {}).get("step")
    term.findings(env)
    if env["exit"] == 0 and step:
        term.say(f"Step {step['number']} of {step['of']}: {step['title']}")
        term.say(step["explain"], indent="  ")
        for pic in step.get("pictures") or []:           # a diagram's text as it is (DR-380); a screen, its sentence
            term.say()
            if pic["text"]:
                term.say(pic["text"], indent="  ", wrap=False)
            else:
                term.say(f"(picture: {pic['alt']})", indent="  ")
        if step.get("user_does"):
            term.say("You: " + step["user_does"], indent="  ")
    r.data["next"] = f"{PERSON} tour"
    term.say(f"For the next step: {PERSON} tour")


# --- the drivers' entries ---------------------------------------------------------------------------------------

def run(term: Terminal, dispatch: Dispatch, clone: engine.Clone, r) -> None:
    """`python -m ark.install` in a terminal: the whole install, scenario T. r.data says what was done (never a
    value of the person's), r.exit the exit."""
    r.data = {"orientation": None, "applied": False, "started": False, "next": f"{PERSON}"}
    try:
        orientation(term)
        r.data["orientation"] = "ready"
        ready = dispatch(["answer", f"{tour.ORIENTATION.done_id}=true"])
        if ready["exit"] != 0:
            term.findings(ready)
            r.exit = ready["exit"]
            return
        plan = dispatch(["plan"])
        opt_in(term, plan)
        term.say()
        term.say("== Before any question: this machine ==")
        term.findings(plan)
        if plan["exit"] != 0:
            r.exit = plan["exit"]
            return
        if not term.yes("Go on?", True):
            term.say(f"Nothing was set up. Come back with: {PERSON}")
            r.exit = 1
            return
        for each in manifest.STAGES_ORDER:
            stage(term, dispatch, clone, each)
        r.exit = finish(term, dispatch, clone, r)
        if r.exit == 0 and engine.values(_draft(clone).answers, manifest.Facts()).get("tour.now"):
            first_step(term, dispatch, r)
        elif r.exit == 0:
            r.data["next"] = None
    except Stopped:
        term.say()
        term.say("Stopped." + ("" if r.data["orientation"] else " Nothing was run or written.") +
                 f" What you answered is kept; come back with: {PERSON}")
        r.exit = 1


def dependents(qid: str) -> set:
    """A question and those whose condition reads its answer, transitively (`change`)."""
    out = {qid}
    grew = True
    while grew:
        grew = False
        for q in manifest.QUESTIONS:
            if q.ask_if and q.id not in out and manifest.CONDITION_ANSWERS[q.ask_if][0] in out:
                out.add(q.id)
                grew = True
    return out


def change(term: Terminal, dispatch: Dispatch, clone: engine.Clone, qid: str, r) -> None:
    """`change ID`: the wizard for one question and those that depend on it, in every stage that holds one (in the
    stages' order: install-8 review, M2), then apply and start (section 5.3). An answer that turns a dependent off
    drops its answer (`answer`'s `answer.dropped`), so it is not asked."""
    r.data = {"id": qid, "applied": False, "started": False, "next": None}
    named = dependents(qid)
    try:
        for each in manifest.STAGES_ORDER:
            if any(q.stage == each for q in manifest.QUESTIONS if q.id in named):
                stage(term, dispatch, clone, each, only=named, named=qid)
        r.exit = finish(term, dispatch, clone, r)
    except Stopped:
        term.say()
        term.say(f"Stopped. What you answered is kept; apply and start it with: {PERSON} apply, then {PERSON} start")
        r.exit = 1


def confirm(term: Terminal, what: str, difference: dict, kept: list | None = None) -> bool:
    """`adopt` or `restore` run by a person: the difference (default-deny, as check shows it), `adopt`'s keys kept as
    written by name alone (design 5.3; install-8 review, M1), then the yes. Stopped: the input ended, or Ctrl-C."""
    term.say(f"{what}:")
    for k in difference["keys"]:
        term.say(f"{k['key']}: {_shown(k['was'])} -> {_shown(k['now'])}", indent="  ")
    for line in difference["lines"]["removed"]:
        term.say(f"- {line}", indent="  ")
    for line in difference["lines"]["added"]:
        term.say(f"+ {line}", indent="  ")
    if kept is not None:
        term.say("Kept as written, by name: " + (", ".join(kept) if kept else "none"))
    return term.yes("Go ahead?", False)
