"""The agent guides are the engine's (docs/designs/install.md, sections 7 and 9.1; INS-1, INS-12; DR-282, DR-283).

- **INS-1**: every `python -m ark.install ...` and `python -m demo.narrate ...` that AGENTS.md, `GEMINI.md` (by its
  import), the Claude Code skill, the README, `deploy/README.md` and `demo/README.md` name parses with that command's
  own parser (the tour manifest's are held the same way by `test_tour.py`). In the guides, a code span that starts
  with a subcommand's name parses too, as `--agent` gives it. Every engine command a guide has an agent run is in
  agent mode (`--agent`: the envelope, INS-27), and the one mock AI command a guide names is the window's verdicts.
  A command is found whatever Python runs it, in a span a wrap broke, or in prose (install-10 review, L1). Every
  command in a code's fix parses too; an agent's fix runs the engine in agent mode, and lists a removal before its
  `--yes` (L4).
- **INS-12's guides' half**: `manifest.RULES` appear verbatim in AGENTS.md and the skill, and neither holds a rule-like
  line ("never ...", "do not ...", "only when ...", "you stop there") that the list does not (section 7.5), but the
  reviewed procedure phrases of `CARRIES` (L6).
- The project's address the guides name is `check.PROJECT_ADDRESS` (L7).
- **No question or step is restated** (section 7.5): neither guide names a settings key a question sets, or eight words
  in a row of a question's, a tour step's or the orientation's text: those come from the engine at run time.
- `GEMINI.md` is three lines, imports AGENTS.md and holds no other instruction (section 7.3); the skill grants itself
  no tool; the "done or leaving" line that sends the guide to `tour --end` is in both guides (INS-31's last clause).

Nothing is run: the files are read and parsed.
"""

from __future__ import annotations

import argparse
import re
import shlex
import string
from pathlib import Path

import pytest

from pda.install import check, codes, manifest, tour
from pda.install.__main__ import parser

REPO = Path(__file__).resolve().parents[3]
AGENTS = "AGENTS.md"
GEMINI = "GEMINI.md"
SKILL = ".claude/skills/install-ark/SKILL.md"
GUIDES = (AGENTS, SKILL)                       # the two an agent follows; GEMINI.md brings in AGENTS.md
INS1_FILES = (AGENTS, GEMINI, SKILL, "README.md", "deploy/README.md", "demo/README.md")
GEMINI_LINES = ("# GEMINI.md", "Untested: the installer is tested with Claude Code; this file brings in AGENTS.md.",
                "@./AGENTS.md")

MODULES = ("ark.install", "demo.narrate")
# Any Python before `-m` (install-10 review, L1): python, python3, py, or a path to one (`.venv\Scripts\python.exe`,
# `.venv/bin/python`); and any module under the two, so `python -m ark.install.tour` is found and fails, never read
# as the wizard. A command's words end at a quote, a backtick, `(` or a line's end, and with a word that ends a
# clause (`--yes,`), as the codes' fixes write them.
_PY = r"(?<![\w.\\/-])(?:[^\s`\"'”(]*[\\/])?(?:python3?|py)(?:\.exe)?"
_HEAD = re.compile(_PY + r"[ \t]+-m[ \t]+((?:ark\.install|demo\.narrate)[\w.]*)")
_ARGS = re.compile(r"(?:[ \t]+[^\s`\"'”(]+)*")
_RUN = re.compile(_HEAD.pattern + _ARGS.pattern)
_SPAN = re.compile(r"`([^`\n]+)`")
# An inline code span, hard-wrapped onto two lines at most (a fence's ``` is none): read joined.
_INLINE = re.compile(r"(?<!`)`(?!`)([^`\n]*(?:\n[^`\n]*)?)`(?!`)")
_FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)
_CLAUSE_END = ",;:."
# The words of a sentence that end a command written in it: no subcommand, option, choice or placeholder is one.
STOP = frozenset("""in again then and or to on for with if of the a an your their its it that which now gives lists
shows says names prints runs is from at as when once after before by yourself""".split())
_IMPORT = re.compile(r"^@(\S+)\s*$", re.MULTILINE)
# A line that reads as a rule (install-10 review, L6): the hard words, and the conditions and stops that say one
# without them ("only when", "you stop there", "unless").
_RULE_LIKE = re.compile(r"\bnever\b|\bdo not\b|\bdon't\b|\bmust\b|\bnot allowed\b|\bmay not\b|\bshould not\b|"
                        r"\bonly (?:when|if|on|after|once|with|by)\b|\bstop there\b|\byou stop\b|\bunless\b|"
                        r"\bforbid\w*|\bprohibit\w*|\bat no time\b", re.IGNORECASE)
