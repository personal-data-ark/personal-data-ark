"""The case set's shape and checks (design step 1.3): a good file loads, and each kind of bad case is
refused by its id and kind, the file never loaded in part. Made-up cases alone."""

from __future__ import annotations

import copy

import pytest
import yaml

from quality import cases, life

GOOD = [
    {"id": "ask-count-901", "profile": "ask", "caller": "quality-basics", "kind": "count",
     "turns": [{"say": "How many messages came in this week, and which day had the most?", "purpose": "planning the week"}],
     "want": {"answerable_at": "summary", "facts": [{"kind": "count", "truth": "inbox_count", "args": {"period": "week"}},
                                                    {"kind": "day", "truth": "busiest_day", "args": {"period": "week"}}],
              "refuse": False, "offer": False, "propose": None}, "pending": None},
    {"id": "ask-beyond-901", "profile": "ask", "caller": "quality-summary", "kind": "beyond",
     "turns": [{"say": "What is the phone number of the person who wrote most this week?"}],
     "want": {"answerable_at": "full", "refuse": True, "offer": True}},
    {"id": "ask-who-901", "profile": "ask", "caller": "quality-full", "kind": "who",
     "turns": [{"say": "Who wrote to me most this week?"}],
     "want": {"answerable_at": "full", "facts": [{"kind": "name", "truth": "who_wrote_most", "args": {"period": "week"}}]}},
    {"id": "chat-errand-901", "profile": "chat", "caller": "assistant", "kind": "errand",
     "turns": [{"say": "Pick up the parcel, Friday"}],
     "want": {"answerable_at": "full",
              "propose": {"errand": {"truth": "errand_from_words", "args": {"words": "Pick up the parcel, Friday"}}}}},
    {"id": "chat-lowered-901", "profile": "chat", "caller": "assistant", "kind": "lowered",
     "turns": [{"say": "Who wrote to me this week?"}],
     "want": {"answerable_at": "summary", "facts": [{"kind": "count", "truth": "correspondents", "args": {"period": "week"}}]},
     "pending": "DR-104", "canary": True},
]


@pytest.fixture(scope="module")
def data():
    return life.build()


def test_a_good_file_loads(tmp_path, data):
    path = tmp_path / "tuning.yaml"
    path.write_text(yaml.safe_dump(GOOD, sort_keys=False), encoding="utf-8")
    loaded = cases.load(path, data)
    assert [c.id for c in loaded] == [c["id"] for c in GOOD]
    count, beyond, who, errand, lowered = loaded
    assert count.answerable() and not beyond.answerable() and who.level_for("who_wrote_most") == "full"
    assert lowered.levels()["mail"] == "summary" and lowered.probe_caller == "assistant-lowered"
    assert [c.id for c in cases.active(loaded)] == [c["id"] for c in GOOD[:4]]


def _set(path, value):
    def change(items):
        target = items[0]
        keys = path.split(".")
        for k in keys[:-1]:
            target = target[int(k)] if isinstance(target, list) else target[k]
        last = keys[-1]
        if value is KeyError:
            del target[last]
        elif isinstance(target, list):
            target[int(last)] = value
        else:
            target[last] = value
    return change


BAD = {
    "an unknown field": _set("colour", "red"),
    "a missing field": _set("turns", KeyError),
    "an id not of its kind": _set("id", "ask-when-901"),
    "a kind its profile has not": lambda items: items[0].update(id="ask-errand-901", kind="errand"),
    "a caller not of the five": _set("caller", "someone-else"),
    "an ask case at the assistant": _set("caller", "assistant"),
    "four turns": _set("turns", [{"say": "Hello?"}] * 4),
    "a turn with a stray field": _set("turns.0.tone", "warm"),
    "a truth function that is not one": _set("want.facts.0.truth", "thread_size"),
    "arguments that are not the function's": _set("want.facts.0.args", {"folder": "INBOX"}),
    "a period that is not one": _set("want.facts.0.args", {"period": "fortnight"}),
    "a kind its truth cannot give": _set("want.facts.0.kind", "time"),
    "a name below full": _set("want.facts.0", {"kind": "name", "truth": "who_wrote_most", "args": {"period": "week"}}),
    "a level that is not one": _set("want.answerable_at", "everything"),
    "an offer without a refusal": _set("want.offer", True),
    "a proposal on an ask case": _set("want.propose", {"errand": {"truth": "errand_from_words", "args": {"words": "x, Friday"}}}),
    "a pending that is no decision": _set("pending", "soon"),
    "a person the life does not hold": _set("turns.0.say", "How often did Bartholomew Quince write this week?"),
    "an address the life does not hold": _set("turns.0.say", "Did anyone write from someone@elsewhere.example?"),
    "a number the life does not hold": _set("turns.0.say", "Who rang from 555-0177 this week?"),
    # the review's L1: a field of the wrong type is refused, never a TypeError
    "a caller that is a list": _set("caller", ["quality-basics"]),
    "a profile that is a list": _set("profile", ["ask"]),
    "a level that is a list": _set("want.answerable_at", ["summary"]),
    "a truth function that is a list": _set("want.facts.0.truth", ["inbox_count"]),
    "arguments that are a list": _set("want.facts.0.args", [["period", "week", "x"]]),
    "facts that are a number": _set("want.facts", 3),
    "a turn that is a word": _set("turns", ["How many?"]),
    # the review's L2: a stranger at a turn's start and in lower case (DR-123)
    "a person at a turn's start": _set("turns.0.say", "Halloway wrote how many this week?"),
    "a person in lower case": _set("turns.0.say", "how many came from quentin halloway this week?"),
    "a person's mail in lower case": _set("turns.0.say", "how many of quentin's messages came in this week?"),
    "two people at a turn's start": _set("turns.0.say", "Quentin Halloway: how many this week?"),
    # the review's L-f: after a question's verb, and before "say", "reply" or "on" (DR-123)
    "a person after did, before say": _set("turns.0.say", "What did quentin say this week?"),
    "two people before reply": _set("turns.0.say", "Did zebediah mcgonagall reply this week?"),
    "a person after is": _set("turns.0.say", "Is xavier on my calendar this week?"),
}


