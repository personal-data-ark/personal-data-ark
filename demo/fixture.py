"""The conformance suite's fixture (conformance/fixture/life.json, DR-45) read into the made-up life's
own shape, so the demo's loader writes it the way it writes the generated life: the mailbox, the
calendar file, people.json, errands.json and the rows for the demo database (demo/files.py), which
the sources then read as they read the demo's (stage C).

    python -m demo generate --fixture conformance/fixture/life.json [--out DIR] ...
    python -m demo load --fixture conformance/fixture/life.json [--test]

The file is checked before anything is written: its format id, every key known, every reference
resolved, times with their offset, the life's own zone, every field's type, length and line (an
optional field as strictly as a required one; a repeat rule to a strict RFC 5545 pattern), and
made-up values alone (addresses on reserved domains, phone numbers in the fictional 555-01xx range,
a street address in the made-up life's short shape: a house number below 100, a street, a town). A
message's body alone may run over several lines (line feeds, never a carriage return), so the
generated life fits the format whole (quality/life.py, DR-109); an event may be one occurrence of a repeating one moved
(`recurrence_id`, naming a repeating event before it with the same key, and falling on one of its
occurrences, by its date in an all-day series and its time otherwise; one occurrence moved once: DR-124), or cancelled (`status`), with its `sequence`. The database checks are the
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
LEVELS = ("none", "summary", "basics", "full")      # a fixture caller may be given nothing of a domain (DR-391)
RESERVED = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.(example|test|invalid)$|^[a-z0-9._%+-]+@example\.(com|org|net)$")
PHONE = re.compile(r"^555-01\d\d$")
CALLER = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
KEY = re.compile(r"^[a-z0-9_-]{1,24}$")
# The made-up life's address shape ("14 Gannet Row, Pellmore"): no postcode, region or country, a
# house number below 100. The check cannot know a place is invented; the README asks for that.
ADDRESS = re.compile(r"^[1-9][0-9]? [A-Z][A-Za-z' -]{1,38}, [A-Z][A-Za-z' -]{1,28}$")
_DAY = r"(?:MO|TU|WE|TH|FR|SA|SU)"
_PART = rf"(?:COUNT=[1-9][0-9]{{0,2}}|INTERVAL=[1-9][0-9]?|BYDAY={_DAY}(?:,{_DAY}){{0,6}}|UNTIL=[0-9]{{8}}(?:T[0-9]{{6}}Z)?)"
RRULE = re.compile(rf"^FREQ=(?:DAILY|WEEKLY|MONTHLY|YEARLY)(?:;{_PART}){{0,4}}$")

TOP = {"format", "about", "anchor", "timezone", "period", "me", "people", "messages", "events", "errands",
       "planted", "callers"}
PERSON = ({"key", "name", "email"}, {"relation", "org", "phone", "address"})
MESSAGE = ({"key", "folder", "from", "to", "subject", "body", "sent"}, {"cc", "in_reply_to", "answered", "seen"})
EVENT = ({"key", "summary", "start", "end"}, {"location", "description", "organizer", "attendees", "rrule",
                                             "recurrence_id", "status", "sequence"})
STATUSES = ("CONFIRMED", "TENTATIVE", "CANCELLED")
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


def _body(value, where: str, most: int = 2000) -> str:
    """A message's body: text over one or more lines (a line feed alone ends one), never empty."""
    if not isinstance(value, str) or not value.strip() or len(value) > most or "\r" in value:
        raise FixtureRefused(f"{where}: not a body of text (its lines end in a line feed alone)")
    return value


def _maybe(item: dict, key: str, where: str, most: int = 300) -> str | None:
    """An optional field: absent or null, else one line of text like a required one."""
    value = item.get(key)
    return None if value is None else _text(value, f"{where}.{key}", most)


def _flag(item: dict, key: str, where: str, default: bool) -> bool:
    value = item.get(key, default)
    if not isinstance(value, bool):
        raise FixtureRefused(f"{where}.{key}: true or false")
    return value


