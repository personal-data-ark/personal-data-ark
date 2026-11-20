"""The installer's command line (docs/designs/install.md, section 5.3).

    python -m pda.install [--agent] [--json] COMMAND ...

Every subcommand asks pda.release's one shared check first (DR-130): those that read only are allowed
anywhere, those that write files or start containers are refused from a checkout while this clone's Ark runs
from a release copy, or when that cannot be told. Then an elevated run is refused, but for `explain`,
`questions` and `tour` (INS-7). Without a subcommand: the wizard (`--agent`: `plan`).

In agent mode, and with `--json`, every subcommand prints one JSON object on stdout, the envelope (pda/output.py),
and nothing else there; it never reads stdin and never prompts: a step only the user can take is a `user_steps`
entry. Exit codes: 0 done (warnings allowed), 1 not done or not well, 2 refused (docs/commands.md).

Built in parts (section 11). Part 2 builds `plan`, `prepare`, `questions`, `answer`, `explain`, `apply`, `check`
and `start`, Part 4.1 `tour` (pda/install/tour_run.py, its words in pda/install/tour.py), Part 6.1 `secrets`
(pda/install/secrets.py: the one secret, typed by the user in a window of their own, never taken from an agent)
and `connect --off funnel` (pda/install/connect.py), Part 7.1 `connect.local: stdio`'s line for the user's own client
and `connect --off local` (the same module); every other subcommand is parsed and gated here, and says
which part builds it (exit 2, nothing done).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import sys
from pathlib import Path

from pda import output, release
from pda.install import codes, engine, manifest, record

# Each subcommand not built yet, and the part of section 11 that builds it.
PARTS = {
    "change": "Part 8.1", "adopt": "Part 8.1", "restore": "Part 8.1", "doctor": "Part 9.1", "stop": "Part 9.3",
    "remove": "Part 9.3", "reset": "Part 9.3",
}
BUILT = ("plan", "prepare", "questions", "answer", "explain", "apply", "check", "start", "tour", "secrets", "connect")
ELEVATED_OK = ("explain", "questions", "tour")      # read the manifests, and the tour Docker's reads (INS-7)
# What checks the machine, asks a question, runs or writes waits for the user's "ready" after the orientation
# (section 4.00, INS-35); `answer` may record that ready alone; `plan` gives the orientation alone until then.
AFTER_ORIENTATION = ("prepare", "questions", "answer", "apply", "check", "start", "tour", "connect", "secrets",
                     "change", "adopt", "restore", "stop", "remove", "reset")
ORIENTATION_ID = "orientation.done"
ROOT: Path | None = None   # the clone (None: this repository); the tests point it at a folder of their own
WIZARD = "start"   # the wizard ends in apply and start: it is gated as start is
QUESTIONS_FORMAT = "personal-data-ark/install-questions/1"
AGENT = "python -m pda.install --agent"
WILL_TOUCH = ("this clone's .venv", "build/install/", "settings.yaml, deploy/.env and deploy/services.local.yaml, "
              "through the engine", "the Ark in the compose project pda that the engine makes and records (the "
              "made-up life)")
WILL_NOT_TOUCH = ("any other folder, project or container (a pda the engine did not make, and pda-test, among "
                  "them)", "Tailscale", "the Tailscale admin console", "claude.ai or any AI's settings",
                  "your mail, calendars or files", "any system setting")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m pda.install",
                                description="The Personal Data Ark's demo installer (docs/designs/install.md).")
    p.add_argument("--agent", action="store_true", help="an agent drives: JSON on stdout, never a prompt")
    p.add_argument("--json", action="store_true", help="the envelope on stdout, in any mode")
    sub = p.add_subparsers(dest="command")
    sub.add_parser("plan", help="the preflight, what the engine will and will not touch, and where the draft stands")
    sub.add_parser("prepare", help="make .venv with the pinned requirements, as the demo scripts make it")
    q = sub.add_parser("questions", help="the next stage's questions")
    q.add_argument("--stage")
    q.add_argument("--advanced", action="store_true")
    q.add_argument("--new", action="store_true", help="the questions added since the files were written")
    a = sub.add_parser("answer", help="validate answers and keep the valid ones in the draft")
    a.add_argument("pairs", nargs="*", metavar="ID=VALUE")
    a.add_argument("--json", dest="answers_file", metavar="FILE", help="the answers as a JSON file")
    a.add_argument("--ack", metavar="DIGEST", help="the explanation's ack, for an option that needs one")
    e = sub.add_parser("explain", help="a question's explanation, or a topic's quoted documentation")
    e.add_argument("topic", metavar="TOPIC_OR_ID")
    for name, words in (("apply", "write the files"), ("start", "bring the demo up in its project")):
        sub.add_parser(name, help=words).add_argument("--dry-run", action="store_true")
    c = sub.add_parser("connect", help="take an option down and start what it replaced")
    c.add_argument("--off", metavar="local|funnel")
    t = sub.add_parser("tour", help="the tour's next step, or the one named")
    t.add_argument("--list", action="store_true")
    for flag in ("--step", "--skip", "--repeat"):
        t.add_argument(flag, metavar="ID")
    t.add_argument("--reset", action="store_true")
    t.add_argument("--end", action="store_true")
    s = sub.add_parser("secrets", help="the secrets the answers need, each set or missing; in a terminal of your "
                                       "own, asks for each missing one without echo")
    s.add_argument("--replace", metavar="NAME", help="ask for a secret that is set again")
    s.add_argument("--open-window", action="store_true", help="Windows: the prompt in a console window of its own")
    s.add_argument("--in-window", action="store_true", help=argparse.SUPPRESS)   # that window's own run
    sub.add_parser("check", help="the files against the engine's render").add_argument("--containers",
                                                                                       action="store_true")
    sub.add_parser("change", help="the wizard for one question").add_argument("id", metavar="ID")
    sub.add_parser("adopt", help="take a hand edit of settings.yaml as the engine's answer")
    sub.add_parser("restore", help="put the engine's version of settings.yaml back")
    d = sub.add_parser("doctor", help="the running demo, read only, each problem with its fix")
    d.add_argument("--containers", action="store_true")
    d.add_argument("--since", type=float, metavar="HOURS")
    d.add_argument("--bundle", action="store_true")
    d.add_argument("--out", metavar="FOLDER")
    for name in ("stop", "remove", "reset"):
        r = sub.add_parser(name, help="the engine's undo (section 5.9)")
        r.add_argument("--dry-run", action="store_true")
        r.add_argument("--yes", action="store_true")
        if name == "remove":
            r.add_argument("--everything", action="store_true")
    return p


class Result:
    """What a subcommand found: findings (code, values), the user's steps, its data and its exit."""

    def __init__(self):
        self.found: list = []
        self.data: dict = {}
        self.exit: int | None = None

    def add(self, code: str, **values) -> None:
        self.found.append((code, values))


