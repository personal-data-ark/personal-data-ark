"""`python -m ark.install`: the installer's command line, `pda.install`'s own (pda/install/__main__.py), run as it
is, under the name every user and agent types (docs/designs/ark-rename.md, section 4; DR-362)."""

from __future__ import annotations

import sys

from pda.install.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