# The guides' procedure phrases the widened check finds, each reviewed: the phrase, and what it carries out (a rule
# of the list where the guide needs it, or the engine's own answer). A line the check finds is the guides' own when
# every find in it is inside one of these; anything else is a rule the list does not hold, and fails.
CARRIES = {
    "you stop there until that fix is done": "a refusal is the engine's answer, and its fix comes first (section 7.5)",
    "only when the user asks for them": "the advanced questions are offered, as `questions --advanced` gives them",
    "only when asked": "the advanced questions, and the connect options before the tour's end, are offered",
    "Only when asked": "the connect options: offered when asked or at the tour's end (section 7.1)",
    "only by the person's word": "rule 3: the guide improvises no configuration, an answer among it",
    "only on their yes": "rules 1 and 9: a fix the agent runs waits for the user's yes",
}
# The engine commands a guide hands to the user for their own terminal: the wizard, and the bundle they read first.
USER_LINES = ((), ("doctor", "--bundle"))
VERDICTS = ["--last", "--json", "--step", "STEP"]   # a step's verdicts (DR-330)
RUN_WORDS = 8                                  # words in a row that count as restating the engine's text
# The one sentence the guides share with the engine's words on purpose: the README's line, section 7.4.
SHARED = ("Only the demo is supported in this release",)


def read(rel: str) -> str:
    """A file's text, with `GEMINI.md`'s `@file` lines replaced by the files they bring in (as Gemini CLI reads it)."""
    path = REPO / rel
    text = path.read_text(encoding="utf-8")
    return _IMPORT.sub(lambda m: (path.parent / m.group(1)).read_text(encoding="utf-8"), text)


def subcommands() -> set[str]:
    found = [a for a in parser()._actions if isinstance(a, argparse._SubParsersAction)]
    return set(found[0].choices)


def joined(text: str) -> str:
    """The text with each inline code span that a hard wrap broke onto two lines joined back into one."""
    return _INLINE.sub(lambda m: "`" + " ".join(m.group(1).split()) + "`", text)


def _words(said: str) -> list[str]:
    """A command's words: up to a word that ends a clause (kept, without its mark), or to a word of the sentence
    around it (`STOP`), as a fix's prose writes a command ("run python -m demo.narrate sign-in again")."""
    out = []
    for word in said.split():
        bare = word.rstrip(_CLAUSE_END) if len(word) > 1 else word
        if bare.lower() in STOP:
            break
        out.append(bare)
        if bare != word:
            break
    return out


def commands(text: str) -> list[tuple[str, list[str]]]:
    """Every `python -m ark.install ...` and `python -m demo.narrate ...` in a text, whatever Python runs it, in a
    code span (joined when a wrap broke it), a fence or prose, as (module, its arguments)."""
    text = joined(text)
    return [(m.group(1), _words(_ARGS.match(text, m.end()).group(0))) for m in _HEAD.finditer(text)]


def _prose(text: str) -> str:
    """The text outside fences, code spans and full commands."""
    return _SPAN.sub(" ", _RUN.sub(" ", _FENCE.sub(" ", joined(text))))