def exposes_of(q: manifest.Question) -> str:
    """What `explain` says an option exposes: section 9.4's part for it in full where the manifest names one
    (`connect.funnel`: section 4.4 asks it printed, not summarised), else the question's own words."""
    from pda.install import docs

    passage = manifest.EXPOSES_IN_FULL.get(q.id)
    return docs.passage_text(passage) if passage is not None else q.exposes


def ack_of(q: manifest.Question, nonce: str) -> str:
    """The digest an option's explanation is handed out with, which `answer --ack` must repeat (INS-21): over the
    explanation's text as `explain` gave it and the nonce `explain` kept in the draft when it gave it, so an ack is
    good only for an explanation the engine handed out for this draft (DR-232)."""
    text = "\n".join((nonce, q.id, q.explain, exposes_of(q), q.undo))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _facts() -> manifest.Facts:
    from pda.install import check
    return check.facts_cached()


def _stages(draft: engine.Draft, chosen: dict) -> list[dict]:
    out = []
    for stage in manifest.STAGES:
        asked = [q for q in manifest.questions_of(stage.id) if q.kind != "check" and not q.advanced
                 and manifest.asked(q, chosen)]
        out.append({"id": stage.id, "title": stage.title, "asked": len(asked),
                    "answered": sum(1 for q in asked if q.id in draft.answers)})
    return out


def _next_stage(draft: engine.Draft, chosen: dict) -> str | None:
    return next((s["id"] for s in _stages(draft, chosen) if s["answered"] < s["asked"]), None)


# --- the subcommands ------------------------------------------------------------------------------------------

