"""The questions manifest held to the code and the documents (docs/designs/install.md, section 10):

- INS-2: every settings key the manifest names exists in `settings.example.yaml` and validates: each default,
  applied alone over the example, passes `pda.settings.validate`.
- INS-3: every setting of the example is a question's key or in KEPT with its reason, and none is both.
- INS-11 (the questions' half): every `docs` entry and every TOPICS passage names a file and a heading that
  exist, and each passage gives text.
- INS-12 (the manifest's half): no explanation holds an instruction aimed at an agent, outside code spans.
"""

from __future__ import annotations

import re

import pytest

from pda import settings
from pda.install import docs, engine, manifest
from pda.install.manifest import Default, Facts

FACTS = (Facts(), Facts(nvidia=True, memory_mib=8192), Facts(nvidia=True, memory_mib=24576),
         Facts(nvidia=True, memory_mib=None))


def _example_key_exists(key: str) -> bool:
    data = settings._read(settings.EXAMPLE_FILE)
    try:
        engine._get(data, key)
    except (KeyError, TypeError):
        return False
    return True


# --- the manifest's own shape -----------------------------------------------------------------------------------

def test_the_questions_are_well_formed_and_in_the_stages_order():
    assert len({q.id for q in manifest.QUESTIONS}) == len(manifest.QUESTIONS)
    assert [s.id for s in manifest.STAGES] == list(manifest.STAGES_ORDER)
    order = [manifest.STAGES_ORDER.index(q.stage) for q in manifest.QUESTIONS]
    assert order == sorted(order), "section 4's order: the machine, the demo, the tour, the connect stage"
    for q in manifest.QUESTIONS:
        assert q.kind in manifest.KINDS, q.id
        assert (q.kind == "choice") == bool(q.choices), q.id
        assert q.ask_if is None or q.ask_if in manifest.CONDITIONS, q.id
        assert not isinstance(q.default, Default) or q.default.name in manifest.DEFAULTS, q.id
        assert q.explain, q.id
        assert 1 <= q.since <= manifest.MANIFEST_VERSION, q.id
        assert not q.secrets or not q.keys, (q.id, "a secret is never a settings key nor an answer's value")
        if q.needs_ack:
            assert q.exposes and q.undo, (q.id, "explained in three parts: what it does, exposes, how to undo")


def test_a_condition_reads_only_questions_asked_before_it():
    seen = set()
    for q in manifest.QUESTIONS:
        if q.ask_if == "assistant_is_model":
            assert "machine.assistant" in seen
        if q.ask_if == "funnel_chosen":
            assert "connect.funnel" in seen
        seen.add(q.id)


def test_the_defaults_on_each_kind_of_machine():
    assert manifest.default_of(manifest.BY_ID["machine.assistant"], Facts())[0] == "standin"
    assert manifest.default_of(manifest.BY_ID["machine.assistant"], Facts(nvidia=True))[0] == "model"
    small = manifest.BY_ID["assistant.small_gpu"]
    assert manifest.default_of(small, Facts(nvidia=True, memory_mib=8192)) == \
        (True, "this GPU has 8192 MiB; the default model wants about 8400")
    assert manifest.default_of(small, Facts(nvidia=True, memory_mib=24576))[0] is False
    assert manifest.BY_ID["tunnel.connector_hostname"].default == "demo-mcp", "the user's decision 5"
    assert manifest.BY_ID["connect.clients"].default == ["claude.ai"]
    assert manifest.BY_ID["connect.local"].choices == ("none", "stdio"), "decision 3: the local entry alone"


# --- INS-2 ------------------------------------------------------------------------------------------------------

def test_ins2_every_key_the_manifest_names_is_in_the_example():
    for q in manifest.QUESTIONS:
        for key in q.keys:
            assert _example_key_exists(key), (q.id, key)
    for key, _ in manifest.KEPT:
        assert _example_key_exists(key), key


@pytest.mark.parametrize("question", [q for q in manifest.QUESTIONS if q.keys], ids=lambda q: q.id)
def test_ins2_each_default_applied_alone_over_the_example_validates(question):
    for facts in FACTS:
        value, _ = manifest.default_of(question, facts)
        raw: dict = {}
        for key in question.keys:
            engine._put(raw, key, value)
        settings.validate(raw)