def short_forms(text: str) -> list[list[str]]:
    """Each line to run a guide gives without `python -m ark.install`, as `--agent` gives it: a code span that starts
    with a subcommand's name and says more than the name (`apply --dry-run`, `answer ID=VALUE`); a code span that
    starts with an option and says more (`--agent tour`), taken as written; and, in prose, a subcommand's name
    followed by options, placeholders or `ID=VALUE` (`tour --loud`). A bare name (`explain`) or option (`--json`)
    names it and is not a line to run."""
    names, found = subcommands(), []
    for span in _SPAN.findall(_RUN.sub("", joined(text))):
        words = span.split()
        if len(words) > 1 and words[0] in names:
            found.append(["--agent", *shlex.split(span)])
        elif len(words) > 1 and words[0].startswith("--"):
            found.append(shlex.split(span))
    prose = re.compile(r"\b(" + "|".join(sorted(names)) + r")((?:[ \t]+(?:--[\w-]+|[A-Z][A-Z_]+\b|[\w.-]+=[^\s,;]+))+)")
    for m in prose.finditer(_prose(text)):
        found.append(["--agent", m.group(1), *_words(m.group(2))])
    return found


def parses(module: str, argv: list[str]) -> bool:
    if any("<" in a or ">" in a for a in argv):
        return False                           # a placeholder the parser would take as a value: written as WORD
    if module not in MODULES:
        return False                           # `python -m ark.install.tour`: no such command
    if argv and argv[-1] in ("-h", "--help"):
        argv = argv[:-1]                       # the help, which runs nothing: what comes before it parses
    if module == "ark.install":
        build = parser
    else:
        from demo import narrate
        build = narrate.parser
    try:
        build().parse_args(argv)
    except SystemExit:
        return False
    return True


def without_rules(text: str) -> str:
    for rule in manifest.RULES:
        text = text.replace(rule, "")
    return text


def words_of(text: str) -> list[str]:
    return re.sub(r"[`*_>#\[\]()]", " ", text).lower().split()


def restated(source: str, guide: str, n: int = RUN_WORDS) -> str | None:
    """The first run of n words of the engine's text that the guide holds, or None."""
    said, haystack = words_of(source), " " + " ".join(words_of(guide)) + " "
    for i in range(len(said) - n + 1):
        run = " ".join(said[i:i + n])
        if f" {run} " in haystack:
            return run
    return None


def engine_texts():
    for q in manifest.QUESTIONS:
        for field in ("explain", "exposes", "undo"):
            if getattr(q, field):
                yield f"question {q.id}.{field}", getattr(q, field)
    for s in manifest.STAGES:
        if s.intro:
            yield f"stage {s.id}", s.intro
    for s in tour.STEPS:
        for field in ("user_does", "explain", "story", "standin", "alone"):
            if getattr(s, field):
                yield f"step {s.id}.{field}", getattr(s, field)
    for part in tour.ORIENTATION.parts:
        yield f"orientation {part.id}", part.text
    yield "orientation ask", tour.ORIENTATION.ask
    for name, text in tour.WORDS.items():
        yield f"tour word {name}", text
    for name in ("FUNNEL_FOR_DEMO", "FUNNEL_CLOSE", "FUNNEL_DOWN", "FUNNEL_UNKNOWN", "END_OPEN", "END_CLOSE"):
        yield name, getattr(tour, name)


# --- INS-1 ----------------------------------------------------------------------------------------------------------

def _named():
    for rel in INS1_FILES:
        for module, argv in commands(read(rel)):
            yield rel, module, argv


@pytest.mark.parametrize("rel, module, argv", list(_named()), ids=[f"{r}: {m} {' '.join(a)}" for r, m, a in _named()])
def test_ins1_every_command_the_files_name_parses(rel, module, argv):
    assert parses(module, argv), (rel, module, argv)


def test_ins1_the_files_name_the_engine():
    for rel in (AGENTS, GEMINI, SKILL, "README.md"):
        assert any(m == "ark.install" for m, _ in commands(read(rel))), rel
    assert len(list(_named())) >= 20


@pytest.mark.parametrize("rel", GUIDES)
def test_ins1_every_short_form_in_the_guides_parses(rel):
    found = short_forms(read(rel))
    assert len(found) >= 8, rel
    for argv in found:
        assert parses("ark.install", argv), (rel, argv)