def cmd_plan(args, clone: engine.Clone, r: Result) -> None:
    from pda.install import check, start

    draft = engine.read_draft(clone)
    for old, said in draft.said:
        r.add("draft.migrated", old=old, said=said)
    from pda.install import tour

    opt_in = {"kind": "opt-in", "will_touch": list(WILL_TOUCH), "will_not_touch": list(WILL_NOT_TOUCH),
              "rules": list(manifest.RULES)}
    r.data = {"steps": [tour.orientation_step(draft.orientation_done), opt_in], "rules": list(manifest.RULES),
              "will_touch": list(WILL_TOUCH), "will_not_touch": list(WILL_NOT_TOUCH), "origin": None,
              "stages": None, "start_line": None, "next": None}
    if not draft.orientation_done:
        # the orientation comes first: no check, no GPU asked, no Docker, nothing run before the user says ready
        r.data["next"] = f"{AGENT} answer {ORIENTATION_ID}=true"
        return
    chosen = engine.values(draft.answers, _facts())
    r.data["stages"] = _stages(draft, chosen)
    shown, own = check.origin(clone.root)
    r.data["origin"] = {"url": shown, "own": own}
    if not own:
        r.add("preflight.origin-other", origin=shown or "not set")
    check.preflight(clone, draft, r.found)
    stage = _next_stage(draft, chosen)
    if stage:
        r.data["next"] = f"{AGENT} questions"
    else:
        ln = start.line(chosen)
        if not ln.refused:
            r.data["start_line"] = ln.shown()
        r.data["next"] = f"{AGENT} apply --dry-run" if draft.applied is None else f"{AGENT} start --dry-run"


def _venv_python(root: Path) -> Path:
    return root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def prepare_run(argv: list[str], cwd: Path) -> tuple[int, str]:
    """One step of making .venv (the tests replace it: nothing is installed by a test)."""
    from pda.install import start
    return start._run(argv, cwd, 1800)


def cmd_prepare(args, clone: engine.Clone, r: Result) -> None:
    py = _venv_python(clone.root)
    shown = ".venv\\Scripts\\python" if os.name == "nt" else ".venv/bin/python"
    steps = []
    if not py.exists():
        steps.append([sys.executable, "-m", "venv", ".venv"])
    # The hash-pinned lock where it fits (Python 3.12 or newer, not Windows), else the pins: as scripts/demo.sh.
    lock = os.name != "nt" and sys.version_info >= (3, 12)
    steps.append([str(py), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                  *(["--require-hashes", "-r", "requirements.lock"] if lock else ["-r", "requirements.txt"])])
    for argv in steps:
        code, said = prepare_run(argv, clone.root)
        if code != 0:
            raise engine.Refusal("start.failed", exit=1, step=" ".join(argv[1:4]), why=said)
    r.add("preflight.passed", check=".venv", said="made with the pinned requirements")
    r.data = {"python": shown, "next": f"{shown} -m pda.install --agent plan"}


def _hint(q: manifest.Question) -> str:
    return {"bool": "<true|false>", "int": "<a whole number|null>", "text": "<text|null>",
            "list": "<name,name>", "choice": f"<{'|'.join(q.choices)}>"}.get(q.kind, "<value>")


def _question(q: manifest.Question, clone: engine.Clone, draft: engine.Draft, on_disk: dict) -> dict:
    default, why = manifest.default_of(q, _facts())
    current = draft.answers.get(q.id) if not q.keys else on_disk.get(q.id)
    if q.personal and current is not None:
        current = "given"          # the user's own: said to be given, never shown (section 6.3)
    return {"id": q.id, "keys": list(q.keys), "kind": q.kind, "choices": list(q.choices), "default": default,
            "current": current, "default_why": why, "advanced": q.advanced, "personal": q.personal,
            "secrets": [{"name": n, "state": "set" if (clone.secrets / n).exists() else "missing"} for n in q.secrets],
            "needs_ack": q.needs_ack, "explain": q.explain, "exposes": q.exposes, "undo": q.undo,
            "docs": list(q.docs), "downstream": list(q.downstream)}


