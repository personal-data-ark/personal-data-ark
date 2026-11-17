"""A copy of the Ubuntu Server ISO that installs with nobody at the keyboard (stage J, DR-50).

The installer asks "Continue with autoinstall?" unless its kernel line says `autoinstall`, and
nobody types at a VM's console here (the build is unattended). So, in a COPY of the ISO checked
against the release's SHA256SUMS, the boot menu's first `linux /casper/vmlinuz` line gets
`autoinstall`, and the file keeps its exact length so nothing else in the ISO moves: the bytes the
word takes are given back by dropping blanks grub ignores (lines' leading blanks first, then doubled
blanks between words, never inside quotes). The
ISO's own checksum list (md5sum.txt) is given the menu's new MD5 (same length), so the installer's
media check still passes.

The files are found by walking the ISO 9660 directory tree from its primary volume descriptor
(sector 16), not by searching bytes. The copy is written under a temporary name and renamed only
when whole, so a run cut short never leaves a copy a later build would boot.

    python -m action_agent boot-iso <ubuntu.iso> <copy.iso>
"""

from __future__ import annotations

import hashlib
import mmap
import re
import shutil
import struct
from pathlib import Path

SECTOR = 2048
WORD = b" autoinstall"
GRUB_PATH = ("BOOT", "GRUB", "GRUB.CFG")
SUMS_PATH = ("MD5SUM.TXT",)
_LINUX = re.compile(rb"^([ \t]*linux[ \t]+/casper/vmlinuz)(?=[ \t\n])", re.MULTILINE)


class IsoError(ValueError):
    """An ISO this script does not know how to change; nothing was written."""


def _records(m, lba: int, size: int):
    """(name, lba, size, is_dir) of each record in the directory at that extent."""
    pos, end = lba * SECTOR, lba * SECTOR + size
    while pos < end:
        length = m[pos]
        if length == 0:                       # records never cross a sector: go to the next one
            pos = (pos // SECTOR + 1) * SECTOR
            continue
        rec = bytes(m[pos:pos + length])
        if len(rec) < 34:
            raise IsoError("a directory record is cut short")
        extent, data = struct.unpack_from("<I", rec, 2)[0], struct.unpack_from("<I", rec, 10)[0]
        name_len = rec[32]
        name = rec[33:33 + name_len]
        yield name, extent, data, bool(rec[25] & 2)
        pos += length


def find(m, path: tuple[str, ...]) -> tuple[int, int]:
    """(byte offset, size) of the file at that path (upper-case ISO 9660 names, `;1` ignored)."""
    if bytes(m[16 * SECTOR + 1:16 * SECTOR + 6]) != b"CD001" or m[16 * SECTOR] != 1:
        raise IsoError("no ISO 9660 primary volume descriptor at sector 16")
    root = bytes(m[16 * SECTOR + 156:16 * SECTOR + 190])
    lba, size = struct.unpack_from("<I", root, 2)[0], struct.unpack_from("<I", root, 10)[0]
    for i, part in enumerate(path):
        last = i == len(path) - 1
        for name, extent, data, is_dir in _records(m, lba, size):
            plain = name.split(b";")[0].rstrip(b".").decode("ascii", "replace").upper()
            if plain == part and is_dir != last:
                lba, size = extent, data
                break
        else:
            raise IsoError(f"no {'/'.join(path)} in the ISO")
    return lba * SECTOR, size


def patch_menu(cfg: bytes) -> bytes:
    """The menu with `autoinstall` on its first linux line, at the same length."""
    if WORD.strip() in cfg:
        raise IsoError("the menu says autoinstall already")
    found = _LINUX.search(cfg)
    if not found:
        raise IsoError("the boot menu has no `linux /casper/vmlinuz` line")
    new = cfg[:found.end()] + WORD + cfg[found.end():]
    owed = len(WORD)
    lines = new.split(b"\n")
    for i, line in enumerate(lines):
        if owed == 0:
            break
        blank = len(line) - len(line.lstrip(b" \t"))
        take = min(blank, owed)
        if take:
            lines[i] = line[take:]
            owed -= take
    for i, line in enumerate(lines):              # then runs of blanks inside a line, outside quotes
        if owed == 0:
            break
        out, quoted, j = bytearray(), False, 0
        while j < len(line):
            ch = line[j:j + 1]
            if ch == b'"':
                quoted = not quoted
            if not quoted and owed and ch in (b" ", b"\t") and line[j + 1:j + 2] in (b" ", b"\t"):
                owed -= 1                          # drop this blank: the next one still separates
                j += 1
                continue
            out += ch
            j += 1
        lines[i] = bytes(out)
    if owed:
        raise IsoError("the boot menu has too few blanks to spare to keep its length")
    out = b"\n".join(lines)
    assert len(out) == len(cfg)
    return out


def patch(m) -> tuple[str, str]:
    """In a writable buffer holding the ISO: the menu patched and md5sum.txt given its new MD5."""
    at, size = find(m, GRUB_PATH)
    cfg = bytes(m[at:at + size])
    new = patch_menu(cfg)
    old_md5 = hashlib.md5(cfg, usedforsecurity=False).hexdigest().encode()   # the ISO's own md5sum.txt format
    new_md5 = hashlib.md5(new, usedforsecurity=False).hexdigest().encode()
    sums_at, sums_size = find(m, SUMS_PATH)
    sums = bytes(m[sums_at:sums_at + sums_size])
    line = old_md5 + b"  ./boot/grub/grub.cfg"
    if sums.count(line) != 1:
        raise IsoError("md5sum.txt has no single line for ./boot/grub/grub.cfg with its present MD5")
    m[at:at + size] = new
    m[sums_at:sums_at + sums_size] = sums.replace(line, new_md5 + b"  ./boot/grub/grub.cfg")
    return old_md5.decode(), new_md5.decode()


def make(source: Path, target: Path) -> tuple[str, str]:
    part = target.with_name(target.name + ".partial")
    shutil.copyfile(source, part)
    try:
        with part.open("r+b") as f, mmap.mmap(f.fileno(), 0) as m:
            found = patch(m)
            m.flush()
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    part.replace(target)
    return found
