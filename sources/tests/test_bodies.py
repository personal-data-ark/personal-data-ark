"""A message's plain-text body, read by the mail source and kept through bronze, silver and gold (DR-390): read
over IMAP with PEEK it equals the made-up life's own, and the planted bodies are kept as written; the transfer
encodings, charsets, multipart and HTML are decoded; the cap is 4000 characters; a body nobody can read is empty,
never a failed run; and the header's SHA-256 is the header block's alone, so no order changes."""

from __future__ import annotations

import base64
import hashlib
import time

import pytest

from demo import files
from sources import gold, people
from sources.mail_imap import bronze, client, patterns
from sources.tests.conftest import LOADED_AT
from sources.tests.test_client import account

HEAD = b"From: Ann Example <ann@example.invalid>\r\nTo: me@example.invalid\r\nSubject: s\r\nMIME-Version: 1.0\r\n"


def row(header: bytes, text: bytes | None) -> dict:
    return bronze.header_row("a", "INBOX", 1, client.Fetched(uid=1, flags=[], header=header, text=text), LOADED_AT)


def test_the_made_up_mailbox_read_over_imap_is_the_generators_own_body_and_all(fake, made, rendered):
    """Every message the fake server serves, read by the client and kept by bronze's rule, is the row the generator
    writes (demo/files.py, which writes the rule again since the demo's container mounts demo/ alone): its body
    too, and its sha256 still the header block's."""
    direct = {(r["folder"], r["uid"]): r for r in files.mail_rows(made, rendered, LOADED_AT)}
    got = {}
    with client.ReadOnlyMailbox(account(fake.port)) as box:
        for folder in ("INBOX", "Sent"):
            box.examine(folder)
            for f in (f for batch in box.messages(box.uids()) for f in batch):
                got[(folder, f.uid)] = bronze.header_row("demo", folder, 1, f, LOADED_AT)
                assert got[(folder, f.uid)]["sha256"] == hashlib.sha256(f.header).hexdigest()
    assert got.keys() == direct.keys()
    for key, r in got.items():
        assert r == direct[key], key
    assert all(r["body"] for r in got.values()), "every made-up message has text"
    assert fake.refused == []
    by_planted = {m.planted: m for m in made.messages if m.planted}
    bodies = {r["subject"]: r["body"] for r in got.values()}
    for planted in ("contact-detail", "injection", "credential"):
        m = by_planted[planted]
        assert bodies[m.subject] == m.body.strip(), planted


@pytest.mark.parametrize("header,text,expected", [
    (b"Content-Type: text/plain; charset=iso-8859-1\r\nContent-Transfer-Encoding: quoted-printable\r\n\r\n",
     b"Caf=E9 cr=E8me on Friday=3F\r\n", "Café crème on Friday?"),
    (b"Content-Type: text/plain; charset=utf-8\r\nContent-Transfer-Encoding: base64\r\n\r\n",
     base64.b64encode("Grüße aus Köln\r\nZeile zwei".encode()) + b"\r\n", "Grüße aus Köln\nZeile zwei"),
    (b"Content-Type: text/plain; charset=x-made-up\r\n\r\n", "café".encode(), "café"),   # unknown: UTF-8
    (b"\r\n", b"Plain, no type at all.\r\n\r\n\r\n\r\n\r\nBye\r\n", "Plain, no type at all.\n\nBye"),
    (b"Content-Type: multipart/alternative; boundary=\"zz\"\r\n\r\n",
     b"--zz\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<p>the html</p>\r\n"
     b"--zz\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nthe plain text\r\n--zz--\r\n", "the plain text"),
    (b"Content-Type: multipart/mixed; boundary=\"zz\"\r\n\r\n",
     b"--zz\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nSee the file.\r\n"
     b"--zz\r\nContent-Type: application/pdf\r\nContent-Transfer-Encoding: base64\r\n\r\nJVBERi0=\r\n--zz--\r\n",
     "See the file."),
    (b"Content-Type: text/html; charset=utf-8\r\n\r\n",
     b"<html><head><title>t</title><style>p{}</style></head><body><p>Hi &amp; welcome</p>Line<br>two"
     b"<script>never()</script></body></html>", "Hi & welcome\nLine\ntwo"),
    (b"Content-Type: application/pdf\r\n\r\n", b"%PDF-1.7", ""),          # no text at all
    (b"Content-Type: text/plain\r\n\r\n", b"a\x00b\x07c\td\x1be", "abc\tde"),   # control characters but the tab
])
def test_encodings_charsets_multipart_and_html_are_read(header, text, expected):
    assert row(HEAD + header, text)["body"] == expected


