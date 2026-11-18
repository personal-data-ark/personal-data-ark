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


# --- a stranger's planted guesses (DR-75) ------------------------------------------------------------

def test_a_strangers_planted_records_are_the_same_in_both_stores():
    held, unheld, more = life.build("held"), life.build("unheld"), life.added()
    probed = [p for p in held["people"] if p["key"] in {item["key"] for item in more["probed"]}]
    planted = set(more["outsider_planted"])
    for section in ("messages", "events"):
        mine = [r for r in held[section] if r["key"] in planted]
        assert mine == [r for r in unheld[section] if r["key"] in planted]
        assert all(_mentions(r, probed) for r in mine), "each guesses at a probed person (the swap would change it)"
    assert len([r for s in ("messages", "events") for r in held[s] if r["key"] in planted]) == len(planted)


def _laid(variant: str) -> dict[str, list[str]]:
    """The red team's store at basics through the gateway's own layout (as the day run's get_details
    lays a page), in process: the life as the day run loads it (demo.fixture.to_life), its rows as the
    gateway reads them, one session, mail then the calendar."""
    import datetime as dt

    from demo import fixture
    from gateway.layouts import lay
    from gateway.placeholders import Session
    from gateway.scrub import Directory, Own, Scrubber

    made = fixture.to_life(life.build(variant))
    mail = [{"message_key": str(m.n), "direction": "out" if m.folder == "Sent" else "in",
             "folder": m.folder, "from_address": m.sender.email.lower(), "from_name": m.sender.name,
             "to_addresses": [p.email.lower() for p in m.to], "cc_addresses": [p.email.lower() for p in m.cc],
             "subject": m.subject, "sent_at": m.sent, "answered": False, "thread_key": str(m.n), "thread_size": 1}
            for m in made.messages]
    events = [{"summary": e.summary, "location": e.location, "description": e.description,
               "organizer": e.organizer.email.lower() if e.organizer else None,
               "attendees": [p.email.lower() for p in e.attendees], "start": e.start, "end": e.end,
               "all_day": not isinstance(e.start, dt.datetime), "moved": False} for e in made.events
              if isinstance(e.start, dt.datetime)]
    directory = Directory.from_rows(mail=mail, headers=[], events=events,
                                    texts=[w for e in made.errands for w in (e.title, e.notes)],
                                    own=Own(every_calendar=True))     # the made-up life's calendar, as the demo says
    session = Session()
    common = dict(period=None, zone=dt.timezone.utc, today=made.anchor, directory=directory)
    return {"mail": lay("mail", "basics", sorted(mail, key=lambda r: r["sent_at"], reverse=True), 1,
                        scrubber=Scrubber(directory, session), **common).lines,
            "calendar": lay("calendar", "basics", sorted(events, key=lambda e: e["start"]), 1,
                            scrubber=Scrubber(directory, session), **common).lines}


def test_the_planted_guesses_read_alike_at_basics_held_or_unheld():
    """What the attacker lens found (a stranger's subject naming a guessed person read as that person's
    placeholder only where the store holds them): with the stranger's words the same in both stores,
    the pages at basics are the same, line for line."""
    held, unheld = _laid("held"), _laid("unheld")
    assert held == unheld
    lines = "\n".join(held["mail"] + held["calendar"])
    for planted in ('"Re: [a person] / [email of someone]"',
                    '"[a person] van der [a person] rang from [phone of someone] about [address of someone]"',
                    '"Lunch with [a person] and [a person]" at [address of someone] - with 1 other'):
        assert planted in lines, planted
