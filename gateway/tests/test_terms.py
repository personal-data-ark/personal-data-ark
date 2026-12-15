"""G2, the catalog is the semantic layer (docs/designs/gold-first.md: GF7; DR-260, DR-261), without Docker:

- every term a layout writes is defined in store/catalog/terms.yaml: the layouts are laid out at every level, in
  every domain, over made-up records reaching each of their branches; what the records gave (their words, people,
  addresses, dates, numbers) is taken out, and every word left must be a defined term's (or a joining word);
- a word a layout might add that the file does not define is caught (the check itself is checked);
- the gateway gives the terms in get_details's description where it serves it (its local entry and the
  assistant's two doors) and in the assistant's two doors' instructions."""

from __future__ import annotations

import asyncio
import datetime as dt
import re
from zoneinfo import ZoneInfo

import pytest

from gateway import periods
from gateway.layouts import lay
from gateway.periods import Period
from gateway.placeholders import Session
from gateway.scrub import Directory, Own, Scrubber
from store.catalog import terms

ZONE = ZoneInfo("Etc/GMT+7")
TODAY = dt.date(2026, 10, 5)
SHA = "a" * 64
ME = "plugh@xyzzy.example"
# Words that join terms and say nothing of the data: grammar, and the page line's own words.
JOINING = {"a", "an", "and", "the", "of", "on", "in", "at", "to", "for", "from", "with", "by", "is", "have", "wrote",
           "more", "ask", "page", "pages", "past", "last", "records", "all", "each"}
# What the made-up records give: their words and addresses (all of them these), and the days' names.
GIVEN = {"xyzzy", "plugh", "example"} | {d.lower() for d in periods.DAYS}


def _at(day: int, hour: int = 9) -> dt.datetime:
    return dt.datetime(2026, 10, day, hour, 0, tzinfo=dt.timezone.utc)


def _mail(i, direction, sender, to=(), cc=(), *, flag=False, answered=False, size=1, own=False):
    return {"message_key": f"m{i}", "account": "demo", "folder": "INBOX" if direction == "in" else "Sent",
            "direction": direction, "from_address": sender, "from_name": "xyzzy plugh" if sender else None,
            "to_addresses": list(to), "cc_addresses": list(cc), "subject": "xyzzy plugh", "sent_at": _at(i),
            "answered": answered, "answered_flag": flag, "thread_key": f"t{i}", "list_mail": False,
            "sha256": f"{i:064x}", "thread_size": size, "own_side": own,
            "body": "xyzzy plugh" if i == 1 else None}        # a message's text at full (DR-390)


MAIL = [
    _mail(1, "in", "xyzzy@plugh.example", [ME], ["xyzzy2@plugh.example"], flag=True, answered=True, size=3),
    _mail(2, "in", "xyzzy3@plugh.example", [ME]),
    _mail(3, "out", ME, [f"xyzzy{n}@plugh.example" for n in range(4, 9)], own=True),
    _mail(4, "out", "xyzzy9@plugh.example", ["xyzzy10@plugh.example", "xyzzy11@plugh.example"]),
    _mail(5, "in", None, [ME]),
    _mail(6, "out", ME, [], own=True),
    _mail(7, "in", "noreply@plugh.example", [ME], answered=True),
    _mail(8, "out", "xyzzy12@plugh.example", ["xyzzy13@plugh.example"]),      # "to 1 other"
]


def _event(i, start, end, *, all_day=False, moved=False, own=True, organizer=None, attendees=()):
    return {"calendar": "home", "summary": "xyzzy plugh", "location": "xyzzy", "description": "xyzzy plugh",
            "organizer": organizer, "attendees": list(attendees), "start": start, "end": end, "all_day": all_day,
            "moved": moved, "recurring": moved, "key": f"home/e{i}/{start.isoformat()}", "own_event": own}


CALENDAR = [
    _event(1, _at(5, 16), _at(5, 17), organizer=ME, attendees=["xyzzy@plugh.example", "xyzzy2@plugh.example"]),
    _event(2, _at(6, 0), _at(8, 0), all_day=True, moved=True),
    _event(3, _at(7, 18), _at(7, 19), own=False, organizer="xyzzy3@plugh.example",
           attendees=[ME, "xyzzy4@plugh.example"]),
    _event(4, _at(8, 18), None),
    _event(5, _at(8, 20), _at(8, 21), own=False, organizer="xyzzy5@plugh.example"),      # "with 1 other"
]


def _errand(i, due, state="open", done=None, notes="xyzzy plugh"):
    return {"errand_id": i, "title": "xyzzy plugh", "notes": notes, "due_on": due, "state": state, "done_at": done}


