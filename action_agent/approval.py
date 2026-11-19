"""The page's approval key, from this machine's side (stage K's fix round, DR-68).

The user's Do it once on an action card is signed by the page's server (web/approvals.py), with an
Ed25519 key it made at its first start on a volume of its own, which the gateway's container never
mounts. The door and the VM's agent check that signature before anything runs, so the gateway, the act
link and this host side carry an approval but cannot make one.

The door needs the key's public half, and so does the VM's seed. This module fetches it from the
page's container the way the controller reaches the page (DR-55: `docker exec <the page's container>
python -m web approval-key`, the container found by its compose labels and never one in development
mode) and pins it the first time in PAGE_KEY_FILE (`secrets/page-approval.pub`, gitignored, this
machine's user's). After that the pinned key is the one trusted: a page that shows another key (its
volume made anew, or a page that is not the user's) is reported at the host side's start and on each
act link, and its signatures are refused, until the user compares the fingerprints and deletes the
pinned file. Whoever can write that file, or reach Docker on this machine, can change the key: this
machine's user and its administrators. The file is written locked (this machine's user, SYSTEM and the
Administrators alone, inheriting nothing) and is trusted only while neither it nor the secrets folder
may be changed by any other account (action_agent/secret_files.py; `python -m action_agent
secure-secrets` locks a folder made before: Part K's second fix round, M2). A key that is not a point,
or a point of small order, is never trusted (L1). A pinned file that is there but cannot be read, or
holds no key that may be trusted, is never pinned over: every action is refused until the user looks
and deletes it (round 1 review, crypto-auth L1: fail closed, as the door's record does).
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable

from action_agent import secret_files

REPO = Path(__file__).resolve().parent.parent
PAGE_KEY_FILE = REPO / "secrets" / "page-approval.pub"
_PUBLIC = re.compile(r"^[0-9a-f]{64}$")


def fingerprint(public_hex: str) -> str:
    """The key's fingerprint as the page and the host side show it: SHA-256 of its 32 bytes, the
    first 32 hex digits in groups of four (the same function as web/approvals.py's)."""
    digest = hashlib.sha256(bytes.fromhex(public_hex)).hexdigest()[:32]
    return " ".join(digest[i:i + 4] for i in range(0, 32, 4))


_ACT = []


def weak(public_hex: str) -> bool:
    """Whether a key is one never to trust: not a point, or a point of small order (the VM's own check)."""
    if not _ACT:
        from action_agent import door

        _ACT.append(door.act_module())
    return _ACT[0].weak_key(bytes.fromhex(public_hex))


def read_pinned(path: Path = PAGE_KEY_FILE) -> str | None:
    """The pinned public key (64 hex digits), or None (none pinned, not a key, or a weak key).
    secret_files.Unsafe when the file or the secrets folder may be changed by another account."""
    try:
        text = (secret_files.read(Path(path)) or "")[:200].strip()
    except (OSError, UnicodeError):
        return None
    return text if _PUBLIC.fullmatch(text) and not weak(text) else None


def pinned_bytes(path: Path = PAGE_KEY_FILE) -> bytes | None:
    """The pinned key for the door, read at each action; None when there is none or it is not trusted
    (said on this process's log: the door then refuses every action, `no-approval-key`)."""
    try:
        found = read_pinned(path)
    except secret_files.Unsafe as exc:
        sys.stderr.write(f"door: the pinned page key is not trusted: {exc}\n")
        return None
    return bytes.fromhex(found) if found else None


def page_key(project: str, run=subprocess.run, find: Callable | None = None) -> str | None:
    """The public key the page's server shows now, or None (no page container, or no key yet)."""
    if find is None:
        from action_agent import controller

        find = controller.page_container
    container = find(project)
    if container is None:
        return None
    done = run(["docker", "exec", container, "python", "-m", "web", "approval-key"],
               capture_output=True, text=True, timeout=60)
    found = (done.stdout or "").strip()
    return found if done.returncode == 0 and _PUBLIC.fullmatch(found) else None


def pin(shown: str | None, path: Path = PAGE_KEY_FILE, may_pin: bool = True) -> tuple[str, str | None]:
    """Pin the page's key the first time: (what happened, the key now trusted). What happened is
    `pinned` (first time), `same`, `differs` (the pinned one stays trusted), `none` (no key yet),
    `broken` (a pinned file is there that cannot be read or holds no key to trust: nothing is trusted,
    nothing pinned over it), or `gone` (no file, and `may_pin` false: a key this run had pinned vanished
    while it ran; never pinned again in silence, DR-134)."""
    path = Path(path)
    pinned = read_pinned(path)
    if pinned is None and (path.exists() or path.is_symlink()):
        return "broken", None                           # never re-pinned: the user looks first
    if shown is not None and (not _PUBLIC.fullmatch(shown) or weak(shown)):
        shown = None                                    # a page that shows a weak key shows none
    if pinned is None and not may_pin:
        return "gone", None
    if pinned is None and shown is not None:
        secret_files.write(Path(path), shown + "\n")
        return "pinned", shown
    if pinned is None:
        return "none", None
    if shown is None or shown == pinned:
        return "same", pinned
    return "differs", pinned


def words(what: str, trusted: str | None, shown: str | None = None) -> str:
    """The host side's line about the key."""
    if what == "broken":
        where = PAGE_KEY_FILE.relative_to(REPO).as_posix()
        return (f"page approval key: NOT TRUSTED, every action is refused: {where} is there but cannot be read or "
                f"holds no key to trust. Compare the fingerprint on the page (its log, or an action card), delete "
                f"{where} and start the host side again with --anew (it pins the page's key afresh, said loudly); then "
                f"rebuild the VM")
    if what == "gone":
        where = PAGE_KEY_FILE.relative_to(REPO).as_posix()
        return (f"page approval key: NOT TRUSTED, every action is refused: {where} was pinned and is gone while the "
                f"host side ran; it is never pinned again in silence. Compare the fingerprint on the page (its log, "
                f"or an action card), then stop the host side and start it again with --anew (DR-134)")
    if trusted is None:
        return ("page approval key: none yet (the page's server has not started, or its container was not "
                "found): every action is refused until the host side has it")
    line = f"page approval key: fingerprint {fingerprint(trusted)} (compare it with the one on an action card)"
    if what == "pinned":
        line += f"; pinned in {PAGE_KEY_FILE.relative_to(REPO).as_posix()}"
    if what == "differs" and shown:
        line += (f"; THE PAGE NOW SHOWS ANOTHER KEY ({fingerprint(shown)}): its approvals are refused. If you made "
                 f"the page's volume anew, compare the fingerprint on the page, delete "
                 f"{PAGE_KEY_FILE.relative_to(REPO).as_posix()} and start the host side again with --anew; then "
                 f"rebuild the VM")
    return line


def refresh(project: str, path: Path = PAGE_KEY_FILE, fetch: Callable | None = None, may_pin: bool = True) -> str:
    """Fetch the page's key, pin it if none is pinned and `may_pin`, and say so (the act link calls this before
    each link, with `may_pin` false once this run has had a key pinned: DR-134)."""
    try:
        shown = (fetch or page_key)(project)
    except (OSError, subprocess.SubprocessError):
        shown = None                                    # Docker not there, or the page slow: the pinned key stands
    try:
        what, trusted = pin(shown, path, may_pin)
    except secret_files.Unsafe as exc:
        return f"page approval key: NOT TRUSTED, every action is refused: {exc}"
    return words(what, trusted, shown)
