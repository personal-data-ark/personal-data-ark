"""The host side's secrets, kept where no other account of this machine can change them (Part K's
second fix round, M2). The module is here, in pda/, so the push sender's `python -m push keys` writes
the VAPID private key through it too (round 1 review, crypto-auth M1): the push image carries pda/ and
push/ alone; `action_agent.secret_files` is this same module.

The host side keeps three things in the checkout's `secrets/` folder (gitignored): the page's pinned
approval key (`page-approval.pub`: whoever replaces it can approve actions), the door's token
(`door.token`: whoever reads it can ask the door) and the door's record of the cards it passed on
(`door-handed.txt`: whoever empties it can replay one). A checkout at a drive's root (C:\\<folder>)
inherits that root's permissions, where every signed-in account (Authenticated Users) may modify
what is made in it, so those files would be anyone's to plant or read.

So the host side:

- writes each of them locked: the file's access list is this machine's user, SYSTEM and the
  Administrators alone, inheriting nothing (POSIX: mode 0600, the folder 0700), made in a folder
  locked the same way;
- before it trusts a pinned key, a token or the record it reads, checks that neither the file nor
  the secrets folder is owned by, or may be changed by, any other account (the rule of the VM
  scripts' Assert-ArkFolder, here in Python: an allow entry with a right to write, append, delete,
  change the permissions or take ownership, for any account but those three, or an owner not among
  them; a link in place of the file or folder), and refuses with words that name the command that
  fixes it otherwise;
- offers that command, run once by the user, unelevated (the user owns these files):
  `python -m action_agent secure-secrets` locks the folder and every file in it and prints what it
  changed; `--check` only reports. A pinned key it finds made before the lock (not locked) it moves
  aside rather than trusting: the host side pins the page's key afresh at its next start, as it writes a
  new token at each start (Part K's third fix round, L-d);
- refuses a folder whose inheritable entries would let another account change the files made in it
  (inherit-only ones too), and makes each file with its locked access list from the start (Windows: the
  security descriptor given to CreateFile; POSIX: mode 0600 at the open), so no file is ever, even for
  a moment, readable or changeable by another account (L-d).

Windows: the Win32 security API through ctypes (no package, no icacls). Nothing here ever reads a
secret's contents but `read`, which its callers use for the files above.

The same folder holds the containers' secrets (the mail passwords, the calendars' addresses, the two
Tailscale auth keys, the VAPID keys), each bind-mounted by its name into the one service that reads it.
Docker Desktop (Windows) presents a bind mount readable to the container whatever the file's access list,
so there they are locked like the rest. On Linux's Docker Engine a bind mount keeps the host's owner and
mode, and the readers run as uid 10001 (push, page, sources-real) or as root with every capability
dropped (the two Tailscale sidecars), neither of which may read a file 0600 to the host's user (round 2
of the whole-system review, infrastructure M1; DR-90). So on POSIX a container's secret is given the
group 10001 (`READER_GID`) and mode 0640, and each service that mounts one joins that group
(`group_add: ["10001"]` in its compose file); the host side's own files (`HOST_ONLY`) stay 0600. Never a
secret readable by others; the group is not used when this machine gives it to any account but you.
`secure-secrets` also locks `settings.yaml` and `deploy/.env`, which hold the store's passwords
(crypto-auth L1).
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SECRETS = REPO / "secrets"
FIX = "python -m action_agent secure-secrets"
# The rights that let an account change a file or folder, or its permissions (common.ps1's WriteRights):
# write data / add file, append / add folder, write extended attributes, delete a child, write attributes,
# delete, change the permissions, take ownership, generic write, generic all.
WRITE_RIGHTS = 0x500D0156
TRUSTED_WELL_KNOWN = ("S-1-5-18", "S-1-5-32-544")    # SYSTEM, the Administrators
OWNER_RIGHTS = "S-1-3-4"
INHERIT_ONLY = 0x08
OBJECT_INHERIT, CONTAINER_INHERIT = 0x01, 0x02
CREATOR_OWNER = "S-1-3-0"                             # in an inheritable entry: whoever makes the file
PINNED_NAME = "page-approval.pub"                     # moved aside by secure-secrets when made before the lock
_ALLOW_TYPES = (0x0, 0x9)                             # ACCESS_ALLOWED_ACE, ACCESS_ALLOWED_CALLBACK_ACE
WINDOWS = os.name == "nt"
# The host side's own files, never a container's (0600 on POSIX): every other file of the secrets folder is a
# container's secret, given the readers' group on POSIX (DR-90). The installer's file of the user's own values
# (pda.install.engine.PERSONAL_FILE, DR-290) is the host side's too.
HOST_ONLY = (PINNED_NAME, "door.token", "door-handed.txt", "install-personal.yaml")
READER_GID = 10001          # the images' account (uid 10001); the services that mount a secret join this group
# What secure-secrets locks beside the folder (crypto-auth L1): the files that hold the store's passwords.
ALSO = (REPO / "settings.yaml", REPO / "deploy" / ".env")


class Unsafe(Exception):
    """A secret, or the secrets folder, that another account could change (the words say which, and
    the command that fixes it)."""


# --- Windows: the security API through ctypes ----------------------------------------------------------

if WINDOWS:
    import ctypes
    from ctypes import wintypes

    _advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _SE_FILE_OBJECT = 1
    _OWNER = 0x1
    _DACL = 0x4
    _PROTECTED_DACL = 0x80000000
    _SE_DACL_PROTECTED = 0x1000

    _advapi.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD,
                                              ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                                              ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                                              ctypes.POINTER(ctypes.c_void_p)]
    _advapi.GetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi.SetNamedSecurityInfoW.argtypes = [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p,
                                              ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    _advapi.SetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    _advapi.GetAce.restype = wintypes.BOOL
    _advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    _advapi.ConvertSidToStringSidW.restype = wintypes.BOOL
    _advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    _advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    _advapi.GetSecurityDescriptorDacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL),
                                                  ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL)]
    _advapi.GetSecurityDescriptorDacl.restype = wintypes.BOOL
    _advapi.GetSecurityDescriptorControl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.WORD),
                                                     ctypes.POINTER(wintypes.DWORD)]
    _advapi.GetSecurityDescriptorControl.restype = wintypes.BOOL
    _advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    _advapi.OpenProcessToken.restype = wintypes.BOOL
    _advapi.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                            ctypes.POINTER(wintypes.DWORD)]
    _advapi.GetTokenInformation.restype = wintypes.BOOL
    _advapi.LookupAccountSidW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, wintypes.LPWSTR,
                                          ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR,
                                          ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(ctypes.c_int)]
    _advapi.LookupAccountSidW.restype = wintypes.BOOL
    _kernel.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel.LocalFree.restype = ctypes.c_void_p

    class _SecurityAttributes(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("descriptor", ctypes.c_void_p), ("inherit", wintypes.BOOL)]

    _kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                    ctypes.POINTER(_SecurityAttributes), wintypes.DWORD, wintypes.DWORD,
                                    wintypes.HANDLE]
    _kernel.CreateFileW.restype = wintypes.HANDLE
    _INVALID_HANDLE = wintypes.HANDLE(-1).value

    class _AclHeader(ctypes.Structure):
        _fields_ = [("revision", ctypes.c_ubyte), ("sbz1", ctypes.c_ubyte), ("size", wintypes.WORD),
                    ("count", wintypes.WORD), ("sbz2", wintypes.WORD)]

    class _AceHeader(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("size", wintypes.WORD),
                    ("mask", wintypes.DWORD)]

    def _sid_text(sid) -> str:
        out = wintypes.LPWSTR()
        if not _advapi.ConvertSidToStringSidW(sid, ctypes.byref(out)):
            raise OSError(ctypes.get_last_error(), "ConvertSidToStringSidW")
        try:
            return out.value
        finally:
            _kernel.LocalFree(out)

    def _account(sid) -> str:
        """An account's name for the words (DOMAIN\\name), or its SID string when it has none here."""
        name, domain = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
        n, d, use = wintypes.DWORD(256), wintypes.DWORD(256), ctypes.c_int()
        text = _sid_text(sid)
        if _advapi.LookupAccountSidW(None, sid, name, ctypes.byref(n), domain, ctypes.byref(d), ctypes.byref(use)):
            return f"{domain.value}\\{name.value} ({text})" if domain.value else f"{name.value} ({text})"
        return text

    def current_sid() -> str:
        """This process's user, as a SID string."""
        token = wintypes.HANDLE()
        if not _advapi.OpenProcessToken(_kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            raise OSError(ctypes.get_last_error(), "OpenProcessToken")
        try:
            size = wintypes.DWORD()
            _advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
            buf = ctypes.create_string_buffer(size.value)
            if not _advapi.GetTokenInformation(token, 1, buf, size, ctypes.byref(size)):
                raise OSError(ctypes.get_last_error(), "GetTokenInformation")
            return _sid_text(ctypes.c_void_p.from_buffer(buf).value)
        finally:
            _kernel.CloseHandle(token)

    def _untrusted(path: Path) -> tuple[list[str], bool]:
        """(each account but the trusted that owns `path` or may change it, or, for a folder, would be
        given a right to change what is made in it by an inheritable entry, as words; whether its access
        list inherits nothing)."""
        folder = path.is_dir()
        owner, dacl, sd = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
        err = _advapi.GetNamedSecurityInfoW(str(path), _SE_FILE_OBJECT, _OWNER | _DACL, ctypes.byref(owner), None,
                                            ctypes.byref(dacl), None, ctypes.byref(sd))
        if err:
            raise OSError(err, f"cannot read the permissions of {path}")
        try:
            trusted = (*TRUSTED_WELL_KNOWN, current_sid())
            out = []
            owner_sid = _sid_text(owner) if owner.value else ""
            if owner_sid not in trusted:
                out.append(f"the owner {_account(owner) if owner.value else 'none'}")
            control, revision = wintypes.WORD(), wintypes.DWORD()
            _advapi.GetSecurityDescriptorControl(sd, ctypes.byref(control), ctypes.byref(revision))
            if not dacl.value:
                return out + ["everyone (it has no access list at all)"], False
            header = _AclHeader.from_address(dacl.value)
            for i in range(header.count):
                ace = ctypes.c_void_p()
                if not _advapi.GetAce(dacl, i, ctypes.byref(ace)):
                    raise OSError(ctypes.get_last_error(), "GetAce")
                head = _AceHeader.from_address(ace.value)
                if head.type not in _ALLOW_TYPES or not head.mask & WRITE_RIGHTS:
                    continue
                here = not head.flags & INHERIT_ONLY
                handed_on = folder and bool(head.flags & (OBJECT_INHERIT | CONTAINER_INHERIT))
                if not (here or handed_on):
                    continue
                sid = ace.value + 8
                text = _sid_text(sid)
                if text == OWNER_RIGHTS:
                    text = owner_sid
                if text == CREATOR_OWNER and not here:
                    continue        # handed to whoever makes a file here, who must be able to already
                if text not in trusted:
                    out.append(f"{_account(sid)} may change it" if here else
                               f"{_account(sid)} would be able to change what is made in it (an inheritable entry)")
            return out, bool(control.value & _SE_DACL_PROTECTED)
        finally:
            _kernel.LocalFree(sd)

    def set_sddl(path: Path, sddl: str) -> None:
        """Set `path`'s access list from SDDL ("D:P(...)": inheriting nothing; "D:(...)": inheriting too)."""
        sd = ctypes.c_void_p()
        if not _advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(sd), None):
            raise OSError(ctypes.get_last_error(), "ConvertStringSecurityDescriptorToSecurityDescriptorW")
        try:
            present, defaulted, dacl = wintypes.BOOL(), wintypes.BOOL(), ctypes.c_void_p()
            if not _advapi.GetSecurityDescriptorDacl(sd, ctypes.byref(present), ctypes.byref(dacl),
                                                     ctypes.byref(defaulted)):
                raise OSError(ctypes.get_last_error(), "GetSecurityDescriptorDacl")
            info = _DACL | (_PROTECTED_DACL if sddl.startswith("D:P") else 0x20000000)   # protected / unprotected
            err = _advapi.SetNamedSecurityInfoW(str(path), _SE_FILE_OBJECT, info, None, None, dacl, None)
            if err:
                raise OSError(err, f"cannot set the permissions of {path}")
        finally:
            _kernel.LocalFree(sd)

    def _locked_sddl(folder: bool) -> str:
        flags = "OICI" if folder else ""
        return "D:P" + "".join(f"(A;{flags};FA;;;{sid})" for sid in ("SY", "BA", current_sid()))

    def _lock(path: Path, folder: bool) -> None:
        set_sddl(path, _locked_sddl(folder))

    def _create_locked(path: Path) -> int:
        """A new file (never one there), opened for writing, its access list locked from the start: a file
        descriptor."""
        import msvcrt

        sd = ctypes.c_void_p()
        if not _advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(_locked_sddl(False), 1, ctypes.byref(sd),
                                                                            None):
            raise OSError(ctypes.get_last_error(), "ConvertStringSecurityDescriptorToSecurityDescriptorW")
        try:
            attributes = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), sd, False)
            # GENERIC_WRITE, no sharing, CREATE_NEW, FILE_ATTRIBUTE_NORMAL
            handle = _kernel.CreateFileW(str(path), 0x40000000, 0, ctypes.byref(attributes), 1, 0x80, None)
            if handle is None or handle == _INVALID_HANDLE:
                raise OSError(ctypes.get_last_error(), f"cannot make {path}")
        finally:
            _kernel.LocalFree(sd)
        return msvcrt.open_osfhandle(handle, os.O_WRONLY)