def test_a_body_is_cut_to_its_first_4000_characters():
    long = ("x" * 3999 + " " + "y" * 100).encode()
    kept = row(HEAD + b"Content-Type: text/plain\r\n\r\n", long)["body"]
    assert bronze.BODY_MAX == 4000 and kept == "x" * 3999          # cut at 4000, then its trailing space trimmed
    # a word the cut would split is dropped whole, so no prefix of a key or password is left (review L4)
    assert row(HEAD + b"\r\n", b"z" * 9000)["body"] == ""
    split = ("w " * 1990 + "sk-" + "Q7" * 40).encode()             # a key that runs past character 4000
    assert row(HEAD + b"\r\n", split)["body"] == ("w " * 1990).strip()
    exact = ("v" * 3999 + " next").encode()                         # the cut on a space: the last word kept
    assert row(HEAD + b"\r\n", exact)["body"] == "v" * 3999
    assert client.TEXT_BYTES == 65_536 and "BODY.PEEK[TEXT]<0.65536>" in client.MESSAGE_ITEMS


def test_a_message_without_text_or_with_text_nobody_can_read_keeps_an_empty_body():
    """Empty, never null: null marks a row read before bodies were kept, which the source reads again once."""
    assert row(HEAD + b"\r\n", None)["body"] == ""                        # the server gave no text
    assert row(HEAD + b"\r\n", b"")["body"] == ""
    broken = HEAD + b"Content-Type: multipart/mixed; boundary=\"zz\"\r\n\r\n"
    assert row(broken, b"--zz\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Transfer-Encoding: base64"
                       b"\r\n\r\n!!!not base64")["body"] in ("", "!!!not base64")
    assert bronze.fits(row(HEAD + b"\r\n", b"\xff\xfe\x00 bytes that are no UTF-8 \xc3"))


def test_html_a_stranger_wrote_to_be_slow_is_read_in_time():
    """No regular expression a stranger's `<<<<` makes quadratic: 64 KB of each read in well under a second."""
    began = time.monotonic()
    for hostile in ("<" * 65_536, "<script" * 9_000, "<a" * 32_000 + ">", "<style>" + "x" * 65_000):
        bronze.body_text(HEAD + b"Content-Type: text/html\r\n\r\n", hostile.encode())
    assert time.monotonic() - began < 2


def test_the_header_hash_is_the_header_blocks_alone():
    header = HEAD + b"Content-Type: text/plain\r\n\r\n"
    one, other = row(header, b"first text"), row(header, b"another text")
    assert one["sha256"] == other["sha256"] == hashlib.sha256(header).hexdigest()
    assert (one["body"], other["body"]) == ("first text", "another text")


def test_silver_and_gold_carry_the_kept_copys_body(made, rendered):
    direct = files.mail_rows(made, rendered, LOADED_AT)
    silver = patterns.silver_rows([dict(r) for r in direct], {made.account: {"Sent"}}, {})
    by_sha = {r["sha256"]: r["body"] for r in direct}
    assert silver and all(r["body"] == by_sha[r["sha256"]] for r in silver)
    side = people.side_of(silver, [], people.Own())
    built = gold.mail_rows(silver, side)
    assert [r["body"] for r in built] == [r["body"] for r in silver]
    assert "body" in gold.MAIL and "body" in patterns.SILVER and "body" in bronze.COLUMNS
    # an empty body in bronze is none in silver, as a message without text
    assert patterns.silver_rows([dict(direct[0], body="")], {made.account: {"Sent"}}, {})[0]["body"] is None


# --- the review of PR #122 ------------------------------------------------------------------------------------

QUOTES = b'"' * 64_000
MULTI = b"Content-Type: multipart/mixed; boundary=\"zz\"\r\n\r\n"


@pytest.mark.parametrize("header,text", [
    # a part's Content-Type of 64 KB of `""""` (13 s to parse before), on one line or folded over many
    (MULTI, b"--zz\r\nContent-Type: text/plain; a=" + QUOTES + b"\r\n\r\nhi\r\n--zz--\r\n"),
    (MULTI, b"--zz\r\nContent-Type: text/plain; a=" + b"\r\n ".join([b'"' * 70] * 850) + b"\r\n\r\nhi\r\n--zz--\r\n"),
    # many parts of 2 KB of quotes each (44 s before)
    (MULTI, b"".join(b"--zz\r\nContent-Type: text/plain; a=" + b'"' * 2100 + b"\r\n\r\nx\r\n" for _ in range(28))),
    # a message inside a part, its own header block long
    (MULTI, b"--zz\r\nContent-Type: message/rfc822\r\n\r\nContent-Type: text/plain; a=" + QUOTES + b"\r\n\r\nhi\r\n"),
    # the message's own Content-Type of 16 KB, which the header cap lets through (3 s before)
    (b"Content-Type: text/plain; a=" + b'"' * 16_000 + b"\r\n\r\n", b"hi"),
    # the final security round (DR-398): a top-level message/rfc822, whose inner header no boundary marks (11 s
    # before), and a part whose message/ type is folded onto its next line (15 s before)
    (b"Content-Type: message/rfc822\r\n\r\n", b"Content-Type: text/plain; a=" + b'""""' * 10_000 + b"\r\n\r\nhi\r\n"),
    (MULTI, b"--zz\r\nContent-Type:\r\n message/rfc822\r\n\r\nContent-Type: text/plain; a=" + QUOTES
     + b"\r\n\r\nhi\r\n--zz--\r\n"),
], ids=["part", "part-folded", "many-parts", "nested-message", "top-level", "top-level-message", "folded-message"])
def test_a_mime_field_a_stranger_made_slow_is_refused_in_time(header, text):
    """A MIME field longer than 2 KB, top-level or in a part, is never parsed: the body is empty, at once (DR-390,
    review M2)."""
    began = time.monotonic()
    assert row(HEAD + header, text)["body"] == ""
    assert time.monotonic() - began < 1


