"""The host side's locked secrets: the module itself is pda/secret_files.py, where the push sender's
`python -m push keys` uses it too (its image carries pda/ and push/, never action_agent/; round 1
review, crypto-auth M1). This name is the same module object, so `action_agent.secret_files` and
`pda.secret_files` are one (a test that changes one changes the other)."""

import sys

from pda import secret_files as _shared

sys.modules[__name__] = _shared