# --- the rule, both systems ------------------------------------------------------------------------------

def _is_link(path: Path) -> bool:
    st = os.lstat(path)
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)   # a reparse point


def problems(path: Path) -> list[str]:
    """Why another account could change `path` (a file or folder that is there), as words; [] when none."""
    path = Path(path)
    if _is_link(path):
        return ["it is a link (a junction or symbolic link), not a plain file or folder"]
    if WINDOWS:
        return _untrusted(path)[0]
    st = os.lstat(path)
    out = []
    if st.st_uid not in (os.getuid(), 0):
        out.append(f"the owner is the account {st.st_uid}")
    if st.st_mode & 0o022:
        out.append(f"its group or others may change it (mode {stat.S_IMODE(st.st_mode):04o})")
    return out


def _say(path: Path, found: list[str]) -> str:
    return (f"{path} may be changed by an account other than you, SYSTEM and the Administrators "
            f"({'; '.join(found)}): it is not trusted. Run `{FIX}` once (it locks the secrets folder), then again")


def check(path: Path, folder: Path | None = None) -> None:
    """Unsafe unless `path` and its folder (the secrets folder) can be changed by no other account."""
    path = Path(path)
    for each in (Path(folder) if folder is not None else path.parent, path):
        if each.exists() or each.is_symlink():
            found = problems(each)
            if found:
                raise Unsafe(_say(each, found))


