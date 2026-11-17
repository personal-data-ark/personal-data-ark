"""A console of its own for the night runner's signal tests (test_night.py, Windows): started by the
test with a console of its own and no window, it starts the night runner on that console, waits until
the fake docker's slow `up` has begun, then sends the console's Ctrl+C (to every process on it) or a
Ctrl+Break to the runner's process group, and says how the runner ended. It ignores both itself.

    python console_host.py <c|break> <fake docker log> <runner command...>"""

from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
import time

event, trigger, *command = sys.argv[1:]
for name in ("SIGINT", "SIGBREAK"):
    signal.signal(getattr(signal, name), signal.SIG_IGN)
flags = subprocess.CREATE_NEW_PROCESS_GROUP if event == "break" else 0
if event == "c":
    # Ctrl+C on again for this process and those it starts (a process started in a new process group,
    # as this one may have been, inherits it switched off).
    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
proc = subprocess.Popen(command, creationflags=flags)
deadline = time.monotonic() + 120
while time.monotonic() < deadline:
    if os.path.exists(trigger) and '"up-started"' in open(trigger, encoding="utf-8").read():
        break
    time.sleep(0.2)
else:
    print("host: the up never started", flush=True)
time.sleep(1.0)
os.kill(proc.pid if event == "break" else 0, signal.CTRL_BREAK_EVENT if event == "break" else signal.CTRL_C_EVENT)
try:
    code = proc.wait(timeout=180)
except subprocess.TimeoutExpired:
    code = "still running"
print(f"host: the runner ended: {code}", flush=True)