def cmd_questions(args, clone: engine.Clone, r: Result) -> None:
    draft = engine.read_draft(clone)
    for old, said in draft.said:
        r.add("draft.migrated", old=old, said=said)
    chosen = engine.values(draft.answers, _facts())
    try:
        _, on_disk = engine.read_back(clone.text(clone.settings))
    except Exception:          # noqa: BLE001 - a file that does not parse shows no current values; check says why
        on_disk = {}
    if args.stage and args.stage not in manifest.STAGES_ORDER:
        raise engine.Refusal("refused.bad-argument", command="questions",
                             why=f"--stage is one of {', '.join(manifest.STAGES_ORDER)}")
    if args.new:
        written = draft.manifest
        chosen_qs = [q for q in manifest.QUESTIONS if q.since > written and q.kind != "check"]
        stage = None
    else:
        stage = args.stage or _next_stage(draft, chosen)
        # a named stage whole; else the next stage's questions not answered yet
        chosen_qs = [q for q in manifest.questions_of(stage) if q.kind != "check" and manifest.asked(q, chosen)
                     and (args.advanced or not q.advanced) and (args.stage or q.id not in draft.answers)]             if stage else []
    shown = [_question(q, clone, draft, on_disk) for q in chosen_qs]
    intro = next((s.intro for s in manifest.STAGES if s.id == stage), "") if stage else ""
    if stage == "machine" and chosen.get("machine.assistant") == "model":
        from pda.install import start
        r.found += start.gpu_lines(engine.settings_file(clone, draft).loaded or engine.settings.validate({}))
    nxt = (f"{AGENT} answer {chosen_qs[0].id}={_hint(chosen_qs[0])}" if chosen_qs else f"{AGENT} apply --dry-run")
    r.data = {"format": QUESTIONS_FORMAT, "manifest": manifest.MANIFEST_VERSION, "stage": stage, "intro": intro,
              "questions": shown, "next": nxt}


def _parse(q: manifest.Question, raw):
    """A command line's text as the question's kind; a JSON file's values are taken as they are."""
    if not isinstance(raw, str):
        return raw
    text = raw.strip()
    if q.kind == "bool":
        low = text.lower()
        if low in ("true", "yes"):
            return True
        if low in ("false", "no"):
            return False
        return text
    if text.lower() == "null" and q.kind in ("int", "text"):
        return None
    if q.kind == "int":
        return int(text) if text.lstrip("-").isdigit() else text
    if q.kind == "list":
        return [part.strip() for part in text.split(",") if part.strip()]
    return text


