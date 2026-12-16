"""The gateway: the one part that answers callers, under their contracts and levels.

Modules (stage E): `rules` (callers, contracts and levels in the store), `placeholders` (a
session's stand-ins for people and places), `scrub` (the people directory, contact details and
credentials found in record text), `periods`, `records` (the read path over mail, calendar and
errands), `layouts` (summary, basics and full, laid out by code), `words` (the fixed words and the
footer), `core` (the tools: `get_details`, and `ask` and `get_answer` until stages F and G), `api`
(the internal API and its local listener), `stdio` (the local MCP entry). See gateway/README.md.
"""

DOMAINS = ("mail", "calendar", "errands")
# A contract's levels, lowest first. At `none` the caller gets nothing of the domain: a read is refused
# (`no-access`) before any record is read (PDA-62, DR-391). A new caller starts there (PDA-11).
LEVELS = ("none", "summary", "basics", "full")
# The levels a read gives, and so the levels a caller may ask for (`get_details`' `level`): none gives nothing.
READ_LEVELS = LEVELS[1:]
TOOLS = ("ask", "get_details", "get_answer")


def rank(level: str) -> int:
    """none < summary < basics < full."""
    return LEVELS.index(level)