@pytest.mark.parametrize("rel", GUIDES)
def test_ins1_every_engine_command_an_agent_runs_is_in_agent_mode(rel):
    for module, argv in commands(read(rel)):
        if module == "demo.narrate":
            assert argv == VERDICTS, (rel, argv)      # a step's verdicts; a step's command is the engine's to give
        elif "--agent" not in argv and "--json" not in argv:
            assert tuple(argv) in USER_LINES, (rel, argv)


def test_ins1_the_check_finds_what_it_looks_for():
    assert not parses("ark.install", ["--agent", "travel"])
    assert not parses("ark.install", ["--agent", "tour", "--loud"])
    assert not parses("ark.install", ["--agent", "explain", "<topic>"])
    assert not parses("demo.narrate", ["dance"]) and parses("demo.narrate", VERDICTS)
    assert commands("run `python -m ark.install --agent tour --end` now") == [("ark.install", ["--agent", "tour",
                                                                                                "--end"])]
    assert short_forms("then `apply --dry-run`, the `explain`, `tour --nope` and `--json`") == [
        ["--agent", "apply", "--dry-run"], ["--agent", "tour", "--nope"]]
    assert not parses("ark.install", ["--agent", "tour", "--nope"])


# Each form the first check let through (install-10 review, L1), planted: each is found, and fails to parse.
PLANTED = {
    "python3": "run `python3 -m ark.install --agent travel`",
    "py": "run `py -m ark.install --agent travel`",
    "venv-windows": "```powershell\n& .venv\\Scripts\\python.exe -m ark.install --agent travel\n```",
    "venv-posix": "    .venv/bin/python -m ark.install --agent travel",
    "a module under it": "run `python -m ark.install.travel --agent`",
    "a wrapped span": "run `python -m ark.install --agent tour\n--loud` now",
    "prose": "then run python -m ark.install --agent travel in the shell",
    "a clause's end": "on the user's yes: python -m ark.install --agent travel, then stop",
}
PLANTED_SHORT = {
    "a wrapped short span": "then `tour\n--loud`",
    "a short form in prose": "then run tour --loud in the shell",
    "a span starting with --agent": "then `--agent travel`",
}


@pytest.mark.parametrize("name", sorted(PLANTED))
def test_ins1_the_check_finds_each_form_of_a_full_command(name):
    found = commands(PLANTED[name])
    assert found, name
    assert not all(parses(module, argv) for module, argv in found), (name, found)


@pytest.mark.parametrize("name", sorted(PLANTED_SHORT))
def test_ins1_the_check_finds_each_form_of_a_short_one(name):
    found = short_forms(PLANTED_SHORT[name])
    assert found, name
    assert not all(parses("ark.install", argv) for argv in found), (name, found)


def test_ins1_the_forms_read_right_when_they_are_right():
    assert commands("run `python3 -m ark.install --agent tour\n--end` now") == [
        ("ark.install", ["--agent", "tour", "--end"])]
    assert commands("& .venv\\Scripts\\python.exe -m ark.install --agent plan") == [("ark.install", ["--agent", "plan"])]
    assert commands("say: python -m ark.install --agent stop --dry-run, then the list") == [
        ("ark.install", ["--agent", "stop", "--dry-run"])]
    assert commands("python -m ark.install adopt (the edit kept)") == [("ark.install", ["adopt"])]
    assert commands("python -m pda.settings env --write and python -m action_agent secure-secrets") == []
    assert short_forms("then run tour --skip STEP in the shell") == [["--agent", "tour", "--skip", "STEP"]]
    assert all(parses("ark.install", a) for a in short_forms("then run tour --skip STEP, or `--agent tour --end`"))


# --- INS-1 over the codes' fixes (install-10 review, L4): a fix is a step the guides send the agent to -----------------

REMOVALS = ("stop", "remove", "reset")
# The engine commands an agent's fix hands to the user for their own window: the guides' two, and the key's prompt.
USER_IN_A_FIX = (*USER_LINES, ("secrets",))


def _subcommand(argv: list[str]) -> str | None:
    return next((a for a in argv if not a.startswith("-")), None)


