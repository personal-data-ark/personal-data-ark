"""The gateway: the one part that answers callers, under their contracts and levels.

Modules (stage E): `rules` (callers, contracts and levels in the store), `placeholders` (a
session's stand-ins for people and places), `scrub` (the people directory, contact details and
credentials found in record text), `periods`, `records` (the read path over mail, calendar and
errands), `layouts` (summary, basics and full, laid out by code), `words` (the fixed words and the
footer), `core` (the tools: `get_details`, and `ask` and `get_answer` until stages F and G), `api`
(the internal API and its local listener), `stdio` (the local MCP entry). See gateway/README.md.
"""

DOMAINS = ("mail", "calendar", "errands")
LEVELS = ("summary", "basics", "full")
TOOLS = ("ask", "get_details", "get_answer")


def rank(level: str) -> int:
    """summary < basics < full."""
    return LEVELS.index(level)
