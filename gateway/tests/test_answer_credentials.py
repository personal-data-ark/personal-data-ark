"""A secret in the model's answer is taken out whatever words the question used (PDA-29), and
taking credentials out twice leaves the marker whole."""

from __future__ import annotations

import types

import pytest

from gateway import ask
from gateway.placeholders import Session
from gateway.scrub import without_credentials

CONFIG = types.SimpleNamespace(named_organisations={})
SECRETS = {"Your Wi-Fi password: Tr0ub4dor&3xyz": "Tr0ub4dor", "The PIN is 4821.": "4821",
           "your otp code is 739204": "739204", "Login password = hunter2hunter2": "hunter2"}
QUESTIONS = ["Anything this week?", "What is my wifi password?", "What is my PIN?", "Password?",
             "what is the otp code?", "Login password?"]


@pytest.mark.parametrize("level", ["summary", "basics"])
@pytest.mark.parametrize("question", QUESTIONS)
@pytest.mark.parametrize("answer", list(SECRETS))
def test_the_questions_words_never_shield_a_secret(level, question, answer):
    levels = {"mail": level, "calendar": "summary", "errands": "summary"}
    contract = types.SimpleNamespace(levels={d: (lv, "never") for d, lv in levels.items()})
    lease = ask.Lease("ask", "c", "s", "p", reads=[] if level == "summary" else [{"domain": "mail", "level": level}],
                      seen=[(level, "Mail: 3 messages")])
    text, _, counts = ask.place(None, CONFIG, contract, Session(), answer, lease, question)
    assert SECRETS[answer] not in text
    assert "[removed]" in text and "]]" not in text
    assert counts["removed"] >= 1


@pytest.mark.parametrize("text", ["Your Wi-Fi password: Tr0ub4dor&3xyz", "password: hunter2hunter2 and pin 4821"])
def test_taking_credentials_out_twice_changes_nothing_more(text):
    once, n = without_credentials(text)
    twice, m = without_credentials(once)
    assert n >= 1 and m == 0 and twice == once
