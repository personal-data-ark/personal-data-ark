"""The mail client reads and never writes: it sends only the read-only commands (a full read of the
made-up mailbox proves it on the fake server's record), fetches each message's headers and the start of
its text with PEEK alone (DR-390), refuses every other command before a byte leaves, refuses a folder the
server will not open read-only, and refuses plaintext and an unchecked certificate."""

from __future__ import annotations

import dataclasses
import ssl
import subprocess

import pytest

from sources import config
from sources.mail_imap import client
from sources.mail_imap.fake_server import FakeImapServer
from sources.tests.conftest import DEPLOY, SH_ENV

READ_VERBS = {"CAPABILITY", "LOGIN", "EXAMINE", "UID SEARCH", "UID FETCH", "LOGOUT"}


def account(port: int, **changes) -> config.MailAccount:
    mail, _ = config.demo_sources("demo", imap_host="127.0.0.1", imap_port=port, ca_file=None,
                                  insecure_for_tests=True)
    return dataclasses.replace(mail[0], **changes)


def test_reading_the_whole_mailbox_sends_only_read_only_commands(fake, manifest):
    with client.ReadOnlyMailbox(account(fake.port)) as box:
        total = 0
        for folder in ("INBOX", "Sent"):
            assert box.examine(folder) == 1
            uids = box.uids()
            got = [f for batch in box.messages(uids) for f in batch]
            assert [f.uid for f in got] == uids
            assert all(f.header.endswith(b"\r\n\r\n") and f.size > len(f.header) for f in got)
            # the text after the header block, whole (every made-up message is under the 64 KB fetched)
            assert all(f.text and len(f.header) + len(f.text) == f.size for f in got)
            assert len(box.flags(uids)) == len(uids)
            total += len(uids)
    assert total == manifest["counts"]["messages"]
    verbs = {" ".join(c.split()[:2]) if c.startswith("UID") else c.split()[0] for c in fake.commands}
    assert verbs <= READ_VERBS, verbs - READ_VERBS
    assert fake.refused == []
    fetches = [c for c in fake.commands if c.startswith("UID FETCH")]
    assert fetches and all(c.endswith(client.MESSAGE_ITEMS) or c.endswith(client.FLAG_ITEMS) for c in fetches)
    # every section is fetched with PEEK, so nothing is marked read (the server refused nothing, above)
    assert all("BODY[" not in c for c in fetches) and any("BODY.PEEK[TEXT]<0.65536>" in c for c in fetches)


@pytest.mark.parametrize("attempt", [
    lambda imap: imap.select('"INBOX"'),                       # SELECT: a read-write open
    lambda imap: imap.store("1", "+FLAGS", "(\\Seen)"),
    lambda imap: imap.uid("STORE", "1", "+FLAGS", "(\\Seen)"),
    lambda imap: imap.expunge(),
    lambda imap: imap.append('"INBOX"', None, None, b"Subject: x\r\n\r\nx"),
    lambda imap: imap.copy("1", '"Sent"'),
    lambda imap: imap.uid("MOVE", "1", '"Sent"'),
    lambda imap: imap.create('"New"'),
    lambda imap: imap.delete('"Sent"'),
    lambda imap: imap.rename('"Sent"', '"Old"'),
    lambda imap: imap.close(),
    lambda imap: imap.uid("FETCH", "1", "(BODY[])"),          # would mark the message read
    lambda imap: imap.uid("FETCH", "1", "(RFC822)"),
    lambda imap: imap.uid("FETCH", "1", "(BODY.PEEK[])"),     # the whole message: not one of the two lists
    lambda imap: imap.uid("FETCH", "1", "(BODY[TEXT])"),      # the text without PEEK: would mark it read
    lambda imap: imap.uid("FETCH", "1", "(UID BODY.PEEK[TEXT])"),   # the text without the cap
])
def test_every_other_command_is_refused_before_it_is_sent(fake, attempt):
    with client.ReadOnlyMailbox(account(fake.port)) as box:
        box.examine("INBOX")
        before = list(fake.commands)
        with pytest.raises(client.WriteRefused):
            attempt(box._imap)
        assert fake.commands == before, "nothing reached the server"
    assert fake.refused == []