def for_a_container(name: str) -> bool:
    """Whether a file of the secrets folder (by its name) is a container's secret: every one but the host
    side's own, a file moved aside before the lock, one half written (`.new`) or a hidden one."""
    return not (name in HOST_ONLY or ".before-lock" in name or name.endswith(".new") or name.startswith("."))


def reader_group_problem(groups=None, accounts=None, me: str | None = None) -> str | None:
    """POSIX: why the readers' group may not be given a secret on this machine (an account but you is in
    it), or None (no such group here: only the containers carry it; or you alone are in it). `groups` and
    `accounts` stand in for the grp and pwd modules in the tests."""
    if groups is None or accounts is None:
        import grp
        import pwd

        groups, accounts = grp, pwd
    if me is None:
        me = accounts.getpwuid(os.getuid()).pw_name
    try:
        group = groups.getgrgid(READER_GID)
    except KeyError:
        return None
    others = sorted({m for m in group.gr_mem if m != me}
                    | {a.pw_name for a in accounts.getpwall() if a.pw_gid == READER_GID and a.pw_name != me})
    if others:
        return (f"the group {READER_GID} ({group.gr_name}) is this machine's accounts' too ({', '.join(others)}): "
                f"a secret given to it would be theirs to read")
    return None


def wanted_mode(gid: int, shared: bool, group_ok: bool = True) -> int:
    """POSIX: the mode a file should have: 0640 for a container's secret (`shared`) whose group is the
    readers' (and that group no other account's), 0600 for anything else. Never readable by others."""
    return 0o640 if shared and group_ok and gid == READER_GID else 0o600