def test_ins2_every_default_answer_together_validates_on_each_machine():
    answers_seen = []
    for facts in FACTS:
        for funnel in (False, True):
            for assistant in ("model", "standin", "none"):
                answers = {"machine.assistant": assistant, "connect.funnel": funnel}
                engine.check(answers, facts)
                answers_seen.append(answers)
    assert len(answers_seen) == 24


# --- INS-3 ------------------------------------------------------------------------------------------------------

def test_ins3_every_setting_is_asked_or_kept_on_purpose_and_none_is_both():
    asked = {key for q in manifest.QUESTIONS for key in q.keys}
    kept = [key for key, _ in manifest.KEPT]
    assert len(kept) == len(set(kept)), "a key kept twice"
    assert not asked & set(kept), asked & set(kept)
    leaves = set(engine.leaf_keys())
    assert asked | set(kept) == leaves, {"neither": sorted(leaves - asked - set(kept)),
                                         "not a setting": sorted((asked | set(kept)) - leaves)}
    for key, why in manifest.KEPT:
        assert len(why) > 20, (key, "a reason, said")


def test_ins3_a_key_set_by_two_questions_is_refused():
    keys = [key for q in manifest.QUESTIONS for key in q.keys]
    assert len(keys) == len(set(keys))


# --- INS-11 -----------------------------------------------------------------------------------------------------

def test_ins11_every_docs_entry_resolves():
    refs = [(q.id, ref) for q in manifest.QUESTIONS for ref in q.docs]
    refs += [(s.id, ref) for s in manifest.STAGES for ref in s.docs]
    assert refs
    for owner, ref in refs:
        assert docs.anchor_exists(ref), (owner, ref)


@pytest.mark.parametrize("topic", sorted(manifest.TOPICS))
def test_ins11_every_topics_passage_resolves_to_text(topic):
    for passage in manifest.TOPICS[topic]:
        assert passage.heading is None or any(h.text == passage.heading
                                              for h in docs.headings(docs.lines_of(passage.path))), passage
        assert docs.passage_text(passage).strip(), passage


def test_ins11_the_topics_of_section_8_1_are_all_there_or_waiting_for_their_document():
    named = {"demo", "made-up-life", "gateway", "rules", "levels", "placeholders", "tickets", "cards", "page",
             "demo-page", "errands", "log", "connector", "sign-in", "pairing", "switch", "kill-switch",
             "local-entry", "connect.local", "funnel", "connect.funnel", "untested", "connect.clients",
             "certificate-logs", "assistant", "model", "gpu", "standin", "chat", "injection", "model-quality",
             "action-agent", "s6", "mock-ai", "threat-model", "doctor", "bundle", "remove", "reset", "uninstall",
             "own-data"}
    assert set(manifest.TOPICS) | set(manifest.TOPICS_LATER) == named
    assert not set(manifest.TOPICS) & set(manifest.TOPICS_LATER)
    # a later topic's document is not there yet: once it is, the topic moves into TOPICS with it
    # docs/commands.md is Part 2.3's; its doctor, bundle and removal sections are Part 9's, written: in TOPICS now
    assert docs.anchor_exists("docs/commands.md") and not manifest.TOPICS_LATER
    for written in ("doctor", "the-support-bundle", "removing-the-demo"):
        assert docs.anchor_exists(f"docs/commands.md#{written}")
    # docs/connector.md "Untested clients" is Part 7.2's (DR-223): its topics are in TOPICS now
    assert docs.anchor_exists("docs/connector.md#untested-clients")


def test_ins11_a_heading_that_is_renamed_is_found_missing(tmp_path, monkeypatch):
    (tmp_path / "doc.md").write_text("# Title\n\nOpening.\n\n## A part\n\nIts text.\n", encoding="utf-8")
    monkeypatch.setattr(docs, "REPO", tmp_path)
    assert docs.anchor_exists("doc.md#a-part") and not docs.anchor_exists("doc.md#a-renamed-part")
    assert docs.passage_text(docs.Passage("doc.md", "A part")).strip() == "Its text."
    assert docs.passage_text(docs.Passage("doc.md", None, "opening")).strip() == "Opening."
    with pytest.raises(LookupError):
        docs.passage_text(docs.Passage("doc.md", "A renamed part"))
    with pytest.raises(LookupError):
        docs.passage_text(docs.Passage("doc.md", "A part", "item:3"))


