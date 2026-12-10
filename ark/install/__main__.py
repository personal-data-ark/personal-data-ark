"""`python -m ark.install`: the installer's command line, `pda.install`'s own (pda/install/__main__.py), run as it
is, under the name every user and agent types (docs/designs/ark-rename.md, section 4; DR-362)."""

from __future__ import annotations

import sys

# The first command a new user types: an older Python says so in one line, not in a traceback from deep inside.
if sys.version_info < (3, 10):
    sys.exit(f"ark.install: Python 3.10 or newer is needed (this is {sys.version.split()[0]}): install it from "
             "python.org, then run this again with it (on Windows: py -m ark.install)")

from pda.install.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
