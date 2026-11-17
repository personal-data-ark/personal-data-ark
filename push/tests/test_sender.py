"""The push sender on this machine: a card's id in, a notification of fixed words out, signed with
this machine's VAPID key and encrypted for each device, to the push services alone; the contact is
required and real-looking; the keys are made once. The fake push service runs on 127.0.0.1 here
(the compose test runs it on the tests' internal network)."""

from __future__ import annotations

import base64
import http.client
import json
import secrets
import os
import socket
import threading
import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from pda import names
from pda.push_services import contact_problem, endpoint_allowed
from push import __main__ as push_main
from push import sender
from push.tests import fakepush

# The contact the tests sign with: an https: page (never contacted here), so no address sits in the file.
CONTACT = "mailto:push-tests@example.org"     # taken under the tests' switch alone
CARD = "c-" + "A1b2" * 6


def device():
    """A browser's subscription keys: its private key (kept by the test) and what it sends."""
    key = ec.generate_private_key(ec.SECP256R1())
    point = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth = secrets.token_bytes(16)
    enc = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731
    return key, auth, {"p256dh": enc(point), "auth": enc(auth)}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def fake(tmp_path):
    port, out = free_port(), tmp_path / "kept.json"
    threading.Thread(target=fakepush.main, args=(port, str(out)), daemon=True).start()
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    return port, out


@pytest.fixture
def keys(tmp_path):
    return sender.make_keys(tmp_path / "secrets")


def test_the_notification_is_fixed_words_and_the_card_alone():
    shown = names.load()
    note = sender.notification(CARD, shown)
    assert note == {"title": shown["app.title"], "body": shown.notification(), "card": CARD,
                    "url": f"/#/approvals/{CARD}"}
    for bad in ("c-short", "t-" + "A" * 24, CARD + " and the request's text", "../" + CARD):
        with pytest.raises(ValueError):
            sender.notification(bad, shown)


def test_the_keys_are_made_once(keys, tmp_path):
    private, public = keys
    loaded = serialization.load_pem_private_key(private.read_bytes(), password=None)
    assert isinstance(loaded, ec.EllipticCurvePrivateKey) and loaded.curve.name == "secp256r1"
    assert len(fakepush.b64(public.read_text().strip())) == 65
    if os.name != "nt":
        assert private.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        sender.make_keys(tmp_path / "secrets")


def test_the_private_key_is_written_locked_in_a_locked_folder(keys, tmp_path):
    """(Round 1 review, crypto-auth M1) Through pda/secret_files.py: on Windows the key's access list is
    this machine's user, SYSTEM and the Administrators, inheriting nothing (a chmod did nothing there);
    the folder made locked. Tests on pytest's own folder alone."""
    from pda import secret_files

    private, public = keys
    for each in (private, private.parent):
        assert secret_files.problems(each) == [], each
        assert secret_files._loose(each) is None, each
    assert isinstance(serialization.load_pem_private_key(secret_files.read(private).encode("ascii"), password=None),
                      ec.EllipticCurvePrivateKey)
    assert not list(private.parent.glob("*.new"))


def test_keys_are_refused_into_a_folder_another_account_may_change(tmp_path, capsys):
    """A secrets folder that is there and not locked (a checkout at a drive's root): no key is made, and
    the words name the command that locks it."""
    from pda import secret_files
    from push import __main__ as cli

    folder = tmp_path / "secrets"
    folder.mkdir()
    if secret_files.WINDOWS:
        me = secret_files.current_sid()
        secret_files.set_sddl(folder, f"D:(A;OICI;0x1301bf;;;AU)(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;{me})")
    else:
        os.chmod(folder, 0o777)
    with pytest.raises(secret_files.Unsafe):
        sender.make_keys(folder)
    assert cli.main(["keys", "--out", str(folder)]) == 2
    assert "secure-secrets" in capsys.readouterr().err
    assert list(folder.iterdir()) == []
    secret_files.secure(folder)                    # the user's one command, then the keys are made
    private, _ = sender.make_keys(folder)
    assert secret_files.problems(private) == []


