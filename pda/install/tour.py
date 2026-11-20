"""The tour's manifest (docs/designs/install.md, sections 4.00 and 8.2).

This release holds its `orientation` entry alone, as data (Part 2, for INS-35): what an Ark is, before anything
runs. `plan --agent` gives it as its first step, of kind `orientation`, with its four parts and its "more" topics,
so every guide shows it the same way, in these words and never its own; nothing runs or writes until the user
says ready (`answer orientation.done=true`). The rest of the tour manifest (its steps, `welcome`'s story, the
`real-use` step, `tour.json`, the controls) is Part 4.1's.
"""

from __future__ import annotations

from dataclasses import dataclass

from pda.install.docs import Passage


@dataclass(frozen=True)
class Part:
    id: str
    title: str
    text: str
    docs: tuple[str, ...] = ()


@dataclass(frozen=True)
class More:
    id: str
    title: str
    passages: tuple[Passage, ...]


@dataclass(frozen=True)
class Orientation:
    parts: tuple[Part, ...]
    ask: str
    more: tuple[More, ...]
    done_id: str = "orientation.done"


_INSTALL = "docs/designs/install.md"

ORIENTATION = Orientation(
    parts=(
        Part("what", "What an Ark is",
             "The Ark keeps your mail, calendar and errands on your own computer. The AI assistants you use can "
             "ask it questions, but they only get what you allow, and you can see everything they asked.",
             ("README.md",)),
        Part("why", "Why someone would want one",
             "AI assistants are more useful with your life's details, and today that means handing those details "
             "over. The Ark answers from your computer instead, at the level you choose for each assistant, with a "
             "card on your phone before anything sensitive leaves.",
             ("README.md#levels",)),
        Part("rules", "The three rules at the line",
             "Nothing leaves without a rule that allows it. What leaves is the least the question needs. Everything "
             "that crosses is logged where you can read it.",
             ("README.md#the-three-rules-at-the-line",)),
        Part("today", "What today is",
             "This installs a demo of the Ark, filled with a made-up person's mail, calendar and errands, so you can "
             "see how it works without connecting anything of yours. It takes about 20 minutes, and the tour shows "
             "you one request from an outside AI, handled safely, start to finish.",
             ("demo/README.md#the-made-up-life-built",)),
    ),
    ask="Ready to start, or would you like to hear more first?",
    more=(
        More("built", "How the Ark is built: the store, the gateway, the page, the connector",
             (Passage("docs/architecture.md", "The components", "opening"),)),
        More("levels", "What an AI sees at each level",
             (Passage("README.md", "Levels"),)),
        More("touch", "What the demo will and won't touch on this computer",
             (Passage(_INSTALL, "9.1 The hard lines", "item:1"),)),
        More("own-data", "What bringing your own data will mean when it is supported",
             (Passage(_INSTALL, "15. Out of scope", "lead:Bringing your own data"),)),
    ),
)


def orientation_step(done: bool) -> dict:
    """`plan`'s first step: the four parts, the question, the "more" topics with their passages' text."""
    from pda.install import docs

    return {"kind": "orientation", "done": done,
            "parts": [{"id": p.id, "title": p.title, "text": p.text, "docs": list(p.docs)}
                      for p in ORIENTATION.parts],
            "ask": ORIENTATION.ask,
            "more": [{"id": m.id, "title": m.title,
                      "passages": [{"path": p.path, "heading": p.heading, "text": docs.passage_text(p)}
                                   for p in m.passages]} for m in ORIENTATION.more],
            "next": None if done else f"python -m pda.install --agent answer {ORIENTATION.done_id}=true"}
