"""Ubuntu's SHA256SUMS checked against its detached OpenPGP signature, in plain Python (DR-56).

The build fetches SHA256SUMS, SHA256SUMS.gpg and Ubuntu's CD image signing key, then asks
`python -m action_agent check-sums` before it trusts a single hash in the list. The key is taken
only when its version-4 fingerprint equals the one pinned in `config.UBUNTU_SIGNER_FINGERPRINT`, so where it
was fetched from does not matter. The check reads what RFC 4880 needs for this one case and nothing
more: a version-4 RSA primary key, version-4 signatures of a binary or text document, made by that
key itself, with SHA-256, SHA-384 or SHA-512, verified as RSASSA-PKCS1-v1_5. Anything else (a
signature by a subkey, a weak hash, another algorithm, a malformed packet, an issuer that is not a
whole key id or fingerprint, a critical subpacket it does not understand) is refused, never passed:
every refusal is a SignatureError.
Neither expiry nor revocation is read: the pin is the trust, and changing it is a reviewed edit.
"""

from __future__ import annotations

import base64
import hashlib
import re

HASHES = {8: ("sha256", bytes.fromhex("3031300d060960864801650304020105000420")),
          9: ("sha384", bytes.fromhex("3041300d060960864801650304020205000430")),
          10: ("sha512", bytes.fromhex("3051300d060960864801650304020305000440"))}
RSA = (1, 3)                   # RSA (encrypt or sign), RSA sign-only
TAG_SIGNATURE, TAG_PUBLIC_KEY = 2, 6
CREATED, ISSUER, ISSUER_FINGERPRINT = 2, 16, 33
UNDERSTOOD = {CREATED, ISSUER, ISSUER_FINGERPRINT}   # a critical subpacket of any other type refuses the signature
MOST = 4 * 1024 * 1024         # a key block or a signature file larger than this is refused unread


class SignatureError(ValueError):
    """The list is not shown to be signed by the pinned key; the words say why."""


def dearmor(data: bytes) -> bytes:
    """The binary packets of an ASCII-armoured block, or `data` itself when it is binary already."""
    if len(data) > MOST:
        raise SignatureError("too large to be a key or a signature")
    text = data.lstrip()
    if not text.startswith(b"-----BEGIN PGP "):
        return data
    lines = text.decode("ascii", "replace").splitlines()
    body: list[str] = []
    in_body = False
    for line in lines[1:]:
        line = line.strip()
        if line.startswith("-----END PGP "):
            break
        if not in_body:
            in_body = line == ""            # the armour headers end at the first blank line
            continue
        if line.startswith("="):            # the checksum line
            break
        body.append(line)
    try:
        return base64.b64decode("".join(body), validate=True)
    except ValueError as exc:
        raise SignatureError("the armour is not base64") from exc


def packets(data: bytes):
    """(tag, body) for each packet, old or new format; a short or partial-length packet is refused."""
    i = 0
    while i < len(data):
        head = data[i]
        if not head & 0x80:
            raise SignatureError("not an OpenPGP packet")
        if head & 0x40:                     # new format
            tag = head & 0x3F
            first = _byte(data, i + 1)
            if first < 192:
                size, i = first, i + 2
            elif first < 224:
                size, i = ((first - 192) << 8) + _byte(data, i + 2) + 192, i + 3
            elif first == 255:
                size, i = int.from_bytes(_slice(data, i + 2, 4), "big"), i + 6
            else:
                raise SignatureError("a partial-length packet")
        else:                               # old format
            tag, kind = (head >> 2) & 0x0F, head & 0x03
            if kind == 3:
                raise SignatureError("an indeterminate-length packet")
            width = (1, 2, 4)[kind]
            size, i = int.from_bytes(_slice(data, i + 1, width), "big"), i + 1 + width
        yield tag, _slice(data, i, size)
        i += size


def _byte(data: bytes, i: int) -> int:
    if i >= len(data):
        raise SignatureError("a packet is cut short")
    return data[i]


def _slice(data: bytes, i: int, n: int) -> bytes:
    if i + n > len(data):
        raise SignatureError("a packet is cut short")
    return data[i:i + n]


def _mpi(data: bytes, i: int) -> tuple[int, int]:
    """A multiprecision integer in its one written form (RFC 4880 3.2: the bit count is the number's
    own): a count that says otherwise is refused, so no unsigned byte of a signature can change and
    leave it whole (R1's property test found a bit count's low bit flipped and still accepted)."""
    bits = int.from_bytes(_slice(data, i, 2), "big")
    size = (bits + 7) // 8
    value = int.from_bytes(_slice(data, i + 2, size), "big")
    if value.bit_length() != bits:
        raise SignatureError("a number is not in its written form")
    return value, i + 2 + size


def primary_key(block: bytes) -> tuple[str, int, int]:
    """(fingerprint, n, e) of the block's first public key packet: a version-4 RSA key."""
    for tag, body in packets(dearmor(block)):
        if tag != TAG_PUBLIC_KEY:
            continue
        if not body or body[0] != 4:
            raise SignatureError("the key is not a version-4 key")
        if _byte(body, 5) not in RSA:
            raise SignatureError("the key is not an RSA key")
        if len(body) > 0xFFFF:              # the fingerprint hashes the size in two bytes
            raise SignatureError("the key packet is too large")
        n, i = _mpi(body, 6)
        e, _ = _mpi(body, i)
        fingerprint = hashlib.sha1(b"\x99" + len(body).to_bytes(2, "big") + body).hexdigest().upper()  # nosec B324  # an OpenPGP v4 fingerprint is SHA-1 by definition (RFC 4880, 12.2)
        return fingerprint, n, e
    raise SignatureError("no public key in the key file")