def lock(path: Path, shared: bool = False) -> None:
    """Lock `path` (file or folder) to this machine's user, SYSTEM and the Administrators, inheriting nothing.
    POSIX: 0700 for a folder, 0600 for a file; `shared` (a container's secret): its group set to the readers'
    (`READER_GID`) where this account may and the group is no other account's, then 0640."""
    path = Path(path)
    if WINDOWS:
        _lock(path, path.is_dir())
    elif path.is_dir():
        os.chmod(path, 0o700)
    else:
        group_ok = not shared or reader_group_problem() is None
        if shared and group_ok and os.lstat(path).st_gid != READER_GID:
            try:
                os.chown(path, -1, READER_GID)          # allowed when you are in that group (or root)
            except OSError:
                pass                                    # left 0600: secure-secrets says what to do
        os.chmod(path, wanted_mode(os.lstat(path).st_gid, shared, group_ok))


def unreadable(path: Path) -> str | None:
    """POSIX: why a container's secret cannot be read by its container on Linux's Docker Engine (its group is
    not the readers', or the group may not read it), as words with the fix; None when it can (and always on
    Windows, where Docker Desktop presents it readable)."""
    if WINDOWS:
        return None
    st = os.lstat(path)
    if st.st_gid == READER_GID and st.st_mode & 0o040:
        return None
    return (f"on Linux's Docker Engine the container that mounts it cannot read it (group {st.st_gid}, mode "
            f"{stat.S_IMODE(st.st_mode):04o}; its readers are in the group {READER_GID}): once, `sudo groupadd -g "
            f"{READER_GID} pda-secrets && sudo usermod -aG pda-secrets $USER` (then sign in again), or `sudo chgrp "
            f"{READER_GID} {path.name}` in the secrets folder; then run `{FIX}` again. Never make it readable by "
            "others (deploy/README.md)")