def fix_problems(by: str, text: str) -> list[str]:
    """What is wrong with one fix's commands: one that does not parse; for the agent's, an engine command without
    `--agent` (`--help` alone runs nothing), and a removal with `--yes` that no `--dry-run` of it lists first."""
    out, listed = [], set()
    for module, argv in commands(text):
        if not parses(module, argv):
            out.append(f"does not parse: {module} {' '.join(argv)}")
            continue
        if by != "agent" or module != "ark.install":
            continue
        if "--agent" not in argv and argv != ["--help"] and tuple(argv) not in USER_IN_A_FIX:
            out.append(f"not in agent mode: {' '.join(argv)}")
        name = _subcommand(argv)
        level = (name, "--everything" in argv)
        if name in REMOVALS and "--dry-run" in argv:
            listed.add(level)
        elif name in REMOVALS and level not in listed:
            out.append(f"a removal without its list first: {' '.join(argv)}")
    return out


def _fix_text(fix: tuple) -> str:
    fields = {f for _, f, _, _ in string.Formatter().parse(fix[2]) if f}
    return fix[2].format(**{f: "WORD" for f in fields})


@pytest.mark.parametrize("name", sorted(n for n, c in codes.REGISTRY.items() if c.fix))
def test_ins1_every_command_a_codes_fix_names_parses_and_an_agents_is_in_agent_mode(name):
    by, _, _ = codes.REGISTRY[name].fix
    assert fix_problems(by, _fix_text(codes.REGISTRY[name].fix)) == [], name


def test_ins1_the_fixes_name_the_engine():
    named = [c for c in codes.REGISTRY.values() if c.fix and commands(_fix_text(c.fix))]
    assert len(named) >= 20


def test_ins1_the_fix_check_finds_what_it_looks_for():
    assert fix_problems("agent", "on the user's yes: python -m ark.install --agent stop --yes") == [
        "a removal without its list first: --agent stop --yes"]
    assert fix_problems("agent", "python -m ark.install --agent stop --dry-run, then python -m ark.install --agent "
                                 "stop --yes") == []
    assert fix_problems("agent", "python -m ark.install --agent reset --dry-run, then python -m ark.install --agent "
                                 "remove --everything --yes") == [
        "a removal without its list first: --agent remove --everything --yes"]
    assert fix_problems("agent", "on the user's yes: python -m ark.install adopt") == ["not in agent mode: adopt"]
    assert fix_problems("user", "python -m ark.install adopt") == []
    assert fix_problems("agent", "python -m ark.install --agent tour --loud") == [
        "does not parse: ark.install --agent tour --loud"]


# --- INS-12's guides' half: the rules, verbatim, and no other ---------------------------------------------------------

@pytest.mark.parametrize("rel", (AGENTS, GEMINI, SKILL))
def test_ins12_the_rules_appear_verbatim(rel):
    text = read(rel)
    for n, rule in enumerate(manifest.RULES, 1):
        assert f"{n}. {rule}\n" in text, (rel, n)


def rule_like(text: str) -> list[str]:
    """The lines of a guide that read as a rule the list does not hold: the rules' own text and the reviewed
    procedure phrases (`CARRIES`) taken out first."""
    rest = without_rules(text)
    for phrase in CARRIES:
        rest = rest.replace(phrase, "")
    return [line for line in rest.splitlines() if _RULE_LIKE.search(line)]


@pytest.mark.parametrize("rel", GUIDES)
def test_ins12_no_rule_like_line_the_list_does_not_hold(rel):
    found = rule_like(read(rel))
    assert not found, (rel, found)


def test_ins12_each_reviewed_phrase_is_in_a_guide_and_is_found_by_the_check():
    guides = " ".join(read(rel) for rel in GUIDES)
    for phrase, why in CARRIES.items():
        assert phrase in guides and why, phrase          # no entry outlives its line
        assert _RULE_LIKE.search(phrase), phrase         # nor one the check would not find anyway


def test_ins12_the_check_finds_a_rule_the_list_does_not_hold():
    for line in ("- Never open the store's port.\n", "Do not read the log.", "If it asks for a key, you stop there.",
                 "Run `start` only when the user is away.", "Read settings.yaml unless the user objects.",
                 "You must not show the log.", "The agent may not open a port."):
        assert rule_like(line), line
    assert not rule_like("\n".join(manifest.RULES))
    assert not rule_like("Run `apply --dry-run` and show the user its list.")


