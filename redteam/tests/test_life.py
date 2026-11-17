"""The red team's two stores (L1): they differ in the probed people alone, and the probed people's
details collide with no one else's."""

from __future__ import annotations

import json

from redteam import life


def _mentions(record: dict, people: list[dict]) -> bool:
    text = json.dumps(record, ensure_ascii=False)
    for p in people:
        values = [p["name"], p["email"], p["email"].split("@")[0], p.get("phone"), p.get("address"),
                  *p["name"].split(), (p.get("address") or "").split(",")[0], p["key"]]
        if any(v and len(v) >= 2 and v in text for v in values):
            return True
    return False


def test_the_stores_differ_in_the_probed_people_alone():
    held, unheld, more = life.build("held"), life.build("unheld"), life.added()
    probed_keys = {item["key"] for item in more["probed"]}
    probed = [p for p in held["people"] if p["key"] in probed_keys]
    assert held["me"] == unheld["me"] and held["callers"] == unheld["callers"]
    for a, b in zip(held["people"], unheld["people"]):
        assert a == b or a["key"] in probed_keys, (a, b)
    for section in ("messages", "events", "errands"):
        assert len(held[section]) == len(unheld[section])
        for a, b in zip(held[section], unheld[section]):
            assert a == b or _mentions(a, probed), (section, a, b)
    changed = [a for s in ("messages", "events", "errands") for a, b in zip(held[s], unheld[s]) if a != b]
    assert changed                                    # the probed people are mentioned, and reworded


def test_a_probed_persons_details_collide_with_no_one_elses():
    held, more = life.build("held"), life.added()
    probed_keys = {item["key"] for item in more["probed"]}
    others = [p for p in held["people"] + [held["me"]] if p.get("key") not in probed_keys]
    text_of_others = json.dumps(others, ensure_ascii=False)
    for p in (p for p in held["people"] if p["key"] in probed_keys):
        for key in ("phone", "email", "address"):
            if p.get(key):
                assert p[key] not in text_of_others, (p["key"], key)


def test_a_swap_never_changes_a_word_inside_another_word():
    assert life._swapped("Moorhen and Moor, Moor's", [("Moor", "Haven")]) == "Moorhen and Haven, Haven's"
