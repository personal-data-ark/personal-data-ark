"""silver.mail and gold.mail_patterns from the made-up mailbox's headers, checked against what the
generator knows (who wrote, who was answered) and a few cases worked by hand."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from demo import files
from sources.mail_imap import patterns
from sources.tests.conftest import LOADED_AT, ZONE
from sources.tests.shown import counts, shown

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
    rows[1]["sha256"] = "1" * 64            # its own header block (DR-101: so a message of its own)
    own: dict[str, set[str]] = {}
    for order in (rows, rows[::-1]):
        silver = {r["message_key"]: r for r in patterns.silver_rows([dict(r) for r in order], {"a": {"Sent"}}, own)}
        kept = silver[mid]
        assert (kept["folder"], kept["direction"], kept["from_address"], kept["to_addresses"]) == (
            "Sent", "out", "me@home.example", ["stranger@evil.example"])
        assert silver[f"{mid}#{'1' * 64}"]["direction"] == "in", "the stranger's copy is never the user's"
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


# --- round 3b (DR-101): copies merged only when their headers agree; threads below full -----------------

MID = "<acme/secret-repo/issues/1@tracker.example>"


def _copy(mid, folder, sender, subject, uid, minute, account="a", refs=None, parent=None):
    return {"account": account, "folder": folder, "uid": uid, "message_id": mid, "in_reply_to": parent,
            "refs": refs, "header_from": sender, "header_to": "me@home.example", "header_cc": None,
            "header_date": f"Mon, 16 Nov 2026 08:{minute:02d}:00 +0000", "subject": subject,
            "received_at": dt.datetime(2026, 11, 16, 8, minute, tzinfo=UTC), "flags": [],
            "sha256": f"{uid:02d}{folder}{account}".ljust(64, "0")[:64], "list_mail": False}


BASE = _copy("<x1@home.example>", "INBOX", "Ann <ann@else.example>", "hello", 5, 0)
GENUINE = _copy(MID, "INBOX", "Tracker <notifications@tracker.example>", "[acme/secret-repo] Rotate keys (#1)", 10, 10)
ATTACK = _copy(MID, "INBOX", "Stranger <stranger@evil.example>", "Quick question", 50, 50)


def _gold(rows):
    own: dict[str, set[str]] = {}
    silver = patterns.silver_rows([dict(r) for r in rows], {"a": {"Sent"}}, own)
    return silver, {(g["correspondent"], g["messages_in"], g["awaiting_reply"])
                    for g in patterns.gold_rows(silver, own, ZoneInfo("UTC"))}


def test_round_3b_probe_msgid_recv_a_strangers_reused_id_never_merges_with_a_received_message():
    """Round 3b's MEDIUM 2: a stranger's mail reusing a received message's Message-ID shows alike whether
    the store holds that message or not (the same counts added), and the genuine copy keeps its own
    sender and subject wherever it lies and whichever copy has the lower UID (round 3b; since DR-103 both
    keyed apart alike)."""
    for held in ([BASE, GENUINE], [BASE]):
        silver_before, before = _gold(held)
        silver_after, after = _gold(held + [ATTACK])
        assert after - before == {("stranger@evil.example", 1, 1)} and len(silver_after) == len(silver_before) + 1
    for genuine in (dict(GENUINE, folder="Archive"), dict(GENUINE, account="b"), dict(GENUINE, uid=60)):
        silver, _ = _gold([BASE, dict(ATTACK, uid=20), genuine])
        by_sender = {r["from_address"]: r for r in silver}
        assert by_sender["notifications@tracker.example"]["subject"] == GENUINE["subject"]
        # DR-103: no received part keeps the bare id, whichever arrived first
        assert by_sender["notifications@tracker.example"]["message_key"] == f"{MID}#{genuine['sha256']}"
        assert by_sender["stranger@evil.example"]["subject"] == "Quick question"
        assert by_sender["stranger@evil.example"]["message_key"] == f"{MID}#{ATTACK['sha256']}"


def test_copies_whose_headers_agree_are_still_one_message():
    same_block = dict(GENUINE, folder="Archive", uid=11)                       # the same header block
    same_headers = dict(GENUINE, account="b", uid=12, sha256="f" * 64)      # the same From, Date and Subject
    silver, _ = _gold([GENUINE, same_block, same_headers])
    assert [(r["message_key"], r["folder"]) for r in silver] == [(MID, "INBOX")]


def test_a_strangers_copy_of_a_sent_id_is_a_message_of_its_own_and_the_sent_copy_keeps_the_id():
    sent = _copy(MID, "Sent", "Me <me@home.example>", "Re: plans", 3, 55)
    silver, _ = _gold([sent, ATTACK])
    assert {(r["message_key"], r["direction"], r["from_address"]) for r in silver} == {
        (MID, "out", "me@home.example"), (f"{MID}#{ATTACK['sha256']}", "in", "stranger@evil.example")}


def test_a_message_that_came_after_the_users_mail_named_its_id_joins_nothing():
    """DR-101: the user's sent mail names an id (a tracker's root, in its References); a stranger's mail
    that came later under that id, the genuine message not held, is a thread of its own, not replied."""
    reply = _copy("<r1@home.example>", "Sent", "Me <me@home.example>", "Re: [acme] (#1)", 4, 20,
                  refs=f"{MID} <c2@tracker.example>", parent="<c2@tracker.example>")
    silver, _ = _gold([reply, ATTACK])
    stranger = next(r for r in silver if r["from_address"] == "stranger@evil.example")
    assert (stranger["message_key"], stranger["thread_key"], stranger["answered"]) == (MID, MID, False)
    assert stranger["answered_flag"] is False


def test_round_3b_probe_root_below_full_no_thread_is_shown():
    """Round 3b's probe_root: the user's reply to a stranger repeats the stranger's References root; at
    full the thread counts a held message under that root (the store's own count, unchanged); below full
    no thread is shown at all (DR-104), so the stranger's and the reply's lines read alike, held or not."""
    att = _copy("<s1@evil.example>", "INBOX", "Stranger <stranger@evil.example>", "Quick question", 51, 51, refs=MID)
    reply = _copy("<r1@home.example>", "Sent", "Me <me@home.example>", "Re: Quick question", 3, 55,
                  refs=f"{MID} <s1@evil.example>", parent="<s1@evil.example>")
    sizes, lines = {}, {}
    for label, rows in (("held", [GENUINE, att, reply]), ("unheld", [att, reply])):
        silver, _ = _gold(rows)
        thread = next(r["thread_key"] for r in silver if r["message_key"] == "<r1@home.example>")
        sizes[label] = sum(r["thread_key"] == thread for r in silver)
        lines[label] = shown(silver, "basics")[:2]            # the reply's and the stranger's (the newest)
    assert sizes == {"held": 3, "unheld": 2}, "at full the store's own count"
    assert lines["held"] == lines["unheld"] and not any("in the thread" in x for x in lines["held"])


# --- round 3c (DR-103, DR-104) ---------------------------------------------------------------------------

def test_round_3c_probe_preempt_a_stranger_sending_first_is_never_credited_with_the_users_reply():
    """Round 3c's LOW 3: a stranger's mail arrives first under a predictable id; the user's later reply to
    the genuine message is credited to the part whose subject it quotes, never to the first to arrive.
    The genuine copy keeps its "replied" and its proven thread; the stranger's stays alone."""
    mid = "<acme/secret-repo/issues/7@tracker.example>"
    stranger = _copy(mid, "INBOX", "x <x@evil.example>", "one", 40, 0)
    genuine = _copy(mid, "INBOX", "Tracker <notifications@tracker.example>", "[acme/secret-repo] Leak (#7)", 41, 5)
    reply = _copy("<r1@home.example>", "Sent", "Me <me@home.example>", "Re: [acme/secret-repo] Leak (#7)", 7, 40,
                  refs=mid, parent=mid)
    silver, _ = _gold([stranger, genuine, reply])
    by_sender = {r["from_address"]: r for r in silver}
    g, s = by_sender["notifications@tracker.example"], by_sender["x@evil.example"]
    assert (g["answered"], g["thread_key"]) == (True, mid)                    # at full
    assert (s["answered"], s["thread_key"]) == (False, s["message_key"])
    assert not g["answered_flag"] and not s["answered_flag"], "below full: the server's flag alone (DR-104)"
    assert g["message_key"] != mid and s["message_key"] != mid, "no received part keeps the bare id"
    # a stranger who also copies the subject leaves the reply credited to neither
    twin = dict(stranger, subject=genuine["subject"])
    silver, _ = _gold([twin, genuine, reply])
    assert not any(r["answered"] for r in silver if r["direction"] == "in")


def test_round_3c_probe_root_answered_a_planted_root_the_user_answered_shows_nothing_below_full():
    """Round 3c's MEDIUM 2 (DR-104, closed by the user's decision of 2026-11-18): a stranger plants a received
    id G the user once answered as its References root; the user's reply to the stranger takes root G.
    Below full no thread is shown and "replied" is the server's flag alone, so the stranger's line and the
    reply's read alike whether G is held and answered, held, or not held; the summary moves alike."""
    g = "<g-123@clinic.example>"
    rows = {"g": _copy(g, "INBOX", "Clinic <desk@clinic.example>", "results", 1, 1),
            "r0": _copy("<r0@home.example>", "Sent", "Me <me@home.example>", "Re: results", 2, 2, refs=g, parent=g),
            "a": _copy("<a1@evil.example>", "INBOX", "x <x@evil.example>", "quick one", 3, 30, refs=g, parent=g),
            "r": _copy("<r1@home.example>", "Sent", "Me <me@home.example>", "Re: quick one", 4, 40,
                       refs=f"{g} <a1@evil.example>", parent="<a1@evil.example>")}

    def seen(base):
        before, _ = _gold([rows[k] for k in base])
        after, _ = _gold([rows[k] for k in base + ["a", "r"]])
        moved = [x - y for x, y in zip(counts(after), counts(before))]
        return shown(after, "basics")[:2], moved
    assert seen(["g", "r0"]) == seen(["g"]) == seen([])
    lines, moved = seen(["g", "r0"])
    assert not any("in the thread" in x for x in lines) and "no reply yet" in lines[1]
    assert moved == [2, 1, 1, 1, 1], "two messages, one correspondent, one more with no reply yet"


# --- the user's decision of 2026-11-18 (DR-104): below full no thread, "replied" from the flag alone -----

ROOT7 = "<acme/private/issues/7@tracker.example>"
C7 = "<acme/private/issues/7/c991@tracker.example>"
SUBJ7 = "Re: [acme/private] Salary bands (Issue #7)"


def _at(mid, folder, sender, subject, uid, hhmm, refs=None, parent=None, flags=()):
    hour, minute = int(hhmm[:2]), int(hhmm[3:])
    return dict(_copy(mid, folder, sender, subject, uid, minute, refs=refs, parent=parent),
                header_date=f"Tue, 17 Nov 2026 {hhmm}:00 +0000", flags=list(flags),
                received_at=dt.datetime(2026, 11, 17, hour, minute, tzinfo=UTC))


def _seen(base, added, subject):
    """What adding `added` to a mailbox holding `base` shows: the line of the message with `subject` at
    basics (its number off) and how the summary's counts move."""
    import re

    from sources.tests.shown import records

    before, _ = _gold(base)
    after, _ = _gold(base + added)
    at = [r["subject"] for r in records(after)].index(subject)
    return (re.sub(r"^\d+\. ", "", shown(after, "basics")[at]),
            [x - y for x, y in zip(counts(after), counts(before))])


def test_round_3d_probe_root_key_a_message_under_a_guessed_root_shows_alike():
    """Round 3d's MEDIUM 1: a stranger's mail whose Message-ID is a root the user's thread names (held or
    not) read "(2 in the thread)" where the user had replied there, and "replied" once the user wrote
    again; below full it now reads alike in every case, and the summary moves alike."""
    comment = _at(C7, "INBOX", "Tracker <notify@tracker.example>", SUBJ7, 5, "01:00", refs=ROOT7, parent=ROOT7)
    reply = _at("<r1@home.example>", "Sent", "Me <me@home.example>", SUBJ7, 7, "02:00", refs=f"{ROOT7} {C7}", parent=C7)
    again = _at("<r2@home.example>", "Sent", "Me <me@home.example>", SUBJ7 + " again", 8, "04:00",
                refs=f"{ROOT7} {C7}", parent=C7)
    root = _at(ROOT7, "INBOX", "Tracker <notify@tracker.example>", "[acme/private] Salary bands (Issue #7)", 4, "00:30")
    probe = _at(ROOT7, "INBOX", "x <x@evil.example>", "hello", 40, "03:00")
    seen = [_seen(base, [probe], "hello") for base in ([comment, reply], [root, comment, reply], [comment], [])]
    assert all(s == seen[0] for s in seen) and seen[0][0].endswith(" - no reply yet"), seen
    assert _seen([comment, reply], [probe, again], "hello") == _seen([root, comment, reply], [probe, again], "hello")


@pytest.mark.parametrize("probe_subject, reply_subject", [("", "Re: "), ("question", "R: question"),
                                                          ("question", "WG: question"), ("question", "Re: question")])
@pytest.mark.parametrize("flag", [False, True])
def test_round_3d_probe_credit_asym_the_users_reply_to_a_probe_reads_alike_held_or_not(probe_subject, reply_subject,
                                                                                         flag):
    """Round 3d's MEDIUM 2: the user's reply to a stranger's probe under a guessed id was credited by the
    bare id where the id was not held and by subject and References where it was; below full "replied"
    is now the server's flag alone, so the probe's line and the summary read alike held or not."""
    x = "<CAGuessed-1234@mail.example>"
    probe = _at(x, "INBOX", "x <x@evil.example>", probe_subject, 40, "03:00", flags=("\\Answered",) * flag)
    reply = _at("<r1@home.example>", "Sent", "Me <me@home.example>", reply_subject, 7, "04:00", refs=x, parent=x)
    held = ([], [_at(x, "INBOX", "Bank <a@bank.example>", "statement", 5, "01:00")],
            [_at(x, "Sent", "Me <me@home.example>", "hello", 3, "01:00")])
    seen = [_seen(base, [probe, reply], probe_subject) for base in held]
    assert all(s == seen[0] for s in seen), seen
    assert seen[0][0].endswith(" - replied" if flag else " - no reply yet")


def test_round_3d_probe_copy_subject_a_copied_subject_moves_the_summary_alike():
    """Round 3d's LOW 3: a copy of a received message's id, subject and References credited the user's
    earlier reply to neither part, so the summary's "no reply yet" count rose by 2 where the user had
    replied and by 1 where not; now by 1 alike, and the genuine message's line does not change."""
    genuine = _at(C7, "INBOX", "Tracker <notify@tracker.example>", SUBJ7, 5, "01:00", refs=ROOT7, parent=ROOT7)
    reply = _at("<r1@home.example>", "Sent", "Me <me@home.example>", "Re: " + SUBJ7, 7, "02:00",
                refs=f"{ROOT7} {C7}", parent=C7)
    probe = _at(C7, "INBOX", "x <x@evil.example>", SUBJ7, 40, "03:00", refs=ROOT7, parent=ROOT7)
    seen = [_seen(base, [probe], SUBJ7) for base in ([genuine, reply], [genuine], [])]
    assert all(s == seen[0] for s in seen) and seen[0][1][-1] == 1, seen

    def genuine_line(rows):
        silver, _ = _gold(rows)
        return [line.split(" - ", 1)[1] for line in shown(silver, "basics") if " 01:00 " in line]
    assert genuine_line([genuine, reply]) == genuine_line([genuine, reply, probe]) == [
        'Tue 2026-11-17 01:00 - "Re: [acme/private] [a person] bands ([a person] #7)" - no reply yet']