@pytest.mark.parametrize("value, ok", [
    ("https://push.example.org", True), ("mailto:someone@example.org", True), ("mailto:me@example.net", False),
    ("https://push.example.org/contact", False), (None, False), ("", False),
    ("mailto:someone@localhost", False), ("mailto:someone@example.com", False), ("mailto:me@host.test", False),
    ("someone@example.org", False), ("http://push.example.org", False), ("mailto:@example.org", False),
    ("mailto:me@host.localhost", False), ("mailto:me@intranet", False), ("https://printer.local/x", False),
])
def test_the_contact_is_required_and_real_looking(value, ok, monkeypatch):
    """No test names a domain someone may own: example.org stands for a real one here, the check's
    list of made-up domains taken without it for this test alone (example.com stays refused)."""
    from pda import push_services

    monkeypatch.setattr(push_services, "NOT_REAL", tuple(d for d in push_services.NOT_REAL if d != "example.org"))
    assert (contact_problem(value) is None) is ok


def test_a_reserved_contact_is_taken_under_the_tests_switch_alone():
    assert contact_problem(CONTACT) is not None, "never from the settings or the real start"
    assert contact_problem(CONTACT, allow_reserved_for_tests=True) is None
    for value in ("mailto:me@localhost", "mailto:me@host.test", "https://printer.local", "mailto:@example.org"):
        assert contact_problem(value, allow_reserved_for_tests=True) is not None, value


@pytest.mark.parametrize("endpoint, ok", [
    ("https://fcm.googleapis.com/fcm/send/abc", True), ("https://web.push.apple.com/QGx", True),
    ("https://updates.push.services.mozilla.com/wpush/v2/x", True), ("https://wns2-db5p.notify.windows.com/w/?t=1", True),
    ("http://fcm.googleapis.com/fcm/send/abc", False), ("https://fcm.googleapis.com.evil.example/x", False),
    ("https://evil.example/fcm.googleapis.com", False), ("https://a.b.push.apple.com/x", False),
    ("https://fcm.googleapis.com:8443/x", False),
    ("https://127.0.0.1/x", False), ("http://fake-push:8443/sub/1", False), (None, False),
])
def test_only_the_push_services_are_endpoints(endpoint, ok):
    assert endpoint_allowed(endpoint) is ok


def test_the_tests_fake_service_is_allowed_only_where_named():
    assert endpoint_allowed("http://fake-push:8443/sub/1", "fake-push:8443")
    assert not endpoint_allowed("http://fake-push:8444/sub/1", "fake-push:8443")


def test_a_card_reaches_each_device_signed_and_encrypted_and_gone_ones_are_reported(fake, keys, tmp_path):
    port, out = fake
    private, public = keys
    key, auth, sent_keys = device()
    subs = [{"endpoint": f"http://127.0.0.1:{port}/sub/one", "keys": sent_keys},
            {"endpoint": f"http://127.0.0.1:{port}/sub/gone", "keys": device()[2]},
            {"endpoint": "https://evil.example/x", "keys": device()[2]}]
    (tmp_path / "subs.json").write_text(json.dumps(subs), encoding="utf-8")
    shown = names.load()
    made = sender.Sender(private, CONTACT, tmp_path / "subs.json", shown, test_service=f"127.0.0.1:{port}",
                         allow_reserved_for_tests=True)
    assert made.send(CARD) == {"sent": 1, "gone": [subs[1]["endpoint"]], "failed": 1}
    kept = json.loads(out.read_text(encoding="utf-8"))
    first = next(r for r in kept if r["path"] == "/sub/one")
    payload = fakepush.check(first, vapid_public=public.read_text().strip(), sub_private=key, auth=auth,
                             origin=f"http://127.0.0.1:{port}", contact=CONTACT)
    assert payload == sender.notification(CARD, shown)
    assert len(kept) == 2, "nothing went to an address off the list"


PUBLIC = "203.0.113.14"  # a documentation address (RFC 5737), taken as public in these tests alone


@pytest.fixture
def documentation_is_public(monkeypatch):
    """The sender refuses non-public addresses; a documentation address stands for a public one here."""
    from pda import addresses

    real = addresses.is_public
    monkeypatch.setattr(addresses, "is_public", lambda ip: str(ip) == PUBLIC or real(ip))


