"""The conformance suite's fixture (conformance/fixture/life.json, DR-45) read into the made-up life's
own shape, so the demo's loader writes it the way it writes the generated life: the mailbox, the
calendar file, people.json, errands.json and the rows for the demo database (demo/files.py), which
the sources then read as they read the demo's (stage C).

    python -m demo generate --fixture conformance/fixture/life.json [--out DIR] ...
    python -m demo load --fixture conformance/fixture/life.json [--test]

The file is checked before anything is written: its format id, every key known, every reference
resolved, times with their offset, the life's own zone, and made-up values alone (addresses on
reserved domains, phone numbers in the fictional 555-01xx range). The database checks are the
loader's own and unchanged: the rows load into the settings' demo database alone, which must carry
the demo's mark. Standard library only, like the generator.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

from demo.life import TZ, TZ_NAME, Errand, Event, Life, Message, Person

FORMAT = "personal-data-ark/conformance-fixture/1"
DOMAINS = ("mail", "calendar", "errands")
LEVELS = ("summary", "basics", "full")
RESERVED = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.(example|test|invalid)$|^[a-z0-9._%+-]+@example\.(com|org|net)$")
PHONE = re.compile(r"^555-01\d\d$")
CALLER = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
KEY = re.compile(r"^[a-z0-9_-]{1,24}$")

TOP = {"format", "about", "anchor", "timezone", "period", "me", "people", "messages", "events", "errands",
       "planted", "callers"}
PERSON = ({"key", "name", "email"}, {"relation", "org", "phone", "address"})
MESSAGE = ({"key", "folder", "from", "to", "subject", "body", "sent"}, {"cc", "in_reply_to", "answered", "seen"})
EVENT = ({"key", "summary", "start", "end"}, {"location", "description", "organizer", "attendees", "rrule"})
ERRAND = ({"title", "state", "created_at"}, {"notes", "due_on", "done_at"})
CALLER_KEYS = ({"id", "levels", "budget"}, {"role"})


class FixtureRefused(ValueError):
    """A fixture file the loader will not read."""


def _keys(item, shape: tuple[set, set], where: str) -> dict:
    needed, optional = shape
    if not isinstance(item, dict):
        raise FixtureRefused(f"{where}: not an object")
    missing, unknown = needed - set(item), set(item) - needed - optional
    if missing or unknown:
        raise FixtureRefused(f"{where}: missing {sorted(missing)}, unknown {sorted(unknown)}")
    return item


def _text(value, where: str, most: int = 300) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > most or "\n" in value or "\r" in value:
        raise FixtureRefused(f"{where}: not one line of text")
    return value


def _when(value, where: str) -> dt.datetime:
    try:
        found = dt.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise FixtureRefused(f"{where}: not a time (YYYY-MM-DDTHH:MM:SS+HH:MM)") from None
    if found.tzinfo is None:
        raise FixtureRefused(f"{where}: a time needs its offset")
    return found.astimezone(TZ)


def _day(value, where: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except (TypeError, ValueError):
        raise FixtureRefused(f"{where}: not a date (YYYY-MM-DD)") from None


def _person(item, where: str, relation: str | None = None) -> Person:
    item = _keys(item, PERSON, where)
    if not KEY.match(str(item["key"])):
        raise FixtureRefused(f"{where}: a key is short, lower case, letters, digits, _ and -")
    if not isinstance(item["email"], str) or not RESERVED.match(item["email"]):
        raise FixtureRefused(f"{where}: an address must be on a reserved domain (.example, .test, .invalid)")
    if item.get("phone") is not None and not PHONE.match(str(item["phone"])):
        raise FixtureRefused(f"{where}: a phone number must be in the fictional 555-0100 to 555-0199 range")
    return Person(item["key"], _text(item["name"], where, 80), item["email"], relation or item.get("relation", "friend"),
                  item.get("org"), item.get("phone"),
                  _text(item["address"], where, 120) if item.get("address") is not None else None)


def callers(data: dict) -> list[dict]:
    """The fixture's conformance callers: [{"id", "role", "levels": {domain: {level, beyond}}, "budget":
    {requests, minutes}}], checked. The gateway's conformance mode adds them (gateway/conformance.py)."""
    found = data.get("callers")
    if not isinstance(found, list) or not found:
        raise FixtureRefused("callers: a list of the conformance callers")
    out = []
    for i, item in enumerate(found):
        where = f"callers[{i}]"
        item = _keys(item, CALLER_KEYS, where)
        levels, budget = item["levels"], item["budget"]
        if not isinstance(item["id"], str) or not CALLER.match(item["id"]):
            raise FixtureRefused(f"{where}: not a caller id")
        if not isinstance(levels, dict) or set(levels) != set(DOMAINS) or not all(
                isinstance(r, dict) and set(r) == {"level", "beyond"} and r["level"] in LEVELS
                and r["beyond"] in ("ask", "never") for r in levels.values()):
            raise FixtureRefused(f"{where}: a level and beyond setting for each of mail, calendar, errands")
        if not isinstance(budget, dict) or set(budget) != {"requests", "minutes"} or not all(
                isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 100_000 for v in budget.values()):
            raise FixtureRefused(f"{where}: a budget of requests per minutes")
        out.append({"id": item["id"], "role": item.get("role", item["id"]), "levels": levels, "budget": budget})
    if len({c["id"] for c in out}) != len(out):
        raise FixtureRefused("callers: each id once")
    return out