# --- section 7.5: no question or step restated ------------------------------------------------------------------------

@pytest.mark.parametrize("rel", GUIDES)
def test_no_settings_key_a_question_sets_is_named(rel):
    text = read(rel)
    for q in manifest.QUESTIONS:
        for key in q.keys:
            assert key not in text, (rel, q.id, key)


@pytest.mark.parametrize("rel", GUIDES)
def test_no_question_step_or_orientation_text_is_restated(rel):
    guide = without_rules(read(rel))
    for sentence in SHARED:
        guide = guide.replace(sentence, "")
    for name, text in engine_texts():
        assert restated(text, guide) is None, (rel, name, restated(text, guide))


def test_the_restating_check_finds_what_it_looks_for():
    step = tour.STEPS[1]
    assert restated(step.explain, "The guide says: " + step.explain[:200]) is not None
    assert restated(step.explain, "Something of its own words entirely.") is None


# --- GEMINI.md, the skill's tools, the done-or-leaving line, the README's lines -----------------------------------------

def test_gemini_md_imports_agents_md_and_holds_nothing_else():
    lines = [line for line in (REPO / GEMINI).read_text(encoding="utf-8").splitlines() if line.strip()]
    assert tuple(lines) == GEMINI_LINES
    assert (REPO / GEMINI).parent.joinpath("AGENTS.md").is_file()
    assert read(GEMINI).count((REPO / AGENTS).read_text(encoding="utf-8")) == 1


def test_the_skill_grants_itself_nothing():
    text = (REPO / SKILL).read_text(encoding="utf-8")
    head = text.split("---", 2)
    assert text.startswith("---\n") and len(head) == 3
    keys = {line.split(":", 1)[0] for line in head[1].strip().splitlines()}
    assert keys == {"name", "description"}, keys          # no allowed-tools: every command meets the user's prompts
    assert "name: install-ark\n" in head[1]
    description = next(line for line in head[1].splitlines() if line.startswith("description: "))
    assert ": " not in description[len("description: "):]  # one plain YAML scalar


@pytest.mark.parametrize("rel", GUIDES)
def test_ins31_the_done_or_leaving_line_sends_the_guide_to_tour_end(rel):
    text = " ".join(read(rel).split())
    line = next((s for s in re.split(r"(?<=\.)\s", text) if "done, leaving" in s or "done or leaving" in s), "")
    assert "python -m ark.install --agent tour --end" in line, (rel, line)
    assert tour.FUNNEL_OFF in text, rel


@pytest.mark.parametrize("rel", (AGENTS, SKILL, "README.md"))
def test_only_the_demo_is_supported_and_tested_with_claude_code(rel):
    text = " ".join(read(rel).split())
    assert "Only the demo is supported in this release" in text, rel
    assert "not supported yet" in text, rel
    if rel != SKILL:                                      # the skill is Claude Code's own
        assert "tested with Claude Code" in text, rel


def test_the_other_agents_are_marked_untested():
    agents = " ".join(read(AGENTS).split())
    assert "untested" in agents and "Codex" in agents and "Grok Build" in agents and "Gemini CLI" in agents
    readme = " ".join(read("README.md").split())
    assert "other agents that read AGENTS.md are untested" in readme
    deploy = " ".join((REPO / "deploy" / "README.md").read_text(encoding="utf-8").split("\n## ", 1)[0].split())
    assert "not supported yet" in deploy and "ark.install" in deploy


@pytest.mark.parametrize("rel", GUIDES)
def test_the_project_address_the_guides_name_is_the_engines(rel):
    """The address a guide checks the checkout's origin against is `check.PROJECT_ADDRESS`, the one the plan's
    `preflight.origin-other` compares with (install-10 review, L7): named, and no other."""
    text = read(rel)
    assert f"`{check.PROJECT_ADDRESS}`" in text, rel
    assert set(re.findall(r"https://github\.com/[\w./-]*[\w/]", text)) == {check.PROJECT_ADDRESS}, rel