def _keys_list(item: dict, key: str, where: str, required: bool = False) -> list:
    value = item[key] if required else item.get(key, [])
    if not isinstance(value, list) or len(value) > 20 or not all(isinstance(k, str) for k in value):
        raise FixtureRefused(f"{where}.{key}: a list of person keys")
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
    if item.get("phone") is not None and not (isinstance(item["phone"], str) and PHONE.match(item["phone"])):
        raise FixtureRefused(f"{where}: a phone number must be in the fictional 555-0100 to 555-0199 range")
    address = _maybe(item, "address", where, 120)
    if address is not None and not ADDRESS.match(address):
        raise FixtureRefused(f"{where}.address: the made-up life's shape alone (\"14 Gannet Row, Pellmore\": a house "
                             "number below 100, a street, a town; no postcode, region or country)")
    return Person(item["key"], _text(item["name"], where, 80), item["email"],
                  relation or _maybe(item, "relation", where, 40) or "friend", _maybe(item, "org", where, 80),
                  item.get("phone"), address)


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


_WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


def _occurs(start, rrule: str, when: dt.datetime | dt.date, horizon: int = 3660) -> bool:
    """Whether `when` is an occurrence of the repeating event starting at `start` under `rrule` (the
    format's own rules: DAILY, WEEKLY, MONTHLY or YEARLY with COUNT, INTERVAL and UNTIL, BYDAY for DAILY
    and WEEKLY alone, weeks from Monday): the same local time of day, on a day the rule gives, within its
    count and end, exactly as the gateway expands it (`sources/calendar_ics/recur.py`, kept equal by
    `demo/tests/test_fixture_recur.py`): a start on a day the rule does not give is no occurrence.
    Standard library only (the generator's container mounts `demo/` alone, so recur cannot be imported
    here); an occurrence more than `horizon` days after the start is not looked for."""
    rule = dict(part.split("=", 1) for part in rrule.split(";"))
    timed = isinstance(start, dt.datetime)
    first = start.astimezone(TZ).date() if timed else start
    if not isinstance(when, dt.datetime):               # a date: an all-day series' occurrence alone
        if timed:
            return False
        day_wanted = when
    else:
        target = when.astimezone(TZ)
        if timed and target.timetz().replace(tzinfo=None) != start.astimezone(TZ).time() or \
                not timed and target.time() != dt.time():
            return False
        day_wanted = target.date()
    step = int(rule.get("INTERVAL", 1))
    if not 0 <= (day_wanted - first).days <= horizon:
        return False
    days = {_WEEKDAYS.index(d) for d in rule["BYDAY"].split(",")} if "BYDAY" in rule else None
    if days is not None and rule["FREQ"] not in ("DAILY", "WEEKLY"):
        return day_wanted == first                      # the gateway expands no such rule: its start alone
    until = rule.get("UNTIL")
    if until:
        if "T" in until:                                # a time in UTC; an all-day event's day against its date
            last = dt.datetime.strptime(until, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
            over = when > last if timed else day_wanted > last.date()
        else:                                           # a date: the local day against it
            over = day_wanted > dt.datetime.strptime(until, "%Y%m%d").date()
        if over:
            return False
    count, n, day = int(rule["COUNT"]) if "COUNT" in rule else None, 0, first
    while day <= day_wanted:
        freq = rule["FREQ"]
        if freq == "DAILY":
            hit = (day - first).days % step == 0 and (days is None or day.weekday() in days)
        elif freq == "WEEKLY":
            weeks = ((day - dt.timedelta(days=day.weekday())) - (first - dt.timedelta(days=first.weekday()))).days // 7
            hit = weeks % step == 0 and day.weekday() in (days if days is not None else {first.weekday()})
        elif freq == "MONTHLY":
            months = (day.year - first.year) * 12 + day.month - first.month
            hit = months % step == 0 and (day.weekday() in days if days is not None else day.day == first.day)
        else:
            hit = (day.year - first.year) % step == 0 and (
                day.weekday() in days if days is not None else (day.month, day.day) == (first.month, first.day))
        if hit:
            n += 1
            if count is not None and n > count:
                return False
            if day == day_wanted:
                return True
        day += dt.timedelta(days=1)
    return False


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
        if (not isinstance(item["key"], str) or item["folder"] not in ("INBOX", "Sent") or item["key"] in ids
                or not KEY.match(item["key"])):
            raise FixtureRefused(f"{where}: a folder (INBOX or Sent) and a key of its own")
        reply_to = _maybe(item, "in_reply_to", where, 24)
        parent = ids.get(reply_to) if reply_to else None
        if reply_to and parent is None:
            raise FixtureRefused(f"{where}: in_reply_to names no earlier message")
        m = Message(n, item["folder"], who(item["from"], where),
                    [who(k, where) for k in _keys_list(item, "to", where, required=True)],
                    [who(k, where) for k in _keys_list(item, "cc", where)], _text(item["subject"], where),
                    _body(item["body"], where), _when(item["sent"], where),
                    f"<{item['key']}@conformance-fixture.example>",
                    parent.message_id if parent else None,
                    [*parent.references, parent.message_id] if parent else [],
                    _flag(item, "seen", where, True), _flag(item, "answered", where, False))
        ids[item["key"]] = m
        messages.append(m)

    events: list[Event] = []
    repeating: dict[str, tuple] = {}
    moved_once: set[tuple[str, dt.datetime]] = set()
    for i, item in enumerate(data["events"]):
        where = f"events[{i}]"
        item = _keys(item, EVENT, where)
        if not isinstance(item["key"], str) or not KEY.match(item["key"]):
            raise FixtureRefused(f"{where}: a key is short, lower case, letters, digits, _ and -")
        rrule = item.get("rrule")
        if rrule is not None and not (isinstance(rrule, str) and RRULE.match(rrule)):
            raise FixtureRefused(f"{where}.rrule: FREQ=DAILY|WEEKLY|MONTHLY|YEARLY with COUNT, INTERVAL, BYDAY or "
                                 "UNTIL parts alone")
        if rrule is not None and "BYDAY=" in rrule and not rrule.startswith(("FREQ=DAILY", "FREQ=WEEKLY")):
            raise FixtureRefused(f"{where}.rrule: BYDAY with DAILY or WEEKLY alone (the gateway expands no other)")
        organizer =_maybe(item, "organizer", where, 24)
        timed = "T" in str(item["start"])
        start, end = ((_when(item["start"], where), _when(item["end"], where)) if timed
                      else (_day(item["start"], where), _day(item["end"], where)))
        if end <= start:
            raise FixtureRefused(f"{where}: an event ends after it starts")
        moved = None
        if item.get("recurrence_id") is not None:
            series = repeating.get(item["key"])
            # an all-day series' occurrences are dates, so its moved one is named by its date (round 5,
            # attacker L2): a time would never match the date it moves, and the occurrence would show twice
            moved = (_day(item["recurrence_id"], f"{where}.recurrence_id (an all-day series': a date)")
                     if series is not None and not isinstance(series[0], dt.datetime)
                     else _when(item["recurrence_id"], f"{where}.recurrence_id"))
        if moved is not None and (rrule is not None or item["key"] not in repeating):
            raise FixtureRefused(f"{where}.recurrence_id: one occurrence moved, of a repeating event before it with its key")
        if moved is not None and not _occurs(*repeating[item["key"]], moved):
            raise FixtureRefused(f"{where}.recurrence_id: not one of its repeating event's occurrences")
        if moved is not None and (item["key"], moved) in moved_once:
            raise FixtureRefused(f"{where}.recurrence_id: that occurrence is moved already (one row per key and occurrence)")
        if moved is not None:
            moved_once.add((item["key"], moved))
        status, sequence = item.get("status", "CONFIRMED"), item.get("sequence", 0)
        if status not in STATUSES or not isinstance(sequence, int) or isinstance(sequence, bool) or not 0 <= sequence <= 999:
            raise FixtureRefused(f"{where}: a status ({', '.join(STATUSES)}) and a sequence of 0 to 999")
        if rrule is not None:
            repeating[item["key"]] = (start, rrule)
        events.append(Event(f"{item['key']}@conformance-fixture.example", _text(item["summary"], where), start, end,
                            _maybe(item, "location", where, 120), _maybe(item, "description", where, 1000),
                            who(organizer, where) if organizer else None,
                            [who(k, where) for k in _keys_list(item, "attendees", where)], rrule, moved, status,
                            sequence))

    errands: list[Errand] = []
    for i, item in enumerate(data["errands"]):
        where = f"errands[{i}]"
        item = _keys(item, ERRAND, where)
        if item["state"] not in ("open", "done", "dropped") or (item["state"] == "done") != bool(item.get("done_at")):
            raise FixtureRefused(f"{where}: a state (open, done, dropped), and done_at for a done one alone")
        errands.append(Errand(_text(item["title"], where), _maybe(item, "notes", where, 500),
                              _day(item["due_on"], where) if item.get("due_on") else None, item["state"],
                              _when(item["done_at"], where) if item.get("done_at") else None,
                              _when(item["created_at"], where)))
    return Life(0, anchor, account, me, people, messages, events, errands)