def cmd_answer(args, clone: engine.Clone, r: Result) -> None:
    from pda.install import check

    given: list[tuple[str, object]] = []
    if args.answers_file:
        if args.answers_file == "-":
            raise engine.Refusal("refused.bad-argument", command="answer", why="--json takes a file: never stdin")
        try:
            data = json.loads(Path(args.answers_file).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise engine.Refusal("refused.bad-argument", command="answer",
                                 why="--json takes a file holding one JSON object of answers") from None
        if not isinstance(data, dict):
            raise engine.Refusal("refused.bad-argument", command="answer",
                                 why="--json takes a file holding one JSON object of answers")
        given += list(data.items())
    for pair in args.pairs:
        if "=" not in pair:
            raise engine.Refusal("refused.bad-argument", command="answer", why="each answer is ID=VALUE")
        qid, raw = pair.split("=", 1)
        given.append((qid.strip(), raw))
    if not given:
        raise engine.Refusal("refused.bad-argument", command="answer", why="no answer given")
    # A secret is never an answer: refused whole, the value never repeated (section 5.6).
    for qid, raw in given:
        if not isinstance(qid, str) or qid in engine.SECRET_NAMES or qid.split(".")[-1] in engine.SECRET_NAMES \
                or engine.looks_secret(qid) or engine.looks_secret(raw) \
                or (isinstance(raw, list) and any(engine.looks_secret(v) for v in raw)):
            raise engine.Refusal("refused.secret-answer", id=qid if qid in engine.SECRET_NAMES else "this answer")
    draft = engine.read_draft(clone)
    current, _ = check.settings_refusals(clone, draft)
    results = []
    ready = [raw for qid, raw in given if qid == ORIENTATION_ID]
    given = [(qid, raw) for qid, raw in given if qid != ORIENTATION_ID]
    for raw in ready:
        value = raw if isinstance(raw, bool) else str(raw).strip().lower() in ("true", "yes")
        if not isinstance(raw, bool) and str(raw).strip().lower() not in ("true", "yes", "false", "no"):
            results.append({"id": ORIENTATION_ID, "ok": False, "error": "must be true or false"})
            continue
        if value != draft.orientation_done:
            draft.orientation_done = value
            engine.write_draft(clone, draft)
        results.append({"id": ORIENTATION_ID, "ok": True})
    if given and not draft.orientation_done:
        raise engine.Refusal("refused.orientation", command="pda.install answer")
    order = {q.id: i for i, q in enumerate(manifest.QUESTIONS)}
    parsed = []
    for qid, raw in sorted(given, key=lambda pair: order.get(pair[0], len(order))):
        q = manifest.BY_ID.get(qid)
        if q is None:
            results.append({"id": qid[:80], "ok": False, "error": "is not one of the installer's questions"})
            continue
        value = _parse(q, raw)
        if q.needs_ack and value != q.default:
            nonce = draft.explained.get(qid)
            if not args.ack:
                raise engine.Refusal("refused.needs-ack", id=qid, state="missing")
            if nonce is None:
                raise engine.Refusal("refused.needs-ack", id=qid,
                                     state="not one explain handed out for this draft (run explain first)")
            if args.ack != ack_of(q, nonce):
                raise engine.Refusal("refused.needs-ack", id=qid, state="not this explanation's")
        parsed.append((qid, value))
    setup, local = None, ("connect.local", "stdio") in parsed
    was_local = draft.answers.get("connect.local") == "stdio"
    if local:
        from pda.install import connect

        # this install's pda, beside a gateway that says demo, before anything is kept (DR-235)
        setup = connect.local_ready(clone, current, {**draft.answers, **dict(parsed)})
    kept = dict(draft.answers)
    for qid, value in parsed:
        trial = {**kept, qid: value}
        try:
            engine.check(trial, _facts())
        except engine.AnswerError as exc:
            results.append({"id": qid, "ok": False, "error": exc.message if exc.qid == qid else str(exc)})
            continue
        kept = trial
        results.append({"id": qid, "ok": True})
    if kept != draft.answers:
        draft.answers = kept
        engine.write_draft(clone, draft)
    for each in results:
        if not each["ok"]:
            r.add("answer.invalid", id=each["id"], error=each["error"])
    chosen = engine.values(kept, _facts())
    stage = _next_stage(draft, chosen)
    r.data = {"answers": results, "next": f"{AGENT} questions" if stage else f"{AGENT} apply --dry-run"}
    if local and kept.get("connect.local") == "stdio":
        from pda.install import connect

        connect.said_local(r.found, setup)
        r.data["client"] = setup
    elif was_local and kept.get("connect.local") == "none":
        from pda.install import connect

        # off by answer, as by `connect --off local`: the server in the user's client is theirs to remove (DR-253)
        connect.said_removal(r.found, clone.root.resolve())
    r.exit = 1 if any(not e["ok"] for e in results) else 0


def cmd_explain(args, clone: engine.Clone, r: Result) -> None:
    from pda.install import docs

    topic = args.topic
    q = manifest.BY_ID.get(topic)
    if q is not None:
        ack = None
        if q.needs_ack:
            from pda import upgrade

            # the ack is handed out for this draft, and kept there: `answer --ack` must repeat it (DR-232); an
            # elevated window writes nothing, and its answer is refused anyway (INS-7)
            if not upgrade.elevated():
                draft = engine.read_draft(clone)
                nonce = os.urandom(16).hex()
                draft.explained[q.id] = nonce
                engine.write_draft(clone, draft)
                ack = ack_of(q, nonce)
        r.data = {"id": q.id, "kind": "question", "text": q.explain, "exposes": exposes_of(q), "undo": q.undo,
                  "docs": list(q.docs), "passages": [], "ack": ack}
        return
    if topic in manifest.TOPICS:
        passages = [{"path": p.path, "heading": p.heading, "text": docs.passage_text(p)} for p in manifest.TOPICS[topic]]
        digest = hashlib.sha256("\n".join(p["text"] for p in passages).encode("utf-8")).hexdigest()[:16]
        r.data = {"id": topic, "kind": "topic", "text": "", "exposes": "", "undo": "", "docs": [],
                  "passages": passages, "ack": digest}
        return
    if topic in manifest.TOPICS_LATER:
        r.add("later.part", what=f"the topic {topic}", part=manifest.TOPICS_LATER[topic])
        r.data = {"id": topic, "kind": "later", "topics": sorted(manifest.TOPICS)}
        r.exit = 1
        return
    raise engine.Refusal("refused.bad-argument", command="explain",
                         why=f"no question or topic of that name; the topics are {', '.join(sorted(manifest.TOPICS))}")


def cmd_apply(args, clone: engine.Clone, r: Result) -> None:
    from pda.install import check

    draft = engine.read_draft(clone)
    for old, said in draft.said:
        r.add("draft.migrated", old=old, said=said)
    check.settings_refusals(clone, draft)
    done = engine.apply(clone, draft, _facts(), dry_run=args.dry_run)
    r.found += done.pop("findings")
    r.data = done


def cmd_check(args, clone: engine.Clone, r: Result) -> None:
    from pda.install import check

    draft = engine.read_draft(clone)
    for old, said in draft.said:
        r.add("draft.migrated", old=old, said=said)
    r.data = check.check(clone, draft, args.containers, r.found)
    undone = any(code in ("files.not-applied", "questions.unanswered") for code, _ in r.found)
    r.exit = 1 if undone else None


def cmd_start(args, clone: engine.Clone, r: Result) -> None:
    from pda import settings
    from pda.install import check, start

    draft = engine.read_draft(clone)
    for old, said in draft.said:
        r.add("draft.migrated", old=old, said=said)
    chosen = engine.values(draft.answers, _facts())
    if args.dry_run:
        current, warned = check.settings_refusals(clone, draft)
        ln = start.line(chosen, current.loaded)
        r.found += warned
        for what, part in ln.later:
            r.add("later.part", what=what, part=part)
        r.data = {"line": ln.shown(), "services": ln.services,
                  "publishes": [f"127.0.0.1:{p}" for p in ln.publishes.values()], "addresses": ln.addresses()}
        if ln.refused:
            raise engine.Refusal("refused.not-built", command=ln.refused[0], part=ln.refused[1])
        return
    seen = check.preflight(clone, draft, r.found)
    current = engine.settings_file(clone, draft)
    problem = settings.demo_password_problem(current.loaded)
    if problem:
        raise engine.Refusal("settings.invalid", error=problem)
    for name in check.not_applied(clone, draft, current):
        raise engine.Refusal("files.not-applied", exit=1, file=name)
    r.data = start.start(clone, current, chosen, seen, r.found)


def cmd_tour(args, clone: engine.Clone, r: Result) -> None:
    """The tour, one step at a time (section 8.2): never acting for the user, never reading a record (INS-16)."""
    from pda.install import check, tour_run

    draft = engine.read_draft(clone)
    for old, said in draft.said:
        r.add("draft.migrated", old=old, said=said)
    current, _ = check.settings_refusals(clone, draft)        # the made-up life alone (INS-14), without Docker
    tour_run.run(args, clone, draft, current, r)


def cmd_secrets(args, clone: engine.Clone, r: Result) -> None:
    """The one secret (section 6): in agent mode names and states alone and the user's command; in a terminal of
    the user's own, the prompt without echo. Never a key from an agent (DR-218)."""
    from pda.install import check, secrets

    draft = engine.read_draft(clone)
    for old, said in draft.said:
        r.add("draft.migrated", old=old, said=said)
    current, warned = check.settings_refusals(clone, draft)
    r.found += warned
    secrets.run(args, clone, draft, current, r, agent=bool(args.agent or args.json))


def cmd_connect(args, clone: engine.Clone, r: Result) -> None:
    """`connect --off funnel` (section 4.4, DR-221): the node stopped, the connector on 127.0.0.1 again."""
    from pda.install import check, connect

    draft = engine.read_draft(clone)
    for old, said in draft.said:
        r.add("draft.migrated", old=old, said=said)
    current, warned = check.settings_refusals(clone, draft)
    r.found += warned
    connect.run(args, clone, draft, current, r)


COMMANDS = {"plan": cmd_plan, "prepare": cmd_prepare, "questions": cmd_questions, "answer": cmd_answer,
            "explain": cmd_explain, "apply": cmd_apply, "check": cmd_check, "start": cmd_start, "tour": cmd_tour,
            "secrets": cmd_secrets, "connect": cmd_connect}


# --- the envelope, or words for a person ------------------------------------------------------------------------

def _envelope(name: str, r: Result, refusal: engine.Refusal | None) -> dict:
    said = [*r.found, *([(refusal.code, refusal.values)] if refusal is not None else [])]
    # a settings error names a key of the user's file: under the name check's difference uses (DR-186)
    found = [codes.finding(code, **({**values, "error": engine.shown_error(str(values["error"]))}
                                    if code == "settings.invalid" else values)) for code, values in said]
    steps = []
    for f in found:
        fix = f["fix"]
        if (f["level"] == "fail" or f["code"] in codes.USER_STEPS) and fix and fix["by"] == "user":
            steps.append({"say": f"{f['message']}: {fix.get('say') or fix.get('run')}",
                          **({"run": fix["run"]} if "run" in fix else {})})
    code = refusal.exit if refusal is not None else r.exit
    if code is None:
        code = 1 if any(f["level"] == "fail" for f in found) else 0
    if code == 0 and any(f["level"] == "fail" for f in found):
        code = 1
    return output.envelope(name, found, data=r.data, user_steps=steps, exit=code, manifest=manifest.MANIFEST_VERSION)


def _words(env: dict) -> None:
    """The envelope for a person: findings and steps on stdout, a refusal on stderr."""
    stream = sys.stderr if env["exit"] == 2 else sys.stdout
    for f in env["findings"]:
        print(f"{f['level']}: {f['message']}", file=stream)
        if f["fix"]:
            print(f"  fix ({f['fix']['by']}): {f['fix'].get('run') or f['fix'].get('say')}", file=stream)
    if env["data"]:
        print(json.dumps(env["data"], indent=2, ensure_ascii=False))


def _only_ready(args) -> bool:
    """`answer` that records the orientation's ready (and maybe more, which answer itself then holds back)."""
    return any(p.split("=", 1)[0].strip() == ORIENTATION_ID for p in (args.pairs or []))


def _prescan_agent(argv: list[str]) -> bool:
    """--agent or --json before the subcommand (answer's own --json names a file)."""
    for arg in argv:
        if arg in ("--agent", "--json"):
            return True
        if not arg.startswith("-"):
            return False
    return False


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    try:
        if _prescan_agent(raw):
            # argparse's own words would repeat what it did not understand, a secret typed where it should not be
            # among it: in agent mode the envelope alone says the arguments were refused (INS-5)
            with contextlib.redirect_stderr(io.StringIO()):
                args = parser().parse_args(raw)
        else:
            args = parser().parse_args(raw)
    except SystemExit as exc:
        if exc.code in (0, None) or not _prescan_agent(raw):
            raise
        r = Result()
        return output.emit(_envelope("pda.install", r, engine.Refusal(
            "refused.bad-argument", command="pda.install", why="the arguments were not understood (see --help)")))
    agent = args.agent or args.json
    command = args.command or ("plan" if args.agent else None)
    name = f"pda.install {command or 'wizard'}"
    r = Result()
    refusal = None
    # pda.release's one shared check, for every subcommand (DR-130)
    moved = release.gate("pda.install", command or WIZARD, args, what=f"pda.install: {command or 'the wizard'}")
    if moved:
        print(moved, file=sys.stderr)
        refusal = engine.Refusal("refused.release-copy", command=name, why=moved)
    else:
        from pda import upgrade

        try:
            if command not in ELEVATED_OK and upgrade.elevated():
                refusal = engine.Refusal("refused.elevated", command=name)
            elif command in AFTER_ORIENTATION and not engine.read_draft(engine.Clone(ROOT)).orientation_done                     and not (command == "answer" and _only_ready(args)):
                refusal = engine.Refusal("refused.orientation", command=name)
            elif command is None:
                from pda.install import check
                refusal = (engine.Refusal("refused.not-built", command="the wizard", part="Part 8.1")
                           if check.interactive() else engine.Refusal("refused.no-terminal"))
            elif command not in BUILT:
                refusal = engine.Refusal("refused.not-built", command=name, part=PARTS[command])
            else:
                COMMANDS[command](args, engine.Clone(ROOT), r)
        except engine.Refusal as exc:
            refusal = exc
        except record.Unknown as exc:
            # Docker, or the record, could not be read where no step said so: "cannot tell", a refusal (DR-129)
            # in the envelope, never a traceback (DR-187)
            refusal = engine.Refusal("install.unknown", project=record.PROJECT, why=str(exc))
    env = _envelope(name, r, refusal)
    if agent:
        return output.emit(env)
    _words(env)
    if command == "secrets" and getattr(args, "in_window", False):
        from pda.install import secrets
        secrets.hold_window()          # the window --open-window opened: read before it closes
    return env["exit"]


if __name__ == "__main__":
    sys.exit(main())