def locked_folder(folder: Path) -> Path:
    """The secrets folder, made locked when it is not there; Unsafe when it is there and not locked."""
    folder = Path(folder)
    if not folder.exists() and not folder.is_symlink():
        folder.mkdir(parents=True)
        lock(folder)
    found = problems(folder)
    if found:
        raise Unsafe(_say(folder, found))
    return folder


def write(path: Path, text: str, own_folder: bool = True, encoding: str = "ascii", shared: bool | None = None) -> None:
    """Write a secret, locked, in a locked folder: a file beside it first (locked), then put in place.
    `own_folder=False` (deploy/.env, crypto-auth L1): the folder is the checkout's own, neither made nor
    checked; the file alone is written locked, over whatever was there. `shared`: whether it is a container's
    secret (POSIX: the readers' group, 0640); None decides by its name (`for_a_container`), False keeps it the host
    side's own (0600), as the mock AI's tokens (DR-216)."""
    path = Path(path)
    if own_folder:
        locked_folder(path.parent)
        if path.exists() or path.is_symlink():
            check(path)
    new = path.with_name(path.name + ".new")
    if new.exists() or new.is_symlink():
        new.unlink()
    fd = _create_locked(new) if WINDOWS else os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        lock(new, shared=(own_folder and for_a_container(path.name)) if shared is None else shared)
        os.replace(new, path)
    finally:
        # a write that failed after the file beside it was made never leaves the secret there (install-6 review,
        # L3; DR-233): once replaced, it is not there to remove
        if new.exists() or new.is_symlink():
            try:
                new.unlink()
            except OSError:
                pass


