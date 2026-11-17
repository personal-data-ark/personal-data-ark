"""SHA256SUMS's signature, checked in plain Python against a pinned key (Part J's second review, g;
DR-56). The keys and signatures here are made up in the test (an RSA key made by `cryptography`, the
OpenPGP packets put together by hand), never Ubuntu's."""

from __future__ import annotations

import base64
import hashlib
import subprocess
import sys

import pytest

from action_agent import config, pgp

rsa = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.rsa")
padding = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.padding")
hashes = pytest.importorskip("cryptography.hazmat.primitives.hashes")

SUMS = b"0" * 64 + b" *ubuntu-26.04-live-server-amd64.iso\n"


def mpi(n: int) -> bytes:
    return n.bit_length().to_bytes(2, "big") + n.to_bytes((n.bit_length() + 7) // 8, "big")


def packet(tag: int, body: bytes, old: bool = False) -> bytes:
    if old:
        return bytes([0x80 | (tag << 2) | 1]) + len(body).to_bytes(2, "big") + body
    return bytes([0xC0 | tag, 0xFF]) + len(body).to_bytes(4, "big") + body


def subpacket(kind: int, body: bytes) -> bytes:
    return bytes([len(body) + 1, kind]) + body


class Key:
    def __init__(self):
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        numbers = self.private.public_key().public_numbers()
        self.body = b"\x04" + (1_700_000_000).to_bytes(4, "big") + b"\x01" + mpi(numbers.n) + mpi(numbers.e)
        self.fingerprint = hashlib.sha1(b"\x99" + len(self.body).to_bytes(2, "big") + self.body).hexdigest().upper()

    def block(self, armour: bool = True) -> bytes:
        data = packet(6, self.body, old=True) + packet(13, b"Made-up signer <signer@example.org>")
        if not armour:
            return data
        lines = base64.b64encode(data).decode()
        wrapped = "\n".join(lines[i:i + 64] for i in range(0, len(lines), 64))
        return f"-----BEGIN PGP PUBLIC KEY BLOCK-----\nComment: made up\n\n{wrapped}\n=AAAA\n-----END PGP PUBLIC KEY BLOCK-----\n".encode()

    def sign(self, document: bytes, kind: int = 0, hash_id: int = 8, issuer: str | None = None, hashed: bytes | None = None,
             unhashed: bytes | None = None) -> bytes:
        issuer = issuer or self.fingerprint
        if hashed is None:
            hashed = subpacket(2, (1_700_000_100).to_bytes(4, "big")) + subpacket(33, b"\x04" + bytes.fromhex(issuer))
        if unhashed is None:
            unhashed = subpacket(16, bytes.fromhex(issuer[-16:]))
        portion = bytes([4, kind, 1, hash_id]) + len(hashed).to_bytes(2, "big") + hashed
        if kind == 1:
            document = b"\r\n".join(document.replace(b"\r\n", b"\n").split(b"\n"))
        algorithm = {8: hashes.SHA256(), 10: hashes.SHA512(), 2: hashes.SHA1()}[hash_id]
        name = {8: "sha256", 10: "sha512", 2: "sha1"}[hash_id]
        signed = document + portion + b"\x04\xff" + len(portion).to_bytes(4, "big")
        signature = self.private.sign(signed, padding.PKCS1v15(), algorithm)
        left16 = hashlib.new(name, signed).digest()[:2]
        body = portion + len(unhashed).to_bytes(2, "big") + unhashed + left16 + mpi(int.from_bytes(signature, "big"))
        return packet(2, body)


@pytest.fixture(scope="module")
def key():
    return Key()


@pytest.fixture(scope="module")
def other():
    return Key()


def test_a_signature_by_the_pinned_key_passes(key):
    assert pgp.verify(SUMS, key.sign(SUMS), key.block(), key.fingerprint) == key.fingerprint
    assert pgp.verify(SUMS, key.sign(SUMS, hash_id=10), key.block(armour=False), key.fingerprint.lower())
    text = b"line one\nline two\n"
    assert pgp.verify(text, key.sign(text, kind=1), key.block(), key.fingerprint)


def test_one_good_signature_among_others_passes(key, other):
    both = other.sign(SUMS) + key.sign(SUMS)
    assert pgp.verify(SUMS, both, key.block(), key.fingerprint) == key.fingerprint


@pytest.mark.parametrize("change", ["list", "key", "pin", "issuer", "sha1", "nothing-signed", "junk"])
def test_anything_else_is_refused(key, other, change):
    sums, sig, block, pin = SUMS, key.sign(SUMS), key.block(), key.fingerprint
    if change == "list":
        sums = SUMS.replace(b"0" * 64, b"1" * 64)
    elif change == "key":                    # another key, pinned as it is: the signature is not its
        block, pin = other.block(), other.fingerprint
    elif change == "pin":                    # the right key, but not the pinned one
        pin = other.fingerprint
    elif change == "issuer":                 # signed by another key claiming to be the pinned one
        sig = other.sign(SUMS, issuer=key.fingerprint)
    elif change == "sha1":
        sig = key.sign(SUMS, hash_id=2)
    elif change == "nothing-signed":
        sig = packet(13, b"no signature here")
    else:
        sig = b"\x00not a packet"
    with pytest.raises(pgp.SignatureError):
        pgp.verify(sums, sig, block, pin)


def test_a_cut_short_signature_is_refused(key):
    with pytest.raises(pgp.SignatureError):
        pgp.verify(SUMS, key.sign(SUMS)[:-40], key.block(), key.fingerprint)


def test_the_pin_is_ubuntus_cd_image_key_and_the_build_checks_before_it_trusts_a_hash():
    assert config.UBUNTU_SIGNER_FINGERPRINT == "843938DF228D22F7B3742BC0D94AA3F0EFE21092"
    assert config.UBUNTU_KEY_URL.startswith("https://keyserver.ubuntu.com/") and config.UBUNTU_SIGNER_FINGERPRINT in config.UBUNTU_KEY_URL
    from pathlib import Path

    build = (Path(config.__file__).parent / "vm" / "build.ps1").read_text(encoding="ascii")
    check = build.index("& $Python -I -c $script:ArkPythonBoot $script:Repo check-sums $sumsFile")
    assert build.index('"$($C.release)/SHA256SUMS.gpg"') < check < build.index("$want, $name = $Matches[1], $Matches[2]")
    assert check < build.index('-OutFile "$iso.partial"')
    assert "if ($code -ne 0) { throw \"SHA256SUMS is not shown to be signed" in build
    # (Part J2's review, 5) The list is read once, by check-sums: the build uses its printed line alone,
    # whose name must carry the settings' release version (4).
    assert "ReadAllText" not in build and "Get-Content -LiteralPath $sumsFile" not in build
    assert "$line = \"$(@($said)[-1])\"" in build
    assert "'^ISO ([0-9a-f]{64}) (ubuntu-' + [regex]::Escape($C.release_version)" in build


CREATED = subpacket(2, (1_700_000_100).to_bytes(4, "big"))
SHORT_FPR = CREATED + subpacket(33, b"\x04\x01\x02")
EMPTY_FPR = CREATED + bytes([1, 33])


@pytest.mark.parametrize("hashed,unhashed", [
    (CREATED, bytes([1, 16])),                                   # an empty issuer: it would end every fingerprint
    (CREATED, subpacket(16, b"\x01\x02\x03\x04")),             # a key id of 8 hex characters, not 16
    (EMPTY_FPR, None),                                           # an empty issuer fingerprint
    (SHORT_FPR, None),                                           # a short one
])
def test_an_issuer_that_is_not_a_whole_key_id_or_fingerprint_is_refused(key, hashed, unhashed):
    """(Part J2's review, 7) The pinned key's own valid signature, its issuer cut short: refused."""
    with pytest.raises(pgp.SignatureError, match="malformed issuer"):
        pgp.verify(SUMS, key.sign(SUMS, hashed=hashed, unhashed=unhashed), key.block(), key.fingerprint)


def test_a_critical_subpacket_it_does_not_understand_is_refused(key):
    whole = subpacket(33, b"\x04" + bytes.fromhex(key.fingerprint))
    expiry_critical = bytes([5, 3 | 0x80]) + (60).to_bytes(4, "big")         # signature expiry, marked critical
    with pytest.raises(pgp.SignatureError, match="critical subpacket"):
        pgp.verify(SUMS, key.sign(SUMS, hashed=CREATED + whole + expiry_critical), key.block(), key.fingerprint)
    created_critical = bytes([5, 2 | 0x80]) + (1_700_000_100).to_bytes(4, "big")   # one it understands: passes
    assert pgp.verify(SUMS, key.sign(SUMS, hashed=created_critical + whole), key.block(), key.fingerprint) == key.fingerprint
    unknown_plain = bytes([3, 101, 0, 0])                                   # not critical: ignored
    assert pgp.verify(SUMS, key.sign(SUMS, hashed=CREATED + whole + unknown_plain), key.block(), key.fingerprint)


def test_an_oversized_key_packet_is_a_signature_error():
    big = bytes([0xC6, 0xFF]) + (70000).to_bytes(4, "big") + b"\x04" + b"\0" * 4 + b"\x01" + b"\x00\x08\x05" + b"\x00\x02\x03"
    big += b"\0" * (70000 - 12)
    with pytest.raises(pgp.SignatureError, match="too large"):
        pgp.primary_key(big)


LINE = "{} *ubuntu-{}-live-server-amd64.iso"


@pytest.mark.parametrize("names,version,ok", [
    (["26.04"], "26.04", 1),
    (["26.04.1"], "26.04", 1),                                   # a point release of it
    (["24.04.2"], "26.04", 0),                                   # an older release's list, validly signed as it is
    (["26.04.10"], "26.04.1", 0),
    (["26.04", "26.04.1"], "26.04", 2),                          # (Part J2's second review, D) the newest point release
    (["26.04.2", "26.04.1", "26.04"], "26.04", 1),               # wherever it is listed
    (["26.04.1", "26.04.10", "26.04.9"], "26.04", 2),            # by number, not by text
    (["26.04.1", "26.04.1-beta"], "26.04", 0),                   # two of the newest: which one is not guessed
    (["26.04.1", "26.04-old"], "26.04", 1),
    (["26.04.1", "24.04.3"], "26.04", 1),
    ([], "26.04", 0),
])
def test_the_iso_chosen_carries_the_releases_version(names, version, ok):
    """(Part J2's review, 4; its second review, D) The name must carry the settings' release version,
    and only the highest point release the list names is taken. `ok`: the line taken (0: none)."""
    sums = "\n".join(LINE.format(str(i) * 64, v) for i, v in enumerate(names, 1)) + "\nffff *other.iso\n"
    if ok:
        digest, name = pgp.release_iso(sums.encode(), "live-server-amd64.iso", version)
        assert digest == str(ok) * 64 and name == f"ubuntu-{names[ok - 1]}-live-server-amd64.iso"
    else:
        with pytest.raises(pgp.SignatureError):
            pgp.release_iso(sums.encode(), "live-server-amd64.iso", version)
    with pytest.raises(pgp.SignatureError):
        pgp.release_iso(b"\xff" + sums.encode(), "live-server-amd64.iso", version)


def test_the_release_version_comes_from_the_settings_release_address(made_up):
    _, c = made_up
    assert c.release == "https://releases.ubuntu.com/26.04" and c.release_version == "26.04"


def test_the_command(key, tmp_path, monkeypatch, capsys, made_up):
    (tmp_path / "SHA256SUMS").write_bytes(SUMS)
    (tmp_path / "SHA256SUMS.gpg").write_bytes(key.sign(SUMS))
    (tmp_path / "key.asc").write_bytes(key.block())
    from action_agent.__main__ import main

    monkeypatch.setattr(config, "UBUNTU_SIGNER_FINGERPRINT", key.fingerprint)
    args = ["check-sums", str(tmp_path / "SHA256SUMS"), str(tmp_path / "SHA256SUMS.gpg"), str(tmp_path / "key.asc")]
    assert main(args) == 0
    # The verified line, from the bytes it verified, is its last line: the build reads only that.
    assert capsys.readouterr().out.splitlines()[-1] == "ISO " + "0" * 64 + " ubuntu-26.04-live-server-amd64.iso"
    # An older release's list, validly signed: refused, no ISO line.
    older = SUMS.replace(b"26.04", b"24.04")
    (tmp_path / "SHA256SUMS").write_bytes(older)
    (tmp_path / "SHA256SUMS.gpg").write_bytes(key.sign(older))
    assert main(args) == 1
    said = capsys.readouterr().out
    assert "ISO " not in said and "for release 26.04" in said
    (tmp_path / "SHA256SUMS.gpg").write_bytes(key.sign(SUMS))
    (tmp_path / "SHA256SUMS").write_bytes(SUMS + b"extra\n")
    assert main(args) == 1
    # Run as the build runs it, with the real pin: a made-up key is not Ubuntu's.
    done = subprocess.run([sys.executable, "-m", "action_agent", *args], capture_output=True, text=True, timeout=60)
    assert done.returncode == 1 and "not the pinned" in done.stdout


def test_a_number_whose_bit_count_is_not_its_own_is_refused():
    """(R1) The signature's number with another bit count that reads the same bytes (one less, or one
    more): before, the same number was read and the signature accepted."""
    from action_agent import pgp

    key = Key()
    good = bytearray(key.sign(SUMS))
    body_at = 2 if good[1] < 192 else 3 if good[1] < 224 else 6         # new-format lengths
    hashed = int.from_bytes(good[body_at + 4:body_at + 6], "big")
    at = body_at + 6 + hashed
    at += 2 + int.from_bytes(good[at:at + 2], "big") + 2        # past the unhashed area and left16
    bits = int.from_bytes(good[at:at + 2], "big")
    good[at:at + 2] = (bits - 1 if bits % 8 != 1 else bits + 1).to_bytes(2, "big")
    with pytest.raises(pgp.SignatureError):
        pgp.verify(SUMS, bytes(good), key.block(), key.fingerprint)
