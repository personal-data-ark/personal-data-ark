"""The unattended boot copy (DR-50): on a small made-up ISO 9660 image, the menu's first linux line
gets `autoinstall` at the same length, md5sum.txt follows, nothing else moves, and an ISO this
script does not know is refused with nothing written."""

from __future__ import annotations

import hashlib
import struct

import pytest

from action_agent import bootiso

S = bootiso.SECTOR
MENU = (b"set timeout=30\n\nloadfont unicode\n\nmenuentry \"Try or Install Ubuntu Server\" {\n"
        b"    set gfxpayload=keep\n    linux  /casper/vmlinuz  ---\n    initrd  /casper/initrd\n}\n"
        b"menuentry \"Ubuntu Server with the HWE kernel\" {\n    set gfxpayload=keep\n"
        b"    linux  /casper/hwe-vmlinuz  ---\n    initrd  /casper/hwe-initrd\n}\n")
TABBED = (b"menuentry \"Try  or Install\" {\n\tset gfxpayload=keep\n\tlinux\t/casper/vmlinuz  ---\n"
          b"\tinitrd\t/casper/initrd\n}\nmenuentry \"Other\" {\n\tlinux\t/casper/hwe-vmlinuz  ---\n"
          b"\tinitrd\t\t\t\t\t/casper/hwe-initrd  \n}\n")
DECOY = b"menuentry \"not the menu\" {\n\tlinux\t/casper/vmlinuz\n}\n"


def record(name: bytes, lba: int, size: int, is_dir: bool) -> bytes:
    body = bytearray(33 + len(name) + (1 if len(name) % 2 == 0 else 0))
    body[0] = len(body)
    struct.pack_into("<I", body, 2, lba)
    struct.pack_into(">I", body, 6, lba)
    struct.pack_into("<I", body, 10, size)
    struct.pack_into(">I", body, 14, size)
    body[25] = 2 if is_dir else 0
    body[32] = len(name)
    body[33:33 + len(name)] = name
    return bytes(body)


def directory(lba: int, entries: list[bytes]) -> bytes:
    data = record(b"\x00", lba, S, True) + record(b"\x01", lba, S, True) + b"".join(entries)
    return data.ljust(S, b"\x00")


def make_iso(path, menu: bytes = MENU, sums_hash: str | None = None) -> bytes:
    sums = (hashlib.md5(menu).hexdigest() if sums_hash is None else sums_hash).encode() + b"  ./boot/grub/grub.cfg\n" \
        + b"0" * 32 + b"  ./casper/vmlinuz\n"
    image = bytearray(30 * S)
    pvd = bytearray(S)
    pvd[0], pvd[1:6], pvd[6] = 1, b"CD001", 1
    pvd[156:190] = record(b"\x00", 18, S, True)
    image[16 * S:17 * S] = pvd
    image[17 * S:17 * S + 7] = b"\xffCD001\x01"
    image[18 * S:19 * S] = directory(18, [record(b"BOOT", 19, S, True), record(b"EFI", 23, S, True),
                                          record(b"MD5SUM.TXT;1", 22, len(sums), False)])
    image[19 * S:20 * S] = directory(19, [record(b"GRUB", 20, S, True)])
    image[20 * S:21 * S] = directory(20, [record(b"GRUB.CFG;1", 21, len(menu), False)])
    image[21 * S:21 * S + len(menu)] = menu
    image[22 * S:22 * S + len(sums)] = sums
    image[23 * S:24 * S] = directory(23, [record(b"GRUB.CFG;1", 24, len(DECOY), False)])   # another grub.cfg
    image[24 * S:24 * S + len(DECOY)] = DECOY
    path.write_bytes(bytes(image))
    return bytes(image)


def test_the_menu_says_autoinstall_at_the_same_length():
    new = bootiso.patch_menu(MENU)
    assert len(new) == len(MENU)
    assert b"linux  /casper/vmlinuz autoinstall  ---" in new
    assert new.count(b"autoinstall") == 1                     # the first entry alone
    assert b"/casper/hwe-vmlinuz  ---" in new


def test_with_tabs_doubled_blanks_give_the_rest_and_quotes_are_kept():
    new = bootiso.patch_menu(TABBED)
    assert len(new) == len(TABBED)
    assert b"/casper/vmlinuz autoinstall" in new and b'"Try  or Install"' in new


def test_the_copy_changes_the_menu_and_its_md5_alone(tmp_path):
    source, target = tmp_path / "ubuntu.iso", tmp_path / "copy.iso"
    before = make_iso(source)
    old, new = bootiso.make(source, target)
    after = target.read_bytes()
    assert source.read_bytes() == before                      # the original is untouched
    assert len(after) == len(before)
    menu = after[21 * S:21 * S + len(MENU)]
    assert b"autoinstall" in menu and hashlib.md5(menu).hexdigest() == new and hashlib.md5(MENU).hexdigest() == old
    assert after[22 * S:22 * S + 32].decode() == new
    assert after[24 * S:24 * S + len(DECOY)] == DECOY         # found by its path, not by its name
    changed = {i // S for i in range(len(before)) if before[i] != after[i]}
    assert changed == {21, 22}
    assert not (tmp_path / "copy.iso.partial").exists()


@pytest.mark.parametrize("menu,sums,why", [
    (b"menuentry \"x\" {\n\tlinux\t/boot/other\n}\n", None, "no `linux /casper/vmlinuz`"),
    (b"linux /casper/vmlinuz ---\n", None, "too few blanks"),
    (MENU.replace(b"  ---", b" autoinstall ---"), None, "autoinstall already"),
    (MENU, "f" * 32, "md5sum.txt has no single line"),
])
def test_an_iso_it_does_not_know_is_refused_and_nothing_written(tmp_path, menu, sums, why):
    source, target = tmp_path / "ubuntu.iso", tmp_path / "copy.iso"
    make_iso(source, menu, sums)
    with pytest.raises(bootiso.IsoError, match=why):
        bootiso.make(source, target)
    assert not target.exists() and not (tmp_path / "copy.iso.partial").exists()


def test_not_an_iso_is_refused(tmp_path):
    source = tmp_path / "not.iso"
    source.write_bytes(b"\x00" * 40 * S)
    with pytest.raises(bootiso.IsoError, match="primary volume descriptor"):
        bootiso.make(source, tmp_path / "copy.iso")