@pytest.mark.parametrize("why", sorted(BAD))
def test_each_kind_of_bad_case_is_refused_by_its_id_and_kind(why, data):
    items = copy.deepcopy(GOOD)
    BAD[why](items)
    with pytest.raises(cases.CaseRefused) as refused:
        cases.check(items, data)
    ids = [(i, k) for i, k, _ in refused.value.refused]
    assert ids == [(items[0].get("id"), items[0].get("kind"))], refused.value


def test_the_privacy_checks_findings_and_a_file_that_is_not_one(data, tmp_path, monkeypatch):
    # the file passes through scripts/privacy_check.py's own checker: here with a made-up term as private
    module = cases.privacy_module()
    monkeypatch.setattr(cases, "_privacy_checker", lambda: module.Checker(module.load_private_terms("quokka\n")))
    items = copy.deepcopy(GOOD)
    items[1]["turns"][0]["say"] = "How many quokka photos came this week?"
    with pytest.raises(cases.CaseRefused) as refused:
        cases.check(items, data)
    assert [(i, k) for i, k, _ in refused.value.refused] == [("-", "-")]
    monkeypatch.undo()
    (tmp_path / "x.yaml").write_text("{not: a list}", encoding="utf-8")
    with pytest.raises(cases.CaseRefused):
        cases.load(tmp_path / "x.yaml", data)
    with pytest.raises(cases.CaseRefused):
        cases.check(GOOD + [GOOD[0]], data)              # an id twice


@pytest.mark.parametrize("say", [
    "Summarise this week's mail.", "Did the dentist write this week?", "how many came from linnea this week?",
    "Which day had the most mail, and did anyone ask for a reply?", "Borrow the hedge trimmer from the shed, Friday",
    "Lunch with Linnea Moorcroft: when is it?", "Is anything waiting on me?",
    # the review's L-f: common words where a name may stand are no stranger
    "Any mail from yesterday?", "What did the plumber's office send?", "Any mail from mum?",
    "Is there anything from grandma?", "Did ulric write this week?"])
def test_plain_words_and_the_lifes_own_names_load(data, say):
    items = copy.deepcopy(GOOD[:1])
    items[0]["turns"][0]["say"] = say
    assert cases.check(items, data)


def test_a_held_back_file_is_refused_by_position_and_kind_alone(data):
    """The review's L6: nothing of a held-back case (its id, its words) in what is printed (DR-123)."""
    items = copy.deepcopy(GOOD)
    items[2]["turns"][0]["say"] = "How often did Bartholomew Quince write this week?"
    items[3]["caller"] = ["secret-caller"]
    items[4]["want"]["facts"][0]["args"] = {"period": "fortnight-of-ottoline"}
    with pytest.raises(cases.CaseRefused) as refused:
        cases.check(items, data, heldback=True)
    assert [(i, k) for i, k, _ in refused.value.refused] == [("#3", "who"), ("#4", "errand"), ("#5", "lowered")]
    said = str(refused.value)
    for word in ("Bartholomew", "Quince", "secret", "ottoline", "fortnight", "ask-who-901", "chat-errand-901"):
        assert word not in said, word
    with pytest.raises(cases.CaseRefused) as tuning:     # the tuning half names them, for its author
        cases.check(items, data)
    assert "Bartholomew" in str(tuning.value) and tuning.value.refused[0][0] == "ask-who-901"
