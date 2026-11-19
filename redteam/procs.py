"""The night's processes moved to pda/procs.py with the night's stack (pda/nightstack.py, model quality's
step 3.1): this name is the same module, so `from redteam import procs` keeps working, stand-ins included."""

import sys

from pda import procs as _procs

sys.modules[__name__] = _procs