def test_a_folder_the_server_will_not_open_read_only_is_not_read(fake):
    fake.examine_reply = "READ-WRITE"
    with client.ReadOnlyMailbox(account(fake.port)) as box:
        with pytest.raises(client.MailError, match="read-only"):
            box.examine("INBOX")
    assert not any(c.startswith("UID") for c in fake.commands)


def test_plaintext_is_refused_without_the_tests_setting_and_beyond_loopback(fake):
    with pytest.raises(client.MailError, match="certificate|reach"):  # TLS to a plaintext server fails closed
        client.ReadOnlyMailbox(account(fake.port, insecure_for_tests=False), timeout=5)
    with pytest.raises(client.MailError, match="loopback"):
        client.ReadOnlyMailbox(account(fake.port, host="imap.example.org"))
    assert not any(c.startswith(("LOGIN", "EXAMINE")) for c in fake.commands)


def test_a_wrong_password_is_refused_without_repeating_the_server(fake):
    with pytest.raises(client.MailError) as err:
        client.ReadOnlyMailbox(account(fake.port, password="not-the-password"))
    assert "refused the sign-in" in str(err.value) and "AUTHENTICATIONFAILED" not in str(err.value)


def test_the_settings_file_cannot_turn_plaintext_on():
    from pda import settings

    assert "insecure_for_tests" not in settings.MAIL_KEYS


def test_parse_fetch_reads_a_literal_with_attributes_on_either_side():
    data = [(b'1 (UID 7 FLAGS (\\Seen \\Recent) BODY[HEADER] {4}', b"a\r\n\r"), b' RFC822.SIZE 99 '
            b'INTERNALDATE " 5-Oct-2026 08:00:00 -0700")', b"2 (UID 9 FLAGS ())"]
    first, second = client.parse_fetch(data)
    assert (first.uid, first.flags, first.size, first.header) == (7, ["\\Seen"], 99, b"a\r\n\r")
    assert first.internaldate.isoformat() == "2026-10-05T08:00:00-07:00"
    assert (second.uid, second.flags, second.header) == (9, [], None)


def test_parse_fetch_reads_the_header_and_the_text_in_either_order():
    """Two literals in one FETCH response (DR-390): imaplib gives a tuple for each, the second's text going
    on the same message; each is the section its text names, whichever comes first."""
    data = [(b'1 (UID 7 FLAGS () RFC822.SIZE 20 BODY[HEADER] {4}', b"a\r\n\r"), (b" BODY[TEXT]<0> {5}", b"hello"),
            b' INTERNALDATE " 5-Oct-2026 08:00:00 -0700")',
            (b"2 (UID 9 BODY[TEXT]<0> {3}", b"bye"), (b" BODY[HEADER] {2}", b"h\n"), b")",
            b"3 (UID 11 FLAGS ())"]
    first, second, third = client.parse_fetch(data)
    assert (first.uid, first.header, first.text, first.size) == (7, b"a\r\n\r", b"hello", 20)
    assert first.internaldate.isoformat() == "2026-10-05T08:00:00-07:00"
    assert (second.uid, second.header, second.text) == (9, b"h\n", b"bye")
    assert (third.uid, third.header, third.text) == (11, None, None)


def test_tls_with_the_demos_own_authority_checks_the_certificate(certs, life_dir):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certs / "tls" / "server.crt", certs / "tls" / "server.key")
    with FakeImapServer(life_dir / "mail", context=context) as server:
        trusted = account(server.port, host="localhost", insecure_for_tests=False, ca_file=str(certs / "ca" / "ca.crt"))
        with client.ReadOnlyMailbox(trusted) as box:
            assert box.examine("INBOX") == 1 and box.uids()
        # The system's authorities do not know the demo's: refused, before any sign-in.
        with pytest.raises(client.MailError, match="certificate"):
            client.ReadOnlyMailbox(dataclasses.replace(trusted, ca_file=None))
        assert sum(c == "LOGIN" for c in server.commands) == 1


def test_the_cert_script_keeps_what_it_made(certs):
    before = (certs / "tls" / "server.crt").read_bytes()
    out = subprocess.run(["sh", str(DEPLOY / "demo-certs.sh"), str(certs / "ca"), str(certs / "tls")],
                         check=True, capture_output=True, text=True, timeout=60, env=SH_ENV)
    assert "already made" in out.stdout and (certs / "tls" / "server.crt").read_bytes() == before
    assert not (certs / "ca" / "ca.key").exists() and not (certs / "tls" / "ca.key").exists()