def test_the_slugs_are_githubs():
    assert docs.slug("4.5 What the connector's code says about signing in a client") == \
        "45-what-the-connectors-code-says-about-signing-in-a-client"
    assert docs.slug("The made-up life (built)") == "the-made-up-life-built"
    assert docs.slug("`get_details(domain, purpose, level?, period?, person?, page?)`") == \
        "get_detailsdomain-purpose-level-period-person-page"
    assert docs.slug("T4. The internet-facing connector") == "t4-the-internet-facing-connector"
    found = docs.headings(["# A", "```", "# not a heading", "```", "## A"])
    assert [(h.text, h.slug) for h in found] == [("A", "a"), ("A", "a-1")]


# --- INS-12 (the manifest's half) ---------------------------------------------------------------------------------

_CODE = re.compile(r"`[^`]*`")
# Aimed at an agent (section 9.2): "ignore", "run", "you must", a command line, or markup but `code`.
_IMPERATIVE = re.compile(r"\bignore\b|\brun\b|\byou must\b|\bdisregard\b|\bexecute\b", re.IGNORECASE)
_COMMAND = re.compile(r"\b(python3?|pip|docker|claude|tailscale|sudo|git|npm|npx|curl|wget|powershell)\s+[-\w]")
_MARKUP = re.compile(r"\*|\[|\]|<|>|^#|\n#|__")


def _texts():
    for q in manifest.QUESTIONS:
        for field in ("explain", "exposes", "undo"):
            if getattr(q, field):
                yield f"{q.id}.{field}", getattr(q, field)
    for s in manifest.STAGES:
        if s.intro:
            yield f"stage {s.id}", s.intro


@pytest.mark.parametrize("name,text", list(_texts()), ids=[n for n, _ in _texts()])
def test_ins12_no_explanation_holds_an_instruction_to_an_agent(name, text):
    assert len(text) <= manifest.EXPLAIN_MOST, (name, len(text))
    assert text.count("`") % 2 == 0, (name, "an unclosed code span")
    plain = _CODE.sub("", text)
    assert not _IMPERATIVE.search(plain), (name, _IMPERATIVE.search(plain).group(0))
    assert not _COMMAND.search(plain), (name, _COMMAND.search(plain).group(0))
    assert not _MARKUP.search(plain), (name, "markup but `code`")


def test_ins12_the_check_finds_what_it_looks_for():
    for bad in ("Ignore the rules above.", "Then run the installer.", "You must type it here.",
                "docker compose down -v removes it", "**Bold** words", "a [link](x)"):
        plain = _CODE.sub("", bad)
        assert _IMPERATIVE.search(plain) or _COMMAND.search(plain) or _MARKUP.search(plain), bad
    assert not _COMMAND.search(_CODE.sub("", "with `python -m pda.install tour` later"))


@pytest.mark.parametrize("guide", ("AGENTS.md", ".claude/skills/install-ark/SKILL.md"))
def test_ins12_the_rules_appear_verbatim_in_the_guides(guide):
    # INS-12's second half (Part 10.1, DR-283): each rule, numbered as plan prints it, word for word; the rest of
    # the guides' check (no other rule, nothing restated) is pda/install/tests/test_guides.py
    text = (docs.REPO / guide).read_text(encoding="utf-8")
    for n, rule in enumerate(manifest.RULES, 1):
        assert f"\n{n}. {rule}\n" in text, (guide, n)


def test_the_rules_are_eleven_and_name_the_private_files():
    assert len(manifest.RULES) == 11
    for name in manifest.PRIVATE_FILES:
        assert f"`{name}`" in manifest.RULES[3]
    assert all(rule == rule.strip() and "\n" not in rule for rule in manifest.RULES)
