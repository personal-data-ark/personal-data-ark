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
    # An unreadable date falls back to the arrival time. Bo's message names Ann's in its own References,
    # which are Bo's to write: no message the user sent names Bo's or is answered by it, so it is a
    # thread of its own and not replied (DR-98).
    assert by_key["<3@x>"]["sent_at"] == dt.datetime(2026, 1, 1, tzinfo=UTC) and not by_key["<3@x>"]["answered"]
    assert by_key["<3@x>"]["thread_key"] == "<3@x>" and by_key["<1@x>"]["thread_key"] == "<1@x>"
    gold = {g["correspondent"]: g for g in patterns.gold_rows(silver, own, ZoneInfo("UTC"))}
    assert gold["ann@example.org"]["messages_out"] == 1 and gold["bo@example.org"]["messages_out"] == 1
    assert "me@example.net" not in gold


# --- round 2 (DR-86, DR-88): the sent folder's own copy, and list mail ----------------------------------

def test_a_strangers_copy_carrying_a_sent_message_id_never_replaces_the_sent_copy():
    """The attacker lens's probe_msgid (HIGH 1): a stranger who holds a Message-ID the user sent mails
    the inbox with it and a guessed recipient; the row kept is the user's own sent copy, its headers
    the user's, and the stranger's copy names no one."""
    mid = "<reply-123@home.example>"
    rows = [row(mid, "Sent", "Me <me@home.example>", "stranger@evil.example", "Mon, 16 Nov 2026 08:00:00 +0000"),
            row(mid, "INBOX", "Stranger <stranger@evil.example>", "zofia.marchetti@else.example, me@home.example",
                "Mon, 16 Nov 2026 08:00:00 +0000")]
    own: dict[str, set[str]] = {}
    for order in (rows, rows[::-1]):
        [kept] = patterns.silver_rows([dict(r) for r in order], {"a": {"Sent"}}, own)
        assert (kept["folder"], kept["direction"], kept["from_address"], kept["to_addresses"]) == (
            "Sent", "out", "me@home.example", ["stranger@evil.example"])
    assert own == {"a": {"me@home.example"}}, "the stranger is never one of the user's own addresses"


def test_out_only_for_the_sent_folders_own_copy_never_by_from():
    rows = [row("<1@x>", "INBOX", "Me <me@example.net>", "zofia@else.example", "Mon, 05 Oct 2026 09:00:00 +0000"),
            row("<2@x>", "Archive", "Me <me@example.net>", "ann@example.org", "Mon, 05 Oct 2026 09:00:00 +0000")]
    own = {"a": {"me@example.net"}}
    silver = patterns.silver_rows(rows, {"a": {"Sent"}}, own)
    assert [r["direction"] for r in silver] == ["in", "in"]
    gold = patterns.gold_rows(silver, own, ZoneInfo("UTC"))
    assert gold == [], "mail from the user's own address outside a sent folder makes no correspondent"


def test_list_mail_is_carried_and_unknown_counts_as_list_mail():
    plain, listed, unknown = (row(f"<{n}@x>", "INBOX", "Ann <ann@example.org>", "me@example.net",
                                  "Mon, 05 Oct 2026 09:00:00 +0000") for n in (1, 2, 3))
    plain["list_mail"], listed["list_mail"] = False, True
    by_key = {r["message_key"]: r["list_mail"] for r in patterns.silver_rows([plain, listed, unknown], {"a": set()}, {})}
    assert by_key == {"<1@x>": False, "<2@x>": True, "<3@x>": True}


