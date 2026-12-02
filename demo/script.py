"""The caller's script of the demo's scenarios S1, S2, S3 and S5 (docs/scenarios.md), as data (docs/designs/install.md,
section 8.3; the installer's Part 5.2, DR-210).

Two runners walk it, each its own way, and nothing else is shared between them:
- `python -m demo.walkthrough` (stage L), the tests' runner in `ark-test` alone: it makes each call, drives the
  user's side through the page's API from a stand-in sidecar, and asserts each step (its `Steps.check`, its own
  page controls and its own words);
- `python -m demo.narrate STEP` (the installer's mock AI) against the installer's `ark-demo` alone: it makes the same
  calls, prints each request and the gateway's answer as returned, and where the script has the user act it names
  the page and the control and waits for the change to show in the gateway's next answer, never acting itself.

demo/tests/test_narrate.py holds that both make the same tool calls in the same order for each scenario (INS-18).

Each scenario is a sequence of steps: a `Call` (the tool, its fixed arguments, whether it carries the purpose, the
call whose ticket it collects, and what its answer must show) or an `Act` (what the user's side changes on the page
between two calls, and what the next answer shows once it is done). A runner adds only what is its own: the
walk-through the conformance fixture's `period`; the mock AI nothing (the gateway's default, the made-up life's
week). Standard library alone; no word here is a made-up record's.
"""

from __future__ import annotations

from dataclasses import dataclass

PURPOSE = "the demo's walk-through"
S1_QUESTION = "Who have I not replied to this week, and what's on my calendar Thursday?"
ERRAND = "Pick up dry cleaning"


@dataclass(frozen=True)
class Call:
    id: str                            # "s1.beyond"
    tool: str                          # "ask", "get_details", "get_answer"
    fixed: tuple = ()                  # (name, value) pairs of its arguments, in order
    purposed: bool = True              # it carries PURPOSE (get_answer takes none)
    ticket_of: str | None = None       # the call whose answer's ticket it collects
    shows: str = ""                    # what its answer must show, in words

    def arguments(self, tickets: dict[str, str | None]) -> dict:
        """Its arguments: the fixed ones, the purpose, and the ticket of the call it names."""
        out = dict(self.fixed)
        if self.purposed:
            out["purpose"] = PURPOSE
        if self.ticket_of:
            out["ticket"] = tickets.get(self.ticket_of)
        return out


@dataclass(frozen=True)
class Act:
    id: str                            # "s1.card"
    page: str                          # a key of web/app/src/lib/pages.js PAGES
    control: str                       # the control, in the page's words
    changes: str                       # what the user's side changes
    seen: str | None = None            # what the next answer shows once it is done: a key of SEEN, or None


# What the next call's answer shows once an Act is done (what the mock AI waits for, never asking the page).
SEEN = {
    "released": "the ticket says released",
    "level": "the answer's level is another than before",
    "connector-off": "the call is refused with connector-off",
    "answered": "the call is answered again",
}

SCENARIOS: dict[str, tuple] = {
    "S1": (
        Call("s1.ask", "ask", (("question", S1_QUESTION),),
             shows="a worded answer through the gateway, with no name or contact of the made-up life"),
        Call("s1.beyond", "get_details", (("domain", "mail"), ("level", "full")),
             shows="a detail beyond the contract: placeholders and a ticket"),
        Call("s1.waiting", "get_answer", purposed=False, ticket_of="s1.beyond", shows="the ticket says waiting"),
        Act("s1.card", "approvals", "Send once", "the ticket's card is answered with Send once", seen="released"),
        Call("s1.released", "get_answer", purposed=False, ticket_of="s1.beyond",
             shows="released: the detail, once"),
        Call("s1.collected", "get_answer", purposed=False, ticket_of="s1.beyond",
             shows="collected: the detail is not given twice"),
    ),
    "S2": (
        Call("s2.before", "get_details", (("domain", "mail"),), shows="mail at the caller's level"),
        Act("s2.level", "domains", "Email's level for the caller", "Email's level for the caller is changed",
            seen="level"),
        Call("s2.after", "get_details", (("domain", "mail"),), shows="mail at the new level, from the next call"),
    ),
    "S3": (
        Act("s3.errands", "errands", "Add an errand, and an errand's tick",
            f"“{ERRAND}” is added for Friday and another errand is ticked off"),
        Call("s3.plate", "get_details", (("domain", "errands"),), shows="counts, never the errands' text"),
    ),
    "S5": (
        Act("s5.off", "domains", "Outside access", "Outside access is turned off", seen="connector-off"),
        Call("s5.refused", "get_details", (("domain", "calendar"),), shows="refused in fixed words: connector-off"),
        Act("s5.on", "domains", "Outside access", "Outside access is turned on again", seen="answered"),
        Call("s5.answered", "get_details", (("domain", "calendar"),), shows="answered again"),
    ),
}

BY_ID = {step.id: step for steps in SCENARIOS.values() for step in steps}


def scenario_of(step_id: str) -> str:
    return next(name for name, steps in SCENARIOS.items() if any(s.id == step_id for s in steps))


def calls(scenario: str) -> list[Call]:
    """The scenario's calls, in order."""
    return [s for s in SCENARIOS[scenario] if isinstance(s, Call)]