ERRANDS = [
    _errand(1, TODAY - dt.timedelta(days=2)), _errand(2, TODAY), _errand(3, TODAY + dt.timedelta(days=3)),
    _errand(4, TODAY + dt.timedelta(days=20)), _errand(5, None, notes=None),
    _errand(6, TODAY - dt.timedelta(days=1), "done", _at(4)), _errand(7, TODAY, "done"), _errand(8, None, "dropped"),
]
RECORDS = {"mail": MAIL, "calendar": CALENDAR, "errands": ERRANDS}


def _laid_out(domain: str, level: str, period: Period | None) -> list[str]:
    directory = Directory.from_rows(mail=[], headers=[], events=[], texts=[],
                                    own=Own(addresses=frozenset({ME}), calendars=frozenset({"home"})))
    laid = lay(domain, level, list(RECORDS[domain]), 1, period=period, zone=ZONE, today=TODAY, directory=directory,
               scrubber=Scrubber(directory, Session()))
    return laid.head + laid.lines


def left_over(line: str, defined: dict) -> list[str]:
    """The words of a layout's line that are neither a defined term's nor joining words, once what the records
    gave is taken out: their quoted words, addresses, placeholders and marks, dates, times and numbers."""
    line = re.sub(r'"[^"]*"|<[^>]*>|\[[^\]]*\]|\b(?:Person|Organisation|Place) [A-Z]{1,3}\b', " ", line)
    words = [w for w in re.findall(r"[a-z_]+", line.lower()) if w not in GIVEN and len(w) > 1]
    out, i = [], 0
    phrases = sorted((k.split() for k in defined), key=len, reverse=True)
    while i < len(words):
        match = next((p for p in phrases if words[i:i + len(p)] == p), None)
        if match:
            i += len(match)
            continue
        if words[i] not in JOINING:
            out.append(words[i])
        i += 1
    return out


def _every_line() -> list[tuple[str, str, str]]:
    short = Period(TODAY - dt.timedelta(days=3), TODAY + dt.timedelta(days=3), "a week")
    long = Period(TODAY - dt.timedelta(days=40), TODAY + dt.timedelta(days=30), "ten weeks")
    out = []
    for domain in RECORDS:
        for level in ("summary", "basics", "full"):
            for period in (short, long, *([None] if domain == "errands" else [])):
                out += [(domain, level, line) for line in _laid_out(domain, level, period)
                        if not line.startswith("Terms: ")]
    return out


def test_every_term_a_layout_writes_is_defined_in_the_catalog():
    """GF7: no layout writes a word the catalog's terms do not define. Each line of each domain at each level,
    over records reaching every branch (received and replied by flag or thread, sent by the user or another,
    no sender, no recipient, a thread, copies; timed, all-day, moved, an outsider's invite; overdue, today, this
    week, later, no date, done, dropped, notes)."""
    defined = terms.by_name()
    lines = _every_line()
    assert len(lines) > 60
    found = sorted({(d, lv, w) for d, lv, line in lines for w in left_over(line, defined)})
    assert found == [], f"words no term defines: {found}"
    joined = " ".join(line for _, _, line in lines)
    for state in ("no reply yet", "replied", "in the thread", "the user", "others", "someone", "nobody",
                  "all day", "moved", "organiser", "attendees", "overdue", "due today", "no date", "dropped",
                  "By week (from Monday)", "By day", "The busiest day", "correspondents", "to 1 other",
                  "with 1 other", ' - text: "'):
        assert state in joined, f"the records reach no line with {state!r}"


def test_a_word_no_term_defines_is_caught():
    """The check itself: a layout line with a new word (say "urgent") is caught; the same line without it is not."""
    defined = terms.by_name()
    assert left_over("3 errands: 1 open, 1 done, 1 dropped.", defined) == []
    assert left_over("3 errands: 1 open, 1 urgent, 1 dropped.", defined) == ["urgent"]
    assert left_over('Person A - Mon 2026-10-05 09:00 - "xyzzy" - flagged', defined) == ["flagged"]
    trimmed = {k: v for k, v in defined.items() if k != "no reply yet"}
    assert left_over('Person A - Mon 2026-10-05 09:00 - "xyzzy" - no reply yet', trimmed) == ["no", "reply", "yet"]


def test_the_terms_line_at_full_uses_the_catalogs_own_meanings():
    named = terms.by_name()
    line = terms.full_line()
    assert line.startswith('Terms: in the counts, "no reply yet" is ')
    assert named["replied"].at_full.rstrip(".") in line and named["no reply yet"].at_full in line
    assert "IMAP \\Answered" in line


def _description(server, tool="get_details") -> str:
    return next(t for t in asyncio.run(server.list_tools()) if t.name == tool).description


@pytest.mark.parametrize("identity", ["ask", "chat"])
def test_the_assistants_two_doors_give_the_terms(identity):
    """GF7: each profile's door (ask and chat) gives every term, in get_details's description and its
    instructions, from the file the gateway read at start."""
    from gateway import assistant_api

    server = assistant_api.build(None, identity, ["gateway-for-assistant"])
    described = terms.described()
    assert described in _description(server) and described in server.instructions
    for t in terms.load():
        assert f'"{t.term}"' in _description(server)