@pytest.mark.parametrize("header,expected", [
    (b"From: Ann <ann@example.org>\r\n", False),
    (b"From: Ann <ann@example.org>\r\nList-Id: Garden Club <garden.lists.example>\r\n", True),
    (b"From: Ann <ann@example.org>\r\nlist-post: <mailto:garden@lists.example>\r\n", True),
    (b"From: Ann <ann@example.org>\r\nList-Unsubscribe: <https://shop.example/u>\r\n", True),
    (b"From: Shop <news@shop.example>\r\nPrecedence: bulk\r\n", True),
    (b"From: Ann <ann@example.org>\r\nPrecedence: list\r\n", True),
    (b"From: Ann <ann@example.org>\r\nPrecedence: first-class\r\n", False),
    (b"From: Ann Example via Garden Club <garden@lists.example>\r\n", True),
    (b"From: Octavia Viaduct <octavia@example.org>\r\n", False),
])
def test_bronze_marks_list_mail_from_the_headers_alone(header, expected):
    from sources.mail_imap import bronze
    from sources.mail_imap.client import Fetched

    fetched = Fetched(uid=1, flags=[], size=None, internaldate=LOADED_AT, header=header + b"Subject: s\r\n\r\n")
    assert bronze.header_row("a", "INBOX", 1, fetched, LOADED_AT)["list_mail"] is expected


def test_the_made_up_mailbox_carries_no_list_mail(made, rendered):
    """demo/files.py writes list_mail false without importing the rule (its container mounts the demo
    alone): the rule agrees, message by message."""
    from email import policy
    from email.parser import BytesParser

    from sources.mail_imap.bronze import is_list

    names = [n for n in rendered if n.startswith("mail/") and "/cur/" in n]
    assert names and not any(is_list(BytesParser(policy=policy.default).parsebytes(rendered[n], headersonly=True))
                             for n in names)
    assert not any(r["list_mail"] for r in files.mail_rows(made, rendered, LOADED_AT))


# --- round 3 (DR-97, DR-98): the From the provider checked, and threads from the user's own account ------

@pytest.mark.parametrize("header", [
    b"From: Zofia <zofia@else.example> <attacker@evil.example>\r\n",       # a second address after the first
    b"From: zofia@else.example <attacker@evil.example>\r\n",               # a bare address, then another
    b"From: <zofia@else.example>attacker@evil.example\r\n",                # text after the angle brackets
    b"From: zofia@else.example\r\nFrom: attacker@evil.example\r\n",        # two From headers
    b"From: zofia@else.example, <attacker@evil.example>\r\n",              # two addresses
    b"From: undisclosed\r\n",                                              # no address at all
], ids=["name-addr-addr", "addr-addr", "addr-text", "two-headers", "two-addresses", "no-address"])
def test_a_from_the_parser_found_a_defect_in_is_unknown(header):
    """Round 3's probe_from shapes (MEDIUM 2): the parser keeps the first address of a malformed From and
    drops the rest, which may be the address the sender's provider checked. Such a From is unknown: no
    from_address, so the message is no one's, never a correspondent's or the user's."""
    from sources.mail_imap import bronze
    from sources.mail_imap.client import Fetched

    fetched = Fetched(uid=1, flags=[], size=None, internaldate=LOADED_AT,
                      header=header + b"To: me@home.example\r\nMessage-ID: <m1@evil.example>\r\nSubject: s\r\n\r\n")
    kept = bronze.header_row("a", "INBOX", 1, fetched, LOADED_AT)
    assert kept["header_from"] is None
    [silver] = patterns.silver_rows([kept], {"a": {"Sent"}}, {"a": {"me@home.example"}})
    assert silver["from_address"] is None and silver["from_name"] is None and silver["direction"] == "in"
    # in a sent folder it never makes the attacker (or the address it put first) one of the user's own
    own: dict[str, set[str]] = {}
    patterns.silver_rows([dict(kept, folder="Sent")], {"a": {"Sent"}}, own)
    assert own == {}


