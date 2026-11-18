"""DR-103's invariant as a property: two probes a stranger sends under one guessed Message-ID, with the
same Date, fall on a page in the same order whether the store holds a message under that id or not.
Every received part under a disputed id is keyed alike, and messages sent at the same moment are
ordered by a keyed hash of their own header block, never by their key. Made-up values only."""

from __future__ import annotations

import datetime as dt

from hypothesis import given
from hypothesis import strategies as st

from gateway.records import in_mail_order
from sources.mail_imap import patterns

UTC = dt.timezone.utc
MID = "<acme/secret-repo/issues/1@tracker.example>"
DATE = "Tue, 17 Nov 2026 03:00:00 +0000"
SHA = st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)


def _row(frm, subject, uid, date, received, sha):
    return {"account": "a", "folder": "INBOX", "uid": uid, "message_id": MID, "in_reply_to": None, "refs": None,
            "header_from": frm, "header_to": "me@home.example", "header_cc": None, "header_date": date,
            "subject": subject, "received_at": received, "flags": [], "sha256": sha, "list_mail": False}


def _order(held: bool, sha1: str, sha2: str, sha_genuine: str, key: bytes) -> list[str]:
    genuine = _row("Tracker <notifications@tracker.example>", "[acme/secret-repo] Rotate keys (#1)", 3,
                   "Mon, 02 Nov 2026 08:10:00 +0000", dt.datetime(2026, 11, 2, 8, 10, tzinfo=UTC), sha_genuine)
    p1 = _row("x <x@evil.example>", "one", 50, DATE, dt.datetime(2026, 11, 17, 3, 0, tzinfo=UTC), sha1)
    p2 = _row("x <x@evil.example>", "two", 51, DATE, dt.datetime(2026, 11, 17, 3, 1, tzinfo=UTC), sha2)
    silver = patterns.silver_rows([genuine] * held + [p1, p2], {"a": {"Sent"}}, {})
    return [r["subject"] for r in in_mail_order(silver, key) if r["from_address"] == "x@evil.example"]


@given(sha1=SHA, sha2=SHA, sha_genuine=SHA, key=st.binary(min_size=32, max_size=32))
def test_two_probes_under_one_id_fall_in_the_same_order_held_or_unheld(sha1, sha2, sha_genuine, key):
    if len({sha1, sha2, sha_genuine}) < 3:
        return
    assert _order(True, sha1, sha2, sha_genuine, key) == _order(False, sha1, sha2, sha_genuine, key)


def test_round_3c_probe_split_order_the_order_is_no_signal():
    """Round 3c's probe_split_order: over many header blocks and keys, "two" comes first about as often
    held as unheld (before DR-103, never unheld and half the time held)."""
    import hashlib
    import os

    counts = {True: 0, False: 0}
    for i in range(200):
        sha1, sha2, sha_g = (hashlib.sha256(os.urandom(16)).hexdigest() for _ in range(3))
        key = os.urandom(32)
        for held in (True, False):
            counts[held] += _order(held, sha1, sha2, sha_g, key) == ["two", "one"]
    assert counts[True] == counts[False] and 40 < counts[True] < 160
