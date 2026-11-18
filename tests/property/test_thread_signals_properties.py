"""DR-104 (the user's decision of 2026-11-18) as a property: below full, what a caller is shown of mail (the
basics page, a ticket's lines from summary, and the summary) depends only on the messages' own fields
and the server's \\Answered flag, never on the Message-ID, References or In-Reply-To a sender writes.
The same mailbox is laid twice: once with every message under an id of its own and no References or
In-Reply-To, once with ids, References and In-Reply-To planted from a small pool (so ids collide,
received copies split, threads form and sent messages name received ones). Made-up values only."""

from __future__ import annotations

import datetime as dt

from hypothesis import given
from hypothesis import strategies as st

from gateway.layouts import beyond
from gateway.placeholders import Session
from gateway.scrub import Directory, Own
from sources.mail_imap import patterns
from sources.tests.shown import records, shown

UTC = dt.timezone.utc
POOL = ["<g-1@clinic.example>", "<acme/issues/7@tracker.example>", "<CAGuessed-1@mail.example>",
        "<r0@home.example>"]
SENDERS = ["Ann <ann@else.example>", "x <x@evil.example>", "Tracker <notify@tracker.example>"]

ids = st.one_of(st.none(), st.sampled_from(POOL))
message = st.fixed_dictionaries({
    "out": st.booleans(), "sender": st.sampled_from(SENDERS), "flagged": st.booleans(),
    "id": ids, "refs": st.lists(st.sampled_from(POOL), max_size=3), "parent": ids})


def _bronze(messages: list[dict], planted: bool) -> list[dict]:
    rows = []
    for i, m in enumerate(messages):
        when = dt.datetime(2026, 11, 17, 1, 0, tzinfo=UTC) + dt.timedelta(minutes=7 * i)
        own_id = f"<m{i}@own.example>"
        rows.append({
            "account": "a", "folder": "Sent" if m["out"] else "INBOX", "uid": i + 1,
            "message_id": (m["id"] or own_id) if planted else own_id,
            "in_reply_to": m["parent"] if planted else None,
            "refs": " ".join(m["refs"]) if planted else None,
            "header_from": "Me <me@home.example>" if m["out"] else m["sender"],
            "header_to": m["sender"].split("<")[1].rstrip(">") if m["out"] else "me@home.example",
            "header_cc": None, "header_date": when.strftime("%a, %d %b %Y %H:%M:%S +0000"),
            "subject": f"subject {i}", "received_at": when,
            "flags": ["\\Answered"] if m["flagged"] else [],
            "sha256": f"{i:064x}", "list_mail": False})
    return rows


def _below_full(bronze: list[dict]) -> tuple:
    silver = patterns.silver_rows([dict(r) for r in bronze], {"a": {"Sent"}}, {})
    rows = records(silver)
    directory = Directory.from_rows(mail=rows, headers=[], events=[], texts=[], own=Own())
    ticket, _ = beyond("mail", "summary", "basics", rows, 1, zone=UTC, today=dt.date(2026, 11, 17),
                       directory=directory, session=Session())
    return shown(silver, "basics"), shown(silver, "summary"), [t["line"] for t in ticket]


@given(st.lists(message, min_size=1, max_size=8))
def test_below_full_mail_depends_on_no_header_a_sender_writes(messages):
    assert _below_full(_bronze(messages, planted=True)) == _below_full(_bronze(messages, planted=False))


def test_the_property_has_teeth_at_full():
    """At full the thread is still shown (the importer's own, unchanged): the same planted headers do
    change the page there, so the property above is not empty."""
    messages = [{"out": False, "sender": SENDERS[1], "flagged": False, "id": POOL[0], "refs": [], "parent": None},
                {"out": True, "sender": SENDERS[1], "flagged": False, "id": None, "refs": [POOL[0]], "parent": POOL[0]}]
    pages = [shown(patterns.silver_rows(_bronze(messages, planted=p), {"a": {"Sent"}}, {}), "full")
             for p in (True, False)]
    assert pages[0] != pages[1] and any("(2 in the thread)" in line for line in pages[0])