def test_a_well_formed_from_is_kept_as_written():
    from sources.mail_imap import bronze
    from sources.mail_imap.client import Fetched

    for header, address, name in ((b"From: Ann Example <ann@example.org>", "ann@example.org", "Ann Example"),
                                  (b'From: "Smith, Ann" <ann@example.org>', "ann@example.org", "Smith, Ann"),
                                  (b"From: ann@example.org", "ann@example.org", None)):
        fetched = Fetched(uid=1, flags=[], size=None, internaldate=LOADED_AT, header=header + b"\r\nSubject: s\r\n\r\n")
        kept = bronze.header_row("a", "INBOX", 1, fetched, LOADED_AT)
        [silver] = patterns.silver_rows([kept], {"a": set()}, {})
        assert (silver["from_address"], silver["from_name"]) == (address, name)


def test_a_from_an_older_import_kept_with_two_addresses_is_unknown_in_silver():
    """A row bronze wrote before DR-97 holds the From as written; silver reads it again with the same
    parser, so two addresses there are unknown too."""
    old = row("<1@x>", "INBOX", "zofia@else.example, attacker@evil.example", "me@example.net",
              "Mon, 05 Oct 2026 09:00:00 +0000")
    [silver] = patterns.silver_rows([old], {"a": set()}, {})
    assert silver["from_address"] is None


def _thread(rows):
    silver = patterns.silver_rows(rows, {"a": {"Sent"}}, {})
    return {r["message_key"]: (r["thread_key"], r["answered"]) for r in silver}


def test_an_outsider_cannot_graft_onto_a_thread_by_its_own_references():
    """Round 3's LOW 3: a stranger's References naming a known root (the user's thread with Ann, or a
    predictable id) no longer join it to that thread, and a back-dated Date no longer makes it "replied"."""
    rows = [row("<1@x>", "INBOX", "Ann <ann@example.org>", "me@example.net", "Mon, 05 Oct 2026 09:00:00 +0000"),
            row("<2@x>", "Sent", "Me <me@example.net>", "ann@example.org", "Mon, 05 Oct 2026 10:00:00 +0000",
                refs="<1@x>", parent="<1@x>"),
            row("<9@evil>", "INBOX", "Stranger <s@evil.example>", "me@example.net",
                "Mon, 05 Oct 2026 08:00:00 +0000", refs="<1@x>", parent="<1@x>")]     # back-dated, grafting
    rows[2]["received_at"] = dt.datetime(2026, 10, 6, tzinfo=UTC)                     # it came the next day
    got = _thread(rows)
    assert got["<1@x>"] == ("<1@x>", True) and got["<2@x>"] == ("<1@x>", False)
    assert got["<9@evil>"] == ("<9@evil>", False), "a thread of its own, not replied"


def test_a_received_message_joins_a_thread_through_the_users_own_sent_messages():
    """A reply to a message the user sent joins its thread (it answers the user's own message); a message
    the user's own sent copy names joins it too, and is replied, whatever its Date; one the user answered
    later in the thread is replied by the arrival time, never by the sender's Date."""
    rows = [row("<1@x>", "Sent", "Me <me@example.net>", "ann@example.org", "Mon, 05 Oct 2026 09:00:00 +0000"),
            row("<2@x>", "INBOX", "Ann <ann@example.org>", "me@example.net", "Mon, 05 Oct 2026 10:00:00 +0000",
                refs="<1@x>", parent="<1@x>"),
            row("<3@x>", "INBOX", "Bo <bo@example.org>", "me@example.net", "Tue, 06 Oct 2026 10:00:00 +0000"),
            row("<4@x>", "Sent", "Me <me@example.net>", "bo@example.org", "Tue, 06 Oct 2026 11:00:00 +0000",
                refs="<3@x>", parent="<3@x>")]
    rows[1]["received_at"] = dt.datetime(2026, 10, 5, 10, tzinfo=UTC)
    rows[2]["received_at"] = dt.datetime(2026, 10, 6, 10, tzinfo=UTC)
    got = _thread(rows)
    assert got["<2@x>"] == ("<1@x>", False), "it answers the user's message: in its thread, not yet replied"
    assert got["<3@x>"] == ("<3@x>", True) and got["<4@x>"][0] == "<3@x>"
