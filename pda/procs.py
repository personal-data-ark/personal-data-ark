"""The night's processes (DR-60; pda/nightstack.py, shared by the red team and model quality): its
docker commands, each with everything it starts, ended without a process id that may since have been
reused; the watchdog started apart from the runner's console; a process's identity (its id and its
start time) for the watchdog's lock file.

On Windows a docker command is created suspended, put in a job object of its own (kill on close) and
only then let run, so everything it starts is in that job and nothing else is: ending it ends the job
(TerminateJobObject), never `taskkill /T` by a process id (which also ends any process whose recorded
parent id is that number: a reused id ends a stranger). The watchdog is given its own handle on each
job (DuplicateHandle into its process), so it ends the same job whatever became of the id. Elsewhere a
command leads its own session; it is ended by its process group after checking its start time is still
the one recorded (Linux; without /proc the group is ended as before).

Standard library only (ctypes)."""

from __future__ import annotations

import os
import signal
import subprocess

WINDOWS = os.name == "nt"

if WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")
    CREATE_SUSPENDED = 0x00000004
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    DETACHED_PROCESS = 0x00000008
    CREATE_NO_WINDOW = 0x08000000
    CREATE_BREAKAWAY_FROM_JOB = 0x01000000
    SYNCHRONIZE, PROCESS_TERMINATE, PROCESS_QUERY_LIMITED, PROCESS_DUP_HANDLE = 0x00100000, 0x0001, 0x1000, 0x0040
    DUPLICATE_SAME_ACCESS = 0x2
    KILL_ON_JOB_CLOSE = 0x2000
    WAIT_TIMEOUT = 0x102

    class _IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]

    class _BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [("Basic", _BasicLimits), ("Io", _IoCounters), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    class _Accounting(ctypes.Structure):
        _fields_ = [("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
                    ("ThisPeriodTotalUserTime", ctypes.c_int64), ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                    ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                    ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]

    def _proto(lib, name, res, *args):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = res, list(args)
        return fn

    H, D, B = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL
    _CreateJobObject = _proto(_k32, "CreateJobObjectW", H, ctypes.c_void_p, wintypes.LPCWSTR)
    _SetInformationJobObject = _proto(_k32, "SetInformationJobObject", B, H, ctypes.c_int, ctypes.c_void_p, D)
    _QueryInformationJobObject = _proto(_k32, "QueryInformationJobObject", B, H, ctypes.c_int, ctypes.c_void_p, D,
                                        ctypes.POINTER(D))
    _AssignProcessToJobObject = _proto(_k32, "AssignProcessToJobObject", B, H, H)
    _TerminateJobObject = _proto(_k32, "TerminateJobObject", B, H, wintypes.UINT)
    _CloseHandle = _proto(_k32, "CloseHandle", B, H)
    _GetCurrentProcess = _proto(_k32, "GetCurrentProcess", H)
    _DuplicateHandle = _proto(_k32, "DuplicateHandle", B, H, H, H, ctypes.POINTER(H), D, B, D)
    _OpenProcess = _proto(_k32, "OpenProcess", H, D, B, D)
    _GetProcessTimes = _proto(_k32, "GetProcessTimes", B, H, *[ctypes.POINTER(wintypes.FILETIME)] * 4)
    _WaitForSingleObject = _proto(_k32, "WaitForSingleObject", D, H, D)
    _GetConsoleProcessList = _proto(_k32, "GetConsoleProcessList", D, ctypes.POINTER(D), D)
    _NtResumeProcess = _proto(_ntdll, "NtResumeProcess", ctypes.c_long, H)


def _start_time_posix(pid: int) -> str | None:
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def identity(pid: int) -> str | None:
    """The process's start time while it runs (None when no such process): with its id, it names one
    process, not whichever later takes the same number."""
    if WINDOWS:
        handle = _OpenProcess(PROCESS_QUERY_LIMITED | SYNCHRONIZE, False, pid)
        if not handle:
            return None
        try:
            if _WaitForSingleObject(handle, 0) != WAIT_TIMEOUT:
                return None                                   # it has ended (a handle kept it known)
            times = [wintypes.FILETIME() for _ in range(4)]
            if not _GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
                return None
            return str((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime)
        finally:
            _CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        pass
    return _start_time_posix(pid) or "alive"


def has_console() -> bool:
    """Whether this process is attached to a console (the watchdog is not: it says so in its log)."""
    if not WINDOWS:
        try:
            with open("/dev/tty"):
                return True
        except OSError:
            return False
    buf = (wintypes.DWORD * 4)()
    return _GetConsoleProcessList(buf, 4) != 0


class Tree:
    """A docker command this process started and everything it starts."""

    def __init__(self, proc: subprocess.Popen, job: int | None = None, start: str | None = None):
        self.proc, self.job, self.start = proc, job, start

    def active(self) -> int | None:
        """How many processes are still in the job (Windows), for the tests; None elsewhere."""
        if not (WINDOWS and self.job):
            return None
        info = _Accounting()
        if not _QueryInformationJobObject(self.job, 1, ctypes.byref(info), ctypes.sizeof(info), None):
            return None
        return info.ActiveProcesses

    def end(self) -> None:
        if WINDOWS:
            if self.job:
                _TerminateJobObject(self.job, 1)
            else:
                try:
                    self.proc.kill()                          # no job: the command alone, by its handle
                except OSError:
                    pass
            return
        end_group(self.proc.pid, self.start)

    def close(self) -> None:
        """Let go of the job (kill on close: what is still in it ends)."""
        if WINDOWS and self.job:
            _CloseHandle(self.job)
            self.job = None

    def share(self, other: "Process | None") -> str:
        """The words that tell the watchdog (`other`, its interpreter's process) how to end this tree: on
        Windows a handle on the job duplicated into the watchdog ("job HANDLE PID"), elsewhere "child
        PID START"."""
        if WINDOWS:
            if not self.job or other is None or not other.handle:
                return ""
            target = wintypes.HANDLE()
            if not _DuplicateHandle(_GetCurrentProcess(), self.job, other.handle, ctypes.byref(target),
                                    0, False, DUPLICATE_SAME_ACCESS):
                return ""
            return f"job {target.value} {self.proc.pid}"
        return f"child {self.proc.pid} {self.start or '-'}"


class Process:
    """A process known by a handle opened while it is known to run (Windows): its id may be reused
    later, the handle still names it. Elsewhere its id and start time."""

    def __init__(self, pid: int):
        self.pid, self.handle, self.start = pid, None, None
        if WINDOWS:
            self.handle = _OpenProcess(PROCESS_DUP_HANDLE | SYNCHRONIZE | PROCESS_QUERY_LIMITED, False, pid) or None
        else:
            self.start = _start_time_posix(pid)

    def running(self) -> bool:
        if WINDOWS:
            return bool(self.handle) and _WaitForSingleObject(self.handle, 0) == WAIT_TIMEOUT
        return identity(self.pid) is not None and (self.start is None or _start_time_posix(self.pid) == self.start)

    def close(self) -> None:
        if WINDOWS and self.handle:
            _CloseHandle(self.handle)
            self.handle = None


def end_group(pid: int, start: str | None) -> None:
    """POSIX: end a command's process group, unless the id now names another process."""
    if start and start != "-" and _start_time_posix(pid) not in (None, start):
        return
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass


def end_shared(words: list[str]) -> None:
    """The watchdog's side of `Tree.share`: end the job by the handle it was given, or the group."""
    try:
        if words[0] == "job" and WINDOWS:
            _TerminateJobObject(int(words[1]), 1)
        elif words[0] == "child" and not WINDOWS:
            end_group(int(words[1]), words[2] if len(words) > 2 else None)
    except (ValueError, IndexError, OSError):
        pass


def release_shared(words: list[str]) -> None:
    if words and words[0] == "job" and WINDOWS:
        try:
            _CloseHandle(int(words[1]))
        except (ValueError, IndexError, OSError):
            pass


def popen(command: list[str], **kwargs) -> Tree:
    """Start a docker command as a tree this process can end (see the module's text)."""
    if not WINDOWS:
        proc = subprocess.Popen(command, start_new_session=True, **kwargs)
        return Tree(proc, start=_start_time_posix(proc.pid))
    proc = subprocess.Popen(command, creationflags=CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
                            **kwargs)
    job = _CreateJobObject(None, None)
    if job:
        limits = _ExtendedLimits()
        limits.Basic.LimitFlags = KILL_ON_JOB_CLOSE
        if not (_SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
                and _AssignProcessToJobObject(job, int(proc._handle))):
            _CloseHandle(job)
            job = None
    if _NtResumeProcess(int(proc._handle)) != 0:
        tree = Tree(proc, job)
        tree.end()
        tree.close()
        raise OSError(f"could not let {command[0]} run")
    return Tree(proc, job)


def windowless(python: str) -> str:
    """The interpreter for a process with no console: on Windows the `pythonw.exe` beside `python` (a
    detached `python.exe` that is a virtual environment's launcher starts the real interpreter as a
    console program, which Windows gives a console of its own); elsewhere `python` itself."""
    if WINDOWS:
        quiet = os.path.join(os.path.dirname(python), "pythonw.exe")
        if os.path.exists(quiet):
            return quiet
    return python


def detached(command: list[str], log, **kwargs) -> subprocess.Popen:
    """Start the watchdog apart from this process's console and process group (so a Ctrl+C, a
    Ctrl+Break or the console's window closing does not reach it), outside this process's job where
    the job allows it, its output to `log`."""
    common = dict(stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, **kwargs)
    if not WINDOWS:
        return subprocess.Popen(command, start_new_session=True, **common)
    flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        return subprocess.Popen(command, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB, **common)
    except OSError:
        return subprocess.Popen(command, creationflags=flags, **common)     # the job allows no breakaway


def ignore_console_signals() -> None:
    """The watchdog: Ctrl+C, Ctrl+Break and a hang-up are not its end."""
    for name in ("SIGINT", "SIGBREAK", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, signal.SIG_IGN)
            except (OSError, ValueError, RuntimeError):
                pass


__all__ = ["Tree", "Process", "popen", "detached", "windowless", "identity", "has_console", "end_shared", "release_shared",
           "ignore_console_signals", "end_group"]