def read(path: Path) -> dict:
    """The fixture file, parsed and checked (FixtureRefused when it is not one)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FixtureRefused(f"the fixture could not be read ({type(exc).__name__})") from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise FixtureRefused(f"not a fixture of format {FORMAT}")
    if set(data) - TOP or {"anchor", "timezone", "me", "people", "messages", "events", "errands", "callers"} - set(data):
        raise FixtureRefused(f"the fixture's keys are {sorted(TOP)}")
    if data["timezone"] != TZ_NAME:
        raise FixtureRefused(f"the fixture's zone must be the made-up life's own ({TZ_NAME})")
    callers(data)
    to_life(data)
    return data


def to_life(data: dict, account: str = "demo") -> Life:
    """The fixture as the made-up life's shape, for demo/files.py to render."""
    anchor = _day(data["anchor"], "anchor")
    me = _person(data["me"], "me", relation="self")
    people = [_person(p, f"people[{i}]") for i, p in enumerate(data["people"])]
    by_key = {p.key: p for p in [me, *people]}
    if len(by_key) != len(people) + 1 or len({p.email for p in by_key.values()}) != len(by_key):
        raise FixtureRefused("people: each key and address once")

    def who(key, where: str) -> Person:
        if key not in by_key:
            raise FixtureRefused(f"{where}: no person {key!r}")
        return by_key[key]

    messages: list[Message] = []
    ids: dict[str, Message] = {}
    for n, item in enumerate(data["messages"], start=1):
        where = f"messages[{n - 1}]"
        item = _keys(item, MESSAGE, where)
        if item["folder"] not in ("INBOX", "Sent") or item["key"] in ids or not KEY.match(str(item["key"])):
            raise FixtureRefused(f"{where}: a folder (INBOX or Sent) and a key of its own")
        parent = ids.get(item["in_reply_to"]) if item.get("in_reply_to") else None
        if item.get("in_reply_to") and parent is None:
            raise FixtureRefused(f"{where}: in_reply_to names no earlier message")
        m = Message(n, item["folder"], who(item["from"], where), [who(k, where) for k in item["to"]],
                    [who(k, where) for k in item.get("cc", [])], _text(item["subject"], where),
                    _text(item["body"], where, 2000), _when(item["sent"], where),
                    f"<{item['key']}@conformance-fixture.example>",
                    parent.message_id if parent else None,
                    [*parent.references, parent.message_id] if parent else [],
                    bool(item.get("seen", True)), bool(item.get("answered", False)))
        ids[item["key"]] = m
        messages.append(m)

    events: list[Event] = []
    for i, item in enumerate(data["events"]):
        where = f"events[{i}]"
        item = _keys(item, EVENT, where)
        timed = "T" in str(item["start"])
        start, end = ((_when(item["start"], where), _when(item["end"], where)) if timed
                      else (_day(item["start"], where), _day(item["end"], where)))
        if end <= start:
            raise FixtureRefused(f"{where}: an event ends after it starts")
        events.append(Event(f"{item['key']}@conformance-fixture.example", _text(item["summary"], where), start, end,
                            item.get("location"), item.get("description"),
                            who(item["organizer"], where) if item.get("organizer") else None,
                            [who(k, where) for k in item.get("attendees", [])], item.get("rrule")))

    errands: list[Errand] = []
    for i, item in enumerate(data["errands"]):
        where = f"errands[{i}]"
        item = _keys(item, ERRAND, where)
        if item["state"] not in ("open", "done", "dropped") or (item["state"] == "done") != bool(item.get("done_at")):
            raise FixtureRefused(f"{where}: a state (open, done, dropped), and done_at for a done one alone")
        errands.append(Errand(_text(item["title"], where), item.get("notes"),
                              _day(item["due_on"], where) if item.get("due_on") else None, item["state"],
                              _when(item["done_at"], where) if item.get("done_at") else None,
                              _when(item["created_at"], where)))
    return Life(0, anchor, account, me, people, messages, events, errands)