def test_the_local_entry_and_the_connector_both_give_the_terms():
    """GF7, DR-261: the gateway's local entry gives the terms in get_details's description, and so does the
    internet-facing connector's, from the stdlib copy the code ships (pda/terms.json), with its own words naming
    the counts and data_as_of."""
    from connector import app, guard

    from gateway import stdio

    local = _description(stdio.build(None))
    assert terms.described() in local and "data_as_of" in local
    door = guard.Door.__new__(guard.Door)          # build_mcp reads nothing of the door until a call
    outside = _description(app.build_mcp(door))
    assert terms.described() in outside and "data_as_of" in outside and "counts summary gives" in outside
    for t in terms.load():
        assert f'"{t.term}"' in outside


def test_the_shipped_copy_is_the_catalogs_terms():
    """DR-261: pda/terms.json, which the connector reads without PyYAML, is exactly what `python -m
    store.catalog.terms` writes from terms.yaml (after an edit of terms.yaml, run it again)."""
    from pda import tools

    assert terms.COPY == tools.TERMS_FILE
    assert tools.TERMS_FILE.read_text(encoding="utf-8") == terms.copy_of(terms.read())
    assert tools.shipped_terms() == terms.described()


@pytest.fixture
def shipped(tmp_path, monkeypatch):
    """The gateway's start over a terms.yaml and pda/terms.json of the test's own (the cache cleared around it)."""
    from pda import tools

    yaml_file, copy = tmp_path / "terms.yaml", tmp_path / "terms.json"
    yaml_file.write_bytes(terms.FILE.read_bytes())
    copy.write_bytes(tools.TERMS_FILE.read_bytes())
    monkeypatch.setattr(terms, "FILE", yaml_file)
    monkeypatch.setattr(tools, "TERMS_FILE", copy)
    monkeypatch.setattr(tools.shipped_terms, "__defaults__", (copy,))
    terms.load.cache_clear()
    yield yaml_file, copy
    terms.load.cache_clear()


def test_the_gateway_starts_with_the_shipped_terms(shipped):
    from gateway.__main__ import terms_refusal

    assert terms_refusal() is None


@pytest.mark.parametrize("change,why", [
    (lambda b: b + b"\n  - term: [unclosed\n", "store/catalog/terms.yaml: terms: the file is not YAML"),
    (lambda b: b.replace(b"messages", b"m\xe9ssages", 1),"store/catalog/terms.yaml: terms: the file is not UTF-8"),
    (lambda b: b.replace(b"term: no reply yet", b"term: no answer yet"),
     'store/catalog/terms.yaml: terms: "no reply yet" is not defined'),
])
def test_a_malformed_terms_file_refuses_the_gateways_start_cleanly(shipped, change, why):
    """G2's review, L2: a terms.yaml that is no YAML, not UTF-8, or lacks a term the code reads is the gateway's
    documented refusal (`gateway: refused`, exit 2), never a traceback."""
    from gateway.__main__ import terms_refusal

    yaml_file, _ = shipped
    yaml_file.write_bytes(change(yaml_file.read_bytes()))
    found = terms_refusal()
    assert found is not None and found.startswith("gateway: refused: ") and why in found


def test_replied_without_its_meaning_at_full_is_refused():
    stripped = tuple(t if t.term != "replied" else terms.Term(t.term, t.domain, t.means, t.columns)
                     for t in terms.read())
    with pytest.raises(terms.TermsError, match='"replied" has no at_full'):
        terms.needs(stripped)


@pytest.mark.parametrize("change,why", [
    (lambda copy: copy.unlink(), "could not be read (FileNotFoundError)"),
    (lambda copy: copy.write_text("{", encoding="utf-8"), "could not be read (JSONDecodeError)"),
    (lambda copy: copy.write_text('{"described": ""}', encoding="utf-8"), "holds no terms"),
    (lambda copy: copy.write_text('{"described": "other words"}', encoding="utf-8"),
     "is not the terms of store/catalog/terms.yaml"),
])
def test_a_missing_or_stale_copy_refuses_the_gateways_start(shipped, change, why):
    from gateway.__main__ import terms_refusal

    _, copy = shipped
    change(copy)
    found = terms_refusal()
    assert found is not None and found.startswith("gateway: refused: pda/terms.json") and why in found


def test_the_connector_refuses_to_start_without_the_copy(shipped):
    from connector import app, guard

    _, copy = shipped
    copy.unlink()
    with pytest.raises(SystemExit, match="connector: refused: pda/terms.json could not be read"):
        app.build_mcp(guard.Door.__new__(guard.Door))
