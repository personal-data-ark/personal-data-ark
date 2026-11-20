"""The answers' check, the render and the read-back (docs/designs/install.md, sections 5.2 and 5.4; Part 1.3):
a render of the example's answers loads to the example's settings, the read-back of a render gives the same
answers, the same answers give the same bytes, and every answer is checked by `pda.settings` before anything
is rendered, its error named on the question that sets the key."""

from __future__ import annotations

import pytest

from pda import settings
from pda.install import engine, manifest
from pda.install.engine import AnswerError
from pda.install.manifest import Facts

BIG = Facts(nvidia=True, memory_mib=24576)
SMALL = Facts(nvidia=True, memory_mib=8192)
EVERYTHING = {
    "machine.assistant": "model", "assistant.small_gpu": True, "assistant.model": "qwen3.5:4b",
    "assistant.num_ctx": 131072, "demo.page": True, "tour.now": False, "tour.mock_ai": True,
    "connect.local": "stdio", "connect.funnel": True, "tunnel.tailnet": "example-tailnet.ts.net",
    "tunnel.connector_hostname": "demo-mcp", "connect.clients": ["claude.ai", "chatgpt"],
}


def _load(tmp_path, text: str | None) -> settings.Settings:
    if text is None:
        return settings.validate({}, "the example values")
    path = tmp_path / "settings.yaml"
    path.write_bytes(text.encode("utf-8"))
    return settings.load(path)


@pytest.mark.parametrize("facts", [Facts(), BIG], ids=["no-gpu", "big-gpu"])
def test_every_default_on_a_machine_where_they_are_the_examples_renders_no_file(facts, tmp_path):
    assert engine.render({}, facts) is None
    assert _load(tmp_path, None).data == settings.load(settings.EXAMPLE_FILE).data


def test_a_render_of_the_examples_answers_loads_to_the_examples_settings(tmp_path):
    example = settings.validate({})
    _, held = engine.read_back("")
    assert held == {}
    written = settings._read(settings.EXAMPLE_FILE)["assistant"]      # as written: null, not the model it means
    answers = {"machine.assistant": "model", **{f"assistant.{k}": written[k] for k in ("small_gpu", "model",
                                                                                       "num_ctx")}}
    text = engine.render(answers, BIG)
    assert text is None, "every value the example's: no file, and the example's values are the settings"
    assert _load(tmp_path, text).data == example.data


def test_a_small_gpus_default_is_rendered_and_loads(tmp_path):
    text = engine.render({"machine.assistant": "model"}, SMALL)
    assert text == engine.HEADER.format(version=manifest.MANIFEST_VERSION) + "assistant:\n  small_gpu: true\n"
    assert _load(tmp_path, text).get("assistant.small_gpu") is True


def test_the_read_back_of_a_render_gives_the_same_answers(tmp_path):
    text = engine.render(EVERYTHING, SMALL)
    version, held = engine.read_back(text)
    assert version == manifest.MANIFEST_VERSION
    keyed = {qid: value for qid, value in EVERYTHING.items() if manifest.BY_ID[qid].keys}
    assert held == {**keyed, "machine.assistant": "model", "connect.funnel": True}, "and the answers that ask them"
    loaded = _load(tmp_path, text)
    assert loaded.data == settings.validate(engine.would_be(EVERYTHING, SMALL)).data
    assert loaded.get("connector.clients") == ["claude.ai", "chatgpt"]
    assert loaded.connector_callers() == ("claude", "chatgpt")
    assert loaded.connector_public_url() == "https://demo-mcp.example-tailnet.ts.net"


def test_the_render_is_the_engines_form_and_the_same_bytes_for_the_same_answers():
    text = engine.render(EVERYTHING, SMALL)
    again = engine.render(dict(reversed(list(EVERYTHING.items()))), SMALL)
    assert text == again
    assert text.startswith("# Written by python -m pda.install (manifest 1): the demo, on the made-up life.\n")
    assert "\r" not in text and text.endswith("\n") and not text.startswith("﻿")
    body = [line for line in text.splitlines() if not line.startswith("#")]
    tops = [line.rstrip(":") for line in body if not line.startswith(" ")]
    assert tops == ["tunnel", "connector", "assistant"], "the example's order"
    for kept in ("store", "password", "callers", "ports", "demo"):
        assert kept not in tops


def test_a_question_not_asked_keeps_the_examples_value():
    """The tunnel's questions are asked with Funnel alone: without it, demo-mcp is not rendered."""
    without = {qid: value for qid, value in EVERYTHING.items() if manifest.BY_ID[qid].ask_if != "funnel_chosen"}
    without["connect.funnel"] = False
    text = engine.render(without, SMALL)
    assert "tunnel" not in text and "connector:" not in text
    assert engine.values(without, SMALL).get("tunnel.connector_hostname") is None
    assert engine.would_be({"connect.funnel": True})["tunnel"]["connector_hostname"] == "demo-mcp"