def read(path: Path) -> str | None:
    """A secret's text, or None when it is not there; Unsafe when it or its folder could be changed by
    another account (it is then not read at all)."""
    path = Path(path)
    if not (path.exists() or path.is_symlink()):
        return None
    check(path)
    return path.read_text(encoding="ascii")


def _loose(path: Path, shared: bool = False) -> str | None:
    """Why `path` is not locked although no other account may change it (Windows: its access list inherits
    from the folder above; POSIX: its group or others may read it, beyond the readers' group's read of a
    container's secret, `shared`), or None."""
    if WINDOWS:
        return None if _untrusted(path)[1] else "it inherits its permissions from the folder above"
    st = os.lstat(path)
    mode = stat.S_IMODE(st.st_mode)
    allowed = 0o700 if stat.S_ISDIR(st.st_mode) else wanted_mode(
        st.st_gid, shared, not shared or reader_group_problem() is None)
    return f"its group or others may read it (mode {mode:04o})" if mode & 0o077 & ~allowed else None


def secure(folder: Path = SECRETS, only_check: bool = False, also=()) -> tuple[list[str], bool]:
    """`secure-secrets`: lock the folder and each file in it, and each file of `also` that is there
    (settings.yaml and deploy/.env: crypto-auth L1), or, `only_check`, say which are not: (the lines to
    print, whether all is locked now)."""
    lines, ok = _secure_folder(Path(folder), only_check)
    for each in also:
        line, good = _secure_one(Path(each), only_check)
        if line:
            lines.append(line)
        ok = ok and good
    return lines, ok


def _shared(each: Path, folder: Path) -> bool:
    return each != folder and for_a_container(each.name)


def _secure_one(path: Path, only_check: bool) -> tuple[str | None, bool]:
    """One file outside the secrets folder that holds passwords (settings.yaml, deploy/.env): locked as a
    secret is (POSIX 0600), or said; (None, True) when it is not there."""
    if not (path.exists() or path.is_symlink()):
        return None, True
    if _is_link(path):
        return f"{path}: a link, not a file: left as it is (put the file itself there, then run this again)", False
    found, loose = problems(path), _loose(path)
    if not found and not loose:
        return f"{path}: locked already", True
    why = "; ".join(found) if found else loose
    if only_check:
        return (f"{path}: NOT LOCKED ({why})" if found else f"{path}: no other account may change it now, but {why}"), \
            not found
    try:
        lock(path)
    except OSError as exc:
        return f"{path}: could not be locked ({exc})", False
    left = problems(path)
    return (f"{path}: locked to you, SYSTEM and the Administrators (was: {why})" if not left else
            f"{path}: STILL NOT LOCKED ({'; '.join(left)})"), not left


