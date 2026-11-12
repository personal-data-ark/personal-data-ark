"""silver.mail and gold.mail_patterns from the made-up mailbox's headers, checked against what the
generator knows (who wrote, who was answered) and a few cases worked by hand."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from demo import files
from sources.mail_imap import patterns
from sources.tests.conftest import LOADED_AT, ZONE

ME = "me@demo-mailbox.example"
SENT = {"demo": {"Sent"}}
UTC = dt.timezone.utc


@pytest.fixture(scope="module")
def bronze(made, rendered):
    return files.mail_rows(made, rendered, LOADED_AT)


@pytest.fixture(scope="module")
def built(bronze):
    own: dict[str, set[str]] = {}
    silver = patterns.silver_rows([dict(r) for r in bronze], SENT, own)
    return silver, patterns.gold_rows(silver, own, ZoneInfo(ZONE)), own


def test_one_silver_row_per_message_with_the_right_direction(built, made, manifest):
    silver, _gold, own = built
    assert len(silver) == manifest["counts"]["messages"]
    assert own == {"demo": {ME}}, "the user's own address is learnt from the sent folder"
    by_key = {r["message_key"]: r for r in silver}
    for m in made.messages:
        row = by_key[m.message_id]
        assert row["direction"] == ("out" if m.folder == "Sent" else "in")
        assert row["sent_at"] == m.sent.astimezone(UTC)
        assert row["from_address"] == m.sender.email


def test_answered_agrees_with_the_generator_by_flag_and_by_thread_alone(bronze, made):
    truth = {m.message_id: m.answered for m in made.messages if m.folder == "INBOX"}
    assert any(truth.values()) and not all(truth.values())
    with_flags = patterns.silver_rows([dict(r) for r in bronze], SENT, {})
    no_flags = patterns.silver_rows([dict(r, flags=[]) for r in bronze], SENT, {})  # the thread rule alone
    for rows in (with_flags, no_flags):
        got = {r["message_key"]: r["answered"] for r in rows if r["direction"] == "in"}
        assert got == truth
        assert not any(r["answered"] for r in rows if r["direction"] == "out")


def test_threads_and_replies(built, made):
    silver, _gold, _own = built
    by_key = {r["message_key"]: r for r in silver}
    replies = [m for m in made.messages if m.in_reply_to]
    assert replies
    for m in replies:
        row = by_key[m.message_id]
        assert row["in_reply_to"] == m.in_reply_to
        assert row["thread_key"] == m.references[0]
        assert by_key[m.references[0]]["thread_key"] == m.references[0]


def test_gold_counts_add_up(built, made):
    _silver, gold, _own = built
    assert sum(g["messages_in"] for g in gold) == sum(m.folder == "INBOX" for m in made.messages)
    assert sum(g["messages_out"] for g in gold) == sum(len({p.email for p in m.to + m.cc} - {ME})
                                                      for m in made.messages if m.folder == "Sent")
    assert sum(g["awaiting_reply"] for g in gold) == sum(m.folder == "INBOX" and not m.answered for m in made.messages)
    assert all(g["week_start"].weekday() == 0 for g in gold)
    assert ME not in {g["correspondent"] for g in gold}


def test_the_friend_who_wrote_three_times_waits_on_three_replies(built, made):
    """Worked by hand: the planted friend wrote on Tuesday 29 September, Thursday 1 October and
    Sunday 4 October 2026, all evenings in the life's zone, all in the week starting Monday 28
    September, and had no reply."""
    _silver, gold, _own = built
    planted = [m for m in made.messages if m.planted == "three-unanswered"]
    friend = planted[0].sender.email
    assert [m.sent.date().isoformat() for m in planted] == ["2026-09-29", "2026-10-01", "2026-10-04"]
    row = next(g for g in gold if g["correspondent"] == friend and g["week_start"] == dt.date(2026, 9, 28))
    others = [m for m in made.messages if m.sender.email == friend and m.planted is None
              and dt.date(2026, 9, 28) <= m.sent.date() <= dt.date(2026, 10, 4)]
    assert row["messages_in"] == 3 + len(others)
    assert row["awaiting_reply"] == 3 + sum(not m.answered for m in others)
    assert row["last_in_at"] == planted[-1].sent.astimezone(UTC)


def test_an_answered_thread_owes_nothing(built, made):
    _silver, gold, _own = built
    m = next(m for m in made.messages if m.folder == "INBOX" and m.answered)
    week = m.sent.date() - dt.timedelta(days=m.sent.date().weekday())
    row = next(g for g in gold if g["correspondent"] == m.sender.email and g["week_start"] == week)
    same_week = [x for x in made.messages if x.folder == "INBOX" and x.sender.email == m.sender.email
                 and week <= x.sent.date() < week + dt.timedelta(days=7)]
    assert row["awaiting_reply"] == sum(not x.answered for x in same_week) < row["messages_in"] + 1
    reply = next(x for x in made.messages if x.in_reply_to == m.message_id and x.folder == "Sent")
    assert reply.sent > m.sent


def row(key, folder, sender, to, date, flags=(), refs=None, parent=None):
    return {"account": "a", "folder": folder, "uid": len(key), "message_id": key, "in_reply_to": parent,
            "refs": refs, "header_from": sender, "header_to": to, "header_cc": None, "header_date": date,
            "subject": "s", "received_at": dt.datetime(2026, 1, 1, tzinfo=UTC), "flags": list(flags),
            "sha256": "0" * 64}


def test_weeks_are_counted_in_the_configured_zone():
    # Sunday 21:00 at UTC-7 is Monday 04:00 UTC: last week there, this week in UTC.
    rows = [row("<1@x>", "INBOX", "Ann <ann@example.org>", "me@example.net", "Sun, 04 Oct 2026 21:00:00 -0700")]
    silver = patterns.silver_rows(rows, {"a": set()}, {"a": {"me@example.net"}})
    assert patterns.gold_rows(silver, {}, ZoneInfo(ZONE))[0]["week_start"] == dt.date(2026, 9, 28)
    assert patterns.gold_rows(silver, {}, ZoneInfo("UTC"))[0]["week_start"] == dt.date(2026, 10, 5)


def test_a_copy_in_two_folders_is_one_message_and_a_later_reply_answers_it():
    rows = [
        row("<1@x>", "INBOX", "Ann <ANN@example.org>", "me@example.net", "Mon, 05 Oct 2026 09:00:00 +0000"),
        row("<1@x>", "Archive", "Ann <ann@example.org>", "me@example.net", "Mon, 05 Oct 2026 09:00:00 +0000"),
        row("<2@x>", "Sent", "Me <me@example.net>", "ann@example.org, bo@example.org",
            "Mon, 05 Oct 2026 10:00:00 +0000", refs="<1@x>", parent="<1@x>"),
        row("<3@x>", "INBOX", "Bo <bo@example.org>", "me@example.net", "garbled date", refs="<1@x>"),
    ]
    own: dict[str, set[str]] = {}
    silver = patterns.silver_rows(rows, {"a": {"Sent"}}, own)
    by_key = {r["message_key"]: r for r in silver}
    assert len(silver) == 3 and by_key["<1@x>"]["folder"] == "INBOX"
    assert by_key["<1@x>"]["answered"] is True and by_key["<1@x>"]["from_address"] == "ann@example.org"
    # An unreadable date falls back to the arrival time, which is before the reply: still answered.
    assert by_key["<3@x>"]["sent_at"] == dt.datetime(2026, 1, 1, tzinfo=UTC) and by_key["<3@x>"]["answered"]
    gold = {g["correspondent"]: g for g in patterns.gold_rows(silver, own, ZoneInfo("UTC"))}
    assert gold["ann@example.org"]["messages_out"] == 1 and gold["bo@example.org"]["messages_out"] == 1
    assert "me@example.net" not in gold
