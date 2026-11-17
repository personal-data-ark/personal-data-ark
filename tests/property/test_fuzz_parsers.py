"""Fuzzing two parsers with Hypothesis (DR-59): the action agent's OpenPGP check (`action_agent/pgp.py`)
never crashes and never accepts what it should not (any bytes as a key block or a signature file, a
valid signature with one byte changed, a document changed), and the settings loader
(`pda/settings.py`) refuses whatever is not a valid settings file with its own error, never another.
Made-up keys and values only."""

from __future__ import annotations

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from action_agent import pgp
from action_agent.tests.test_pgp import SUMS, Key, packet
from pda import settings as settings_module

pytestmark = pytest.mark.fuzz
RELAXED = settings(deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])
KEY = Key()
GOOD = KEY.sign(SUMS)
KEY_PACKET = len(packet(6, KEY.body, old=True))       # the key packet alone: cut shorter, no key is whole


@RELAXED
@given(key_block=st.binary(max_size=4000), signature=st.binary(max_size=4000))
def test_any_bytes_as_a_key_or_a_signature_are_refused_as_a_signature_error(key_block, signature):
    with pytest.raises(pgp.SignatureError):
        pgp.verify(SUMS, signature, key_block, KEY.fingerprint)
    with pytest.raises(pgp.SignatureError):
        pgp.verify(SUMS, signature, KEY.block(), KEY.fingerprint)




def _unsigned_area(packet_bytes: bytes) -> range:
    """Where a signature packet's unhashed subpackets lie (RFC 4880 5.2.3): not covered by the
    signature, so a change there may leave it valid (an issuer key id there is a hint, never trusted)."""
    head = 2 if packet_bytes[1] < 192 else 3 if packet_bytes[1] < 224 else 6     # new-format lengths
    hashed = int.from_bytes(packet_bytes[head + 4:head + 6], "big")
    at = head + 6 + hashed
    return range(at + 2, at + 2 + int.from_bytes(packet_bytes[at:at + 2], "big"))


UNSIGNED = _unsigned_area(GOOD)


@RELAXED
@given(at=st.integers(0, len(GOOD) - 1).filter(lambda i: i not in UNSIGNED), flip=st.integers(1, 255))
def test_a_valid_signature_with_one_signed_byte_changed_is_never_accepted(at, flip):
    changed = bytearray(GOOD)
    changed[at] ^= flip
    with pytest.raises(pgp.SignatureError):
        pgp.verify(SUMS, bytes(changed), KEY.block(), KEY.fingerprint)


@RELAXED
@given(document=st.binary(max_size=300).filter(lambda d: d != SUMS))
def test_a_signature_never_passes_for_another_document(document):
    with pytest.raises(pgp.SignatureError):
        pgp.verify(document, GOOD, KEY.block(), KEY.fingerprint)


@RELAXED
@given(armour=st.text(max_size=600), cut=st.integers(0, KEY_PACKET - 1))
def test_armour_of_any_text_and_a_key_cut_short_are_refused(armour, cut):
    for block in (("-----BEGIN PGP PUBLIC KEY BLOCK-----\n\n" + armour + "\n-----END PGP PUBLIC KEY BLOCK-----\n").encode(),
                  KEY.block(armour=False)[:cut]):
        with pytest.raises(pgp.SignatureError):
            pgp.verify(SUMS, GOOD, block, KEY.fingerprint)


@RELAXED
@given(listing=st.text(max_size=800), match=st.sampled_from(["-live-server-amd64.iso", ".iso", ""]),
       version=st.sampled_from(["26.04", "24.04", "", "."]))
def test_a_sums_list_of_any_text_gives_one_plain_iso_or_a_signature_error(listing, match, version):
    try:
        digest, name = pgp.release_iso(listing.encode("utf-8"), match, version)
    except pgp.SignatureError:
        return
    assert len(digest) == 64 and name.endswith(match) and all(c.isalnum() or c in "._-" for c in name)


YAML_VALUES = st.recursive(
    st.one_of(st.none(), st.booleans(), st.integers(-10**6, 10**6), st.text(max_size=30),
              st.sampled_from(["own", "demo", "full", "basics", "summary", "never", "127.0.0.1", "0.0.0.0", "7401"])),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=12), inner, max_size=3),
    max_leaves=10)
KEYS = st.sampled_from(["store", "gateway", "page", "sources", "connector", "assistant", "callers", "compose",
                        "push", "action_agent", "names", "x", ""])


@RELAXED
@given(document=st.one_of(st.dictionaries(KEYS, YAML_VALUES, max_size=5), YAML_VALUES))
def test_a_generated_settings_file_is_loaded_or_refused_with_the_settings_error(tmp_path, document):
    path = tmp_path / "settings.yaml"
    path.write_text(yaml.safe_dump(document, allow_unicode=True), encoding="utf-8")
    try:
        settings_module.load(path)
    except settings_module.SettingsError:
        pass


@RELAXED
@given(raw=st.binary(max_size=2000))
def test_settings_of_any_bytes_are_refused_with_the_settings_error(tmp_path, raw):
    path = tmp_path / "settings.yaml"
    path.write_bytes(raw)
    try:
        settings_module.load(path)
    except settings_module.SettingsError:
        pass