def _secure_folder(folder: Path, only_check: bool) -> tuple[list[str], bool]:
    """The secrets folder and each file in it, as `secure` says."""
    lines, ok = [], True
    if not folder.exists():
        return [f"{folder}: not there yet (the host side makes it locked at its first start, in the release copy, "
                 "or in the checkout before the move)"], True
    if _is_link(folder):
        return [f"{folder}: a link, not a folder: move the link aside (rename it; what it points to is left as "
                "it is), then start the host side again, which makes a new locked folder"], False
    entries = [folder, *sorted(p for p in folder.iterdir())]
    before = {each: (problems(each), _loose(each, _shared(each, folder)))
              for each in entries if not _is_link(each) and (each == folder or not each.is_dir())}
    for each in entries:
        if _is_link(each):
            lines.append(f"{each}: a link, not a file: move it out of the secrets folder (never remove the folder)")
            ok = False
            continue
        if each.is_dir() and each != folder:
            lines.append(f"{each}: a folder inside the secrets folder: left as it is")
            continue
        found, inherits = before[each]
        note = unreadable(each) if _shared(each, folder) else None    # POSIX alone (DR-90)
        if not found and not inherits:
            if note and not only_check:                 # locked, but its container cannot read it: try again
                try:
                    lock(each, shared=True)
                except OSError:
                    pass
                note = unreadable(each)
                if not note:
                    lines.append(f"{each}: given the readers' group {READER_GID}, mode 0640 (its container reads it "
                                 "on Linux's Docker Engine)")
                    continue
            lines.append(f"{each}: locked already")
            if note:
                lines.append(f"{each}: {note}")
            continue
        why = "; ".join(found) if found else inherits
        if each.name == PINNED_NAME:
            # A key pinned before the lock may have been planted by another account: never trusted now; the
            # host side pins the page's key afresh at its next start (Part K's third fix round, L-d).
            aside = _aside(each)
            if only_check:
                lines.append(f"{each}: NOT LOCKED ({why}): made before the lock, it would be moved aside to "
                             f"{aside.name} and pinned afresh")
                ok = False
                continue
            os.replace(each, aside)
            try:
                lock(aside)                             # kept for the user to compare, locked like the rest
            except OSError:
                pass
            lines.append(f"{each}: made before the lock ({why}), so moved aside to {aside.name}: the host side pins the "
                         "page's key afresh at its next start; compare the fingerprint it prints with the page's log")
            continue
        if only_check:
            lines.append(f"{each}: NOT LOCKED ({why})" if found else
                         f"{each}: no other account may change it now, but {why}")
            if note:
                lines.append(f"{each}: {note}")
            ok = ok and not found
            continue
        try:
            lock(each, shared=_shared(each, folder))
        except OSError as exc:
            lines.append(f"{each}: could not be locked ({exc}); {_advice(each, folder)}")
            ok = False
            continue
        left = problems(each)
        lines.append(f"{each}: locked to you, SYSTEM and the Administrators (was: {why})" if not left else
                     f"{each}: STILL NOT LOCKED ({'; '.join(left)}): {_advice(each, folder)}")
        note = unreadable(each) if _shared(each, folder) and not left else None
        if note:
            lines.append(f"{each}: {note}")
        ok = ok and not left
    return lines, ok


def _advice(each: Path, folder: Path) -> str:
    """What to do about a file or the folder secure-secrets could not lock (if another account owns it):
    move it aside, never remove the secrets folder (the other services' keys are in it)."""
    if each == folder:
        return ("if another account owns it, rename the folder aside (never remove the folder: the other services' keys "
                "are in it), make a new one with the host side's first start, and move your files back into it")
    return "if another account owns it, move it out of the secrets folder (never remove the folder) and make it again"


def _aside(path: Path) -> Path:
    """Where a file made before the lock is moved: `<name>.before-lock`, `-2`, ... (never over another)."""
    aside, n = path.with_name(path.name + ".before-lock"), 1
    while aside.exists() or aside.is_symlink():
        n += 1
        aside = path.with_name(f"{path.name}.before-lock-{n}")
    return aside


def main(folder: Path = SECRETS, only_check: bool = False, also=()) -> int:
    lines, ok = secure(folder, only_check, also)
    for line in lines:
        print(f"secure-secrets: {line}")
    if only_check and not ok:
        print(f"secure-secrets: run `{FIX}` to lock them")
    return 0 if ok else 1


if __name__ == "__main__":   # pragma: no cover
    sys.exit(main(only_check="--check" in sys.argv, also=ALSO))
