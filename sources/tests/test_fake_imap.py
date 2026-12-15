"""The fake IMAP server serves the made-up Maildir by the made-up life's rules (a message's header block
and its text, with PEEK: DR-390), and refuses every command that could write or mark a message read."""

from __future__ import annotations

import socket

import pytest

from sources.mail_imap import fake_server


class Raw:
    """A bare IMAP conversation, so the test can send what no real client of ours ever would."""

    def __init__(self, port: int):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.file = self.sock.makefile("rb")
        self.n = 0
        self.greeting = self.file.readline()

    def __call__(self, command: str) -> list[bytes]:
        self.n += 1
        tag = f"t{self.n}"
        self.sock.sendall(f"{tag} {command}\r\n".encode())
        lines = []
        while True:
            line = self.file.readline()
            lines.append(line)
            if line.startswith(tag.encode() + b" ") or not line:
                return lines

    def close(self):
        self.sock.close()


@pytest.fixture
def raw(fake):
    conn = Raw(fake.port)
    yield conn
    conn.close()


def test_folders_uids_and_uidvalidity_follow_the_made_up_lifes_rules(fake, raw, manifest):
    assert b"read-only" in raw.greeting
    assert raw(f'LOGIN {fake_server.USER} "{fake_server.PASSWORD}"')[-1].split()[1] == b"OK"
    listing = b"".join(raw('LIST "" "*"'))
    assert b'"INBOX"' in listing and b'"Sent"' in listing
    reply = b"".join(raw('EXAMINE "INBOX"'))
    assert b"[UIDVALIDITY 1]" in reply and b"[READ-ONLY]" in reply
    assert f"* {manifest['counts']['inbox']} EXISTS".encode() in reply
    uids = raw("UID SEARCH ALL")[0].split()[2:]
    assert [int(u) for u in uids] == list(range(1, manifest["counts"]["inbox"] + 1))


def test_flags_size_and_internaldate_come_from_the_files(fake, raw, life_dir):
    raw(f'LOGIN {fake_server.USER} "{fake_server.PASSWORD}"')
    raw('EXAMINE "INBOX"')
    names = sorted(p.name for p in (life_dir / "mail" / "INBOX" / "cur").iterdir())
    first = (life_dir / "mail" / "INBOX" / "cur" / names[0]).read_bytes()
    reply = b"".join(raw("UID FETCH 1 (UID FLAGS RFC822.SIZE INTERNALDATE BODY.PEEK[HEADER])"))
    expected_flags = " ".join(sorted(fake_server.MAILDIR_FLAGS[c] for c in names[0].rsplit("!2,", 1)[1]))
    assert f"FLAGS ({expected_flags})".encode() in reply
    assert f"RFC822.SIZE {len(first)}".encode() in reply
    assert b'INTERNALDATE "' in reply and b"-0700" in reply
    header = first[:first.index(b"\r\n\r\n") + 4]
    assert header in reply and first[len(header):].strip() not in reply  # the header block alone was asked


def test_the_text_is_served_with_peek_whole_or_in_part(fake, raw, life_dir):
    """BODY.PEEK[TEXT] (DR-390): the bytes after the header block, whole or from <offset.length>, and the
    message stays as it was: nothing refused, no flag changed."""
    raw(f'LOGIN {fake_server.USER} "{fake_server.PASSWORD}"')
    raw('EXAMINE "INBOX"')
    names = sorted(p.name for p in (life_dir / "mail" / "INBOX" / "cur").iterdir())
    first = (life_dir / "mail" / "INBOX" / "cur" / names[0]).read_bytes()
    text = first[first.index(b"\r\n\r\n") + 4:]
    reply = b"".join(raw("UID FETCH 1 (UID FLAGS BODY.PEEK[HEADER] BODY.PEEK[TEXT]<0.65536>)"))
    assert f"BODY[TEXT]<0> {{{len(text)}}}".encode() in reply and reply.count(text) >= 1
    part = b"".join(raw("UID FETCH 1 (UID BODY.PEEK[TEXT]<2.5>)"))
    assert b"BODY[TEXT]<2> {5}\r\n" + text[2:7] + b")" in part
    whole = b"".join(raw("UID FETCH 1 (UID BODY.PEEK[TEXT])"))
    assert f"BODY[TEXT] {{{len(text)}}}".encode() in whole
    flags = b"".join(raw("UID FETCH 1 (UID FLAGS)"))
    expected_flags = " ".join(sorted(fake_server.MAILDIR_FLAGS[c] for c in names[0].rsplit("!2,", 1)[1]))
    assert f"FLAGS ({expected_flags})".encode() in flags
    assert fake.refused == []


@pytest.mark.parametrize("command", [
    'SELECT "INBOX"', "UID STORE 1 +FLAGS (\\Seen)", "STORE 1 +FLAGS (\\Deleted)", "EXPUNGE", "UID EXPUNGE 1",
    'APPEND "INBOX" {3}', 'UID COPY 1 "Sent"', 'UID MOVE 1 "Sent"', 'CREATE "New"', 'DELETE "Sent"',
    'RENAME "Sent" "Old"', "CLOSE", "UID FETCH 1 (BODY[])", "UID FETCH 1 (RFC822)", "UID FETCH 1 (BODY[HEADER])",
    "UID FETCH 1 (BODY[TEXT])", "UID FETCH 1 (BODY[TEXT]<0.65536>)", "UID FETCH 1 (RFC822.TEXT)",
])
def test_every_write_and_every_fetch_without_peek_is_refused(fake, raw, command):
    raw(f'LOGIN {fake_server.USER} "{fake_server.PASSWORD}"')
    raw('EXAMINE "INBOX"')
    reply = raw(command)[-1]
    assert reply.split()[1] == b"NO"
    assert len(fake.refused) == 1


def test_a_wrong_sign_in_is_refused_and_nothing_is_served(fake, raw):
    assert raw(f'LOGIN {fake_server.USER} "not-it"')[-1].split()[1] == b"NO"
    assert raw('EXAMINE "INBOX"')[-1].split()[1] == b"BAD"
    assert all(not c.endswith("not-it") for c in fake.commands)  # the sign-in's words are never recorded


def test_tokens_read_quoted_strings():
    assert fake_server.tokens('demo "made-up \\"x\\" box"') == ["demo", 'made-up "x" box']
    assert fake_server.uid_set("1:3,7,9:*", 10) == {1, 2, 3, 7, 9, 10}