def _subpackets(data: bytes) -> list[tuple[int, bytes]]:
    out, i = [], 0
    while i < len(data):
        first = data[i]
        if first < 192:
            size, i = first, i + 1
        elif first < 255:
            size, i = ((first - 192) << 8) + _byte(data, i + 1) + 192, i + 2
        else:
            size, i = int.from_bytes(_slice(data, i + 1, 4), "big"), i + 5
        if size == 0:
            raise SignatureError("an empty subpacket")
        body = _slice(data, i, size)
        out.append((body[0], body[1:]))
        i += size
    return out


def _check_one(document: bytes, body: bytes, fingerprint: str, n: int, e: int) -> str | None:
    """None when this signature packet is the key's valid signature of `document`; else why not."""
    if not body or body[0] != 4:
        return "not a version-4 signature"
    kind, algorithm, hash_id = _byte(body, 1), _byte(body, 2), _byte(body, 3)
    if kind not in (0x00, 0x01):
        return "not a signature of a document"
    if algorithm not in RSA:
        return "not an RSA signature"
    if hash_id not in HASHES:
        return "a hash other than SHA-256, SHA-384 or SHA-512"
    hashed_size = int.from_bytes(_slice(body, 4, 2), "big")
    hashed = _slice(body, 6, hashed_size)
    i = 6 + hashed_size
    unhashed_size = int.from_bytes(_slice(body, i, 2), "big")
    unhashed = _slice(body, i + 2, unhashed_size)
    i += 2 + unhashed_size
    left16 = _slice(body, i, 2)
    signature, _ = _mpi(body, i + 2)
    issuers = set()
    for head, sub in _subpackets(hashed) + _subpackets(unhashed):
        sub_tag = head & 0x7F
        if head & 0x80 and sub_tag not in UNDERSTOOD:
            return "a critical subpacket this check does not understand"
        if sub_tag == ISSUER:
            if len(sub) != 8:               # a key id: 16 hex characters (an empty one would end every fingerprint)
                return "a malformed issuer"
            issuers.add(sub.hex().upper())
        elif sub_tag == ISSUER_FINGERPRINT and (not sub or sub[0] == 4):
            if len(sub) != 21:              # its version, then a version-4 fingerprint: 40 hex characters
                return "a malformed issuer"
            issuers.add(sub[1:].hex().upper())
    if not issuers or not all(fingerprint.endswith(x) for x in issuers):
        return "made by another key"
    if kind == 0x01:                        # canonical text: lines end CR LF
        document = b"\r\n".join(document.replace(b"\r\n", b"\n").split(b"\n"))
    name, prefix = HASHES[hash_id]
    portion = body[:6 + hashed_size]
    digest = hashlib.new(name, document + portion + b"\x04\xff" + len(portion).to_bytes(4, "big")).digest()
    if digest[:2] != left16:
        return "does not match the list"
    k = (n.bit_length() + 7) // 8
    if signature >= n:
        return "malformed"
    wanted = b"\x00\x01" + b"\xff" * (k - 3 - len(prefix) - len(digest)) + b"\x00" + prefix + digest
    if k < len(prefix) + len(digest) + 11 or pow(signature, e, n).to_bytes(k, "big") != wanted:
        return "does not match the list"
    return None


def verify(document: bytes, signature_file: bytes, key_block: bytes, pinned: str) -> str:
    """The fingerprint that signed `document`, when one of the signatures in `signature_file` is a
    valid signature of it by the key in `key_block` whose fingerprint is `pinned`; SignatureError
    otherwise."""
    pinned = pinned.replace(" ", "").upper()
    fingerprint, n, e = primary_key(key_block)
    if fingerprint != pinned:
        raise SignatureError(f"the key file holds the key {fingerprint}, not the pinned {pinned}")
    whys = []
    for tag, body in packets(dearmor(signature_file)):
        if tag != TAG_SIGNATURE:
            continue
        why = _check_one(document, body, fingerprint, n, e)
        if why is None:
            return fingerprint
        whys.append(why)
    if not whys:
        raise SignatureError("no signature in the signature file")
    raise SignatureError("no signature by the pinned key holds: " + "; ".join(sorted(set(whys))))


def release_iso(document: bytes, match: str, version: str) -> tuple[str, str]:
    """(SHA-256, file name) of the ISO the verified SHA256SUMS lists for this release: a name that
    ends with `match`, carries the release's version (ubuntu-26.04-..., or a point release of it,
    ubuntu-26.04.1-...) and holds only plain characters. Of those, only the highest point release the
    list names is taken (Part J2's second review, D): an older point release listed beside it never
    is. A list of an older release, validly signed as it is, names none; none, or more than one ISO
    of that highest point release, is refused (SignatureError, nothing downloaded)."""
    try:
        text = document.decode("ascii")
    except UnicodeDecodeError as exc:
        raise SignatureError("SHA256SUMS is not plain text") from exc
    pattern = re.compile(r"^([0-9a-f]{64}) \*?([A-Za-z0-9._-]+" + re.escape(match) + r")\s*$")
    named = re.compile(r"^ubuntu-" + re.escape(version) + r"(?:\.(\d{1,3}))?-")
    found: dict[int, dict[str, str]] = {}
    for line in text.splitlines():
        m = pattern.match(line)
        point = named.match(m.group(2)) if m else None
        if point:
            found.setdefault(int(point.group(1) or 0), {})[m.group(2)] = m.group(1)
    if not found:
        raise SignatureError(f"SHA256SUMS lists nothing ending {match} for release {version}")
    highest = found[max(found)]
    if len(highest) != 1:
        raise SignatureError(f"SHA256SUMS lists {len(highest)} ISOs ending {match} for release {version}'s "
                             f"newest point release, not one")
    ((name, digest),) = highest.items()
    return digest, name