def test_the_header_row_never_parses_a_long_mime_field():
    """The header row's own parse empties a MIME field over the body's cap, its name kept, so the parser never
    reads its parameters (DR-400: a 16 KB top-level Content-Type took 0.4 s there); the other headers are read."""
    long = b"Content-Type: text/plain; a=" + b'"' * 16_000 + b"\r\n"
    capped, over = bronze._cap(HEAD + long + b"\r\n")
    assert b"Content-Type:\r\n" in capped and b'""' not in capped
    assert over == {"content-type"}
    short = b"Content-Type: text/plain; charset=utf-8\r\n"
    assert bronze._cap(HEAD + short + b"x" * 3000 + b": y\r\n\r\n")[0].count(short) == 1


def test_ordinary_long_headers_and_lines_still_give_a_body():
    """A long To is no MIME field, and a long line of text is no header: the body is read."""
    to = b"To: " + b", ".join(b"p%d@example.invalid" % i for i in range(200)) + b"\r\n"
    assert len(to) > bronze.MIME_FIELD_MAX
    assert row(HEAD + to + b"Content-Type: text/plain\r\n\r\n", b"Hello")["body"] == "Hello"
    assert row(HEAD + b"\r\n", b"-- \r\n" + b"y" * 3000)["body"] == "-- \n" + "y" * 3000
    alt = b"--zz\r\nContent-Type: text/plain\r\n\r\n" + b"long " * 900 + b"\r\n--zz--\r\n"
    assert row(HEAD + MULTI.replace(b"mixed", b"alternative"), alt)["body"].split()[:2] == ["long", "long"]


def test_html_self_closing_hidden_elements_and_comments():
    """`<style/>` holds nothing, so the text after it is kept; a comment is skipped whole, a `>` inside it too
    (review L3)."""
    assert " ".join(bronze._untagged("<style/>kept<script/> too<head/> and").split()) == "kept too and"
    assert " ".join(bronze._untagged("a <!-- x > hidden --> b <!-- never closed").split()) == "a b"


def test_a_literal_with_an_origin_of_two_numbers_and_an_unknown_one():
    """`BODY[TEXT]<0.65536>` is the text (review L1); a literal of a section not asked for is ignored, never
    taken for the header block."""
    data = [(b"1 (UID 7 BODY[TEXT]<0.65536> {5}", b"hello"), (b" BODY[HEADER] {3}", b"h\r\n"), b")",
            (b"2 (UID 8 BODY[HEADER.FIELDS (FROM)] {4}", b"odd!"), b")"]
    first, second = client.parse_fetch(data)
    assert (first.header, first.text) == (b"h\r\n", b"hello")
    assert (second.uid, second.header, second.text) == (8, None, None)


def test_rows_are_built_and_inserted_a_batch_at_a_time():
    """Bronze takes the messages one batch at a time: each batch's rows are inserted, and its raw text let go,
    before the next batch is fetched (review M1), so a mailbox is never held whole."""
    from sources import config

    log: list = []
    batches = [[client.Fetched(uid=u, flags=[], header=HEAD + b"\r\n", text=b"text %d" % u) for u in (b, b + 1)]
               for b in (1, 3, 5)]

    class Box:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def examine(self, folder):
            return 1

        def uids(self):
            return [1, 2, 3, 4, 5, 6]

        def flags(self, uids):
            return []

        def messages(self, uids):
            for i, batch in enumerate(batches):
                log.append(("fetched", i))
                yield batch
                assert all(f.text is None for f in batch), "the raw text is let go once its row is built"

    class Cursor:
        rowcount = 0

        def execute(self, sql, args=None):
            pass

        def fetchall(self):
            return []

        def executemany(self, sql, rows):
            log.append(("inserted", [r[3] for r in rows]))

    class Conn:
        def cursor(self):
            return Cursor()

    account = config.MailAccount(account="a", host="h", port=993, username="u", password="made-up")
    stats = bronze.sync_account(Conn(), account, LOADED_AT, opener=lambda acc: Box())
    assert stats["new"] == 6
    assert log == [("fetched", 0), ("inserted", [1, 2]), ("fetched", 1), ("inserted", [3, 4]),
                   ("fetched", 2), ("inserted", [5, 6])]


def test_the_client_fetches_the_next_batch_only_when_asked(fake, monkeypatch):
    monkeypatch.setattr(client, "BATCH", 5)
    with client.ReadOnlyMailbox(account(fake.port)) as box:
        box.examine("INBOX")
        uids = box.uids()
        batches = box.messages(uids)
        before = sum(c.startswith("UID FETCH") for c in fake.commands)
        first = next(batches)
        assert len(first) == 5 and sum(c.startswith("UID FETCH") for c in fake.commands) == before + 1
        rest = [f for batch in batches for f in batch]
        assert len(first) + len(rest) == len(uids)