@pytest.mark.parametrize("resolved", [["127.0.0.1"], ["10.1.2.3"], ["172.17.0.1"], ["192.168.65.254"],
                                      ["100.64.0.7"], ["169.254.169.254"], ["::1"], ["::ffff:172.18.0.2"],
                                      [PUBLIC, "172.18.0.2"], []])
def test_a_push_service_name_resolving_to_a_private_address_is_refused_at_connect(keys, tmp_path, monkeypatch,
                                                                                  resolved, documentation_is_public):
    """The name is on the push services' list; at connect time it resolves to this machine, the
    host's gateway, the store's network or another private address: refused, no socket opened."""
    opened = []

    def connect(*args, **kwargs):
        opened.append(args)
        raise OSError("never reached")
    monkeypatch.setattr(sender, "create_connection", connect)
    subs = [{"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": device()[2]}]
    (tmp_path / "subs.json").write_text(json.dumps(subs), encoding="utf-8")
    made = sender.Sender(keys[0], CONTACT, tmp_path / "subs.json", names.load(), allow_reserved_for_tests=True,
                         resolver=lambda host, port: resolved)
    assert made.send(CARD) == {"sent": 0, "gone": [], "failed": 1}
    assert opened == [], "refused before any connection"


def test_a_public_address_is_connected_to_by_its_vetted_address(keys, tmp_path, monkeypatch,
                                                                 documentation_is_public):
    opened = []

    def connect(address, *args, **kwargs):
        opened.append(address)
        raise OSError("not in the tests")
    monkeypatch.setattr(sender, "create_connection", connect)
    subs = [{"endpoint": "https://web.push.apple.com/QGx", "keys": device()[2]}]
    (tmp_path / "subs.json").write_text(json.dumps(subs), encoding="utf-8")
    made = sender.Sender(keys[0], CONTACT, tmp_path / "subs.json", names.load(), allow_reserved_for_tests=True,
                         resolver=lambda host, port: [PUBLIC])
    assert made.send(CARD)["failed"] == 1
    assert opened and all(a == (PUBLIC, 443) for a in opened)


def test_plain_http_reaches_the_tests_fake_service_alone(fake):
    import requests

    port, _ = fake
    for allowed in (None, f"127.0.0.1:{port + 1}"):
        session = requests.Session()
        session.trust_env = False
        session.mount("http://", sender.vetted_adapter(allowed))
        with pytest.raises(requests.ConnectionError):
            session.post(f"http://127.0.0.1:{port}/sub/one", data=b"x", timeout=5)


def test_the_sender_refuses_to_start_without_a_real_contact(keys, tmp_path):
    with pytest.raises(ValueError):
        sender.Sender(keys[0], "mailto:me@example.com", tmp_path / "subs.json", names.load())
    assert push_main.main(["keys", "--out", str(tmp_path / "secrets")]) == 2, "the keys are there already"


def test_the_sender_answers_the_page_alone_with_a_card_id_alone(keys, tmp_path):
    made = sender.Sender(keys[0], CONTACT, tmp_path / "none.json", names.load(), allow_reserved_for_tests=True)

    def post(server, body):
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        conn.request("POST", "/notify", body=json.dumps(body))
        resp = conn.getresponse()
        out = resp.status, json.loads(resp.read())
        conn.close()
        return out

    page = push_main.PushServer(("127.0.0.1", 0), made, trusted_peers=("127.0.0.1",))
    elsewhere = push_main.PushServer(("127.0.0.1", 0), made, trusted_peers=("10.0.0.9",))
    for server in (page, elsewhere):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert post(elsewhere, {"card": CARD}) == (403, {"error": "not-the-page"})
        assert post(page, {"card": CARD}) == (200, {"sent": 0, "gone": [], "failed": 0})
        for bad in ({"card": CARD, "text": "the request"}, {"card": "c-x"}, {"ticket": CARD}, ["c"]):
            assert post(page, bad)[0] == 400, bad
    finally:
        for server in (page, elsewhere):
            server.shutdown()
            server.server_close()