@pytest.mark.parametrize("answers,qid,words", [
    ({"connect.funnel": True, "tunnel.connector_hostname": "pda-page"}, "tunnel.connector_hostname", "must differ"),
    ({"connect.funnel": True, "tunnel.tailnet": "not a tailnet"}, "tunnel.tailnet", "tailnet"),
    ({"machine.assistant": "model", "assistant.num_ctx": 1024}, "assistant.num_ctx", "assistant.num_ctx"),
    ({"connect.funnel": True, "connect.clients": ["chatgpt"]}, "connect.clients", "must start with claude.ai"),
    ({"connect.funnel": True, "connect.clients": ["claude.ai", "grok"]}, "connect.clients", "does not list"),
])
def test_an_answer_pda_settings_refuses_is_refused_on_its_own_question(answers, qid, words):
    with pytest.raises(AnswerError) as caught:
        engine.render(answers, BIG)
    assert caught.value.qid == qid and words in caught.value.message


@pytest.mark.parametrize("answers,qid,words", [
    ({"made.up": 1}, "made.up", "not one of the installer's questions"),
    ({"connect.funnel": "tskey-made-up"}, "connect.funnel", "never an answer"),
    ({"machine.assistant": "gpu"}, "machine.assistant", "must be one of model, standin, none"),
    ({"demo.page": "yes"}, "demo.page", "true or false"),
    ({"machine.gpu": True}, "machine.gpu", "a check the engine runs"),
    ({"machine.assistant": "model", "assistant.num_ctx": "65536"}, "assistant.num_ctx", "whole number"),
])
def test_an_answer_of_the_wrong_kind_or_a_secret_is_refused(answers, qid, words):
    with pytest.raises(AnswerError) as caught:
        engine.check(answers)
    assert caught.value.qid == qid and words in caught.value.message


def test_answers_that_would_serve_own_data_are_refused(monkeypatch):
    real = engine.would_be
    monkeypatch.setattr(engine, "would_be", lambda answers, facts=Facts(): {**real(answers, facts),
                                                                             "gateway": {"mode": "own"}})
    with pytest.raises(AnswerError) as caught:
        engine.check({})
    assert caught.value.qid == "settings" and "runs the demo alone" in caught.value.message


def test_the_read_back_of_a_hand_edited_file_names_no_version_and_finds_its_answers():
    """A conditional answer brings the answer that asks it (install-1 review, L2)."""
    version, held = engine.read_back("assistant:\n  num_ctx: 131072\n# a comment of mine\n")
    assert version is None and held == {"assistant.num_ctx": 131072, "machine.assistant": "model"}
    assert engine.read_back("demo:\n  seed: 7\n")[1] == {}


@pytest.mark.parametrize("answers,qid", [
    ({"connect.clients": ["grok"]}, "connect.clients"),
    ({"connect.clients": ["claude.ai", "chatgpt"]}, "connect.clients"),
    ({"tunnel.connector_hostname": "BAD NAME!"}, "tunnel.connector_hostname"),
    ({"connect.funnel": False, "tunnel.tailnet": "example-tailnet.ts.net"}, "tunnel.tailnet"),
    ({"machine.assistant": "standin", "assistant.num_ctx": 65536}, "assistant.num_ctx"),
])
def test_an_answer_to_a_question_not_asked_is_refused_with_its_key(answers, qid):
    """install-1 review, L2: every answer given is checked, asked or not; one the other answers do not ask
    would be dropped without a word, so it is refused."""
    with pytest.raises(AnswerError) as caught:
        engine.check(answers, BIG)
    assert caught.value.qid == qid and "is not asked with these answers" in caught.value.message


def test_each_condition_names_the_answer_that_makes_it_true():
    assert set(manifest.CONDITION_ANSWERS) == set(manifest.CONDITIONS)
    for name, (gate, wanted) in manifest.CONDITION_ANSWERS.items():
        assert manifest.CONDITIONS[name]({gate: wanted}) and not manifest.BY_ID[gate].keys


def test_an_answer_not_asked_is_still_checked_for_its_kind():
    with pytest.raises(AnswerError) as caught:
        engine.check({"connect.clients": "chatgpt"})
    assert caught.value.qid == "connect.clients" and "list of names" in caught.value.message


@pytest.mark.parametrize("answers", [
    {"connect.funnel": True, "tunnel.tailnet": "example-tailnet.ts.net"},
    {"connect.funnel": True, "tunnel.tailnet": "example-tailnet.ts.net", "connect.clients": ["claude.ai", "chatgpt"]},
    {"machine.assistant": "model", "assistant.num_ctx": 131072},
])
def test_a_render_read_back_renders_the_same_bytes(answers):
    """install-1 review, L2: the read-back keeps the conditional answers (`connect.funnel`), so its answers
    pass the check and render the very same file."""
    text = engine.render(answers, BIG)
    assert text is not None
    _, held = engine.read_back(text)
    assert held.get("connect.funnel", False) == answers.get("connect.funnel", False)
    assert engine.render(held, BIG) == text


def test_leaf_keys_count_a_callers_mapping_as_one_setting():
    keys = engine.leaf_keys()
    assert "callers.chatgpt" in keys and "callers.chatgpt.mail" not in keys
    assert "store.roles.page.password" in keys and "gateway.named_organisations" in keys
