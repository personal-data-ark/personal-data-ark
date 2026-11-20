"""The repository's documents as the installer quotes them (docs/designs/install.md, section 8.1): a
Markdown file's headings, slugged as GitHub slugs them, and a passage of one section, chosen by a fixed
rule, never by search. Standard library alone, so `plan` and `explain` work before any `.venv` exists.

A passage's `part`:
    whole           the section, from its heading to the next heading of the same level or higher
    opening         the section's own text, before its first sub-heading (heading None: the file's, under
                    its title)
    first-paragraph the first paragraph, list or table of the section's own text
    last-paragraph  its last
    item:N          the Nth item of the section's numbered list, with its continuation lines
    lead:TEXT       the bullet or paragraph that starts with **TEXT**
    with:TEXT       every paragraph, list or table of the section holding TEXT
    row:TEXT        every line of the section holding TEXT (a table's row)
    headings        the file's own level-2 headings (heading None), or the section's top sub-headings
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_NUMBERED = re.compile(r"^\d+\.\s")
_BULLET = re.compile(r"^[-*]\s")


@dataclass(frozen=True)
class Passage:
    path: str                  # relative to the repository's root, with / ("docs/connector.md")
    heading: str | None        # the heading's text as written (without the #s), or None: the whole file
    part: str = "whole"


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    slug: str
    line: int                  # its index in the file's lines


def slug(text: str) -> str:
    """GitHub's anchor for a heading: lower case, markup and punctuation dropped (letters, digits, spaces,
    hyphens and underscores kept), each space a hyphen."""
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    out = []
    for ch in text.strip().lower():
        if ch in " -_" or unicodedata.category(ch)[0] in "LN":
            out.append("-" if ch == " " else ch)
    return "".join(out)


def lines_of(path: str) -> list[str]:
    return (REPO / path).read_text(encoding="utf-8").splitlines()


def headings(lines: list[str]) -> list[Heading]:
    """Every heading outside fenced code, with GitHub's slug (a repeated slug gains a counter)."""
    found, seen, fenced = [], {}, False
    for i, line in enumerate(lines):
        if _FENCE.match(line):
            fenced = not fenced
            continue
        match = None if fenced else _HEADING.match(line)
        if match:
            base = slug(match.group(2))
            count = seen.get(base, 0)
            seen[base] = count + 1
            found.append(Heading(len(match.group(1)), match.group(2), f"{base}-{count}" if count else base, i))
    return found


def anchor_exists(ref: str) -> bool:
    """`path` or `path#slug`: the file exists and, with a slug, has that heading."""
    path, _, anchor = ref.partition("#")
    if not (REPO / path).is_file():
        return False
    return not anchor or any(h.slug == anchor for h in headings(lines_of(path)))


def _section(lines: list[str], heading: str | None) -> tuple[int, int, list[Heading]]:
    """The section's first and past-last line (its heading's own line left out) and its sub-headings. None:
    the whole file under its title (the first level-1 heading, if any)."""
    found = headings(lines)
    if heading is None:
        title = next((h for h in found if h.level == 1), None)
        start = title.line + 1 if title else 0
        return start, len(lines), [h for h in found if h.line >= start]
    match = [h for h in found if h.text == heading]
    if len(match) != 1:
        raise LookupError(f"{heading!r}: {'no such heading' if not match else 'more than one heading so named'}")
    head = match[0]
    end = next((h.line for h in found if h.line > head.line and h.level <= head.level), len(lines))
    return head.line + 1, end, [h for h in found if head.line < h.line < end]


def _blocks(lines: list[str]) -> list[list[str]]:
    """Paragraphs, lists, tables and fenced code: runs of lines between blank lines (a fence kept whole)."""
    blocks, current, fenced = [], [], False
    for line in lines:
        if _FENCE.match(line):
            fenced = not fenced
        if not line.strip() and not fenced:
            if current:
                blocks.append(current)
            current = []
        else:
            current.append(line)
    if current:
        blocks.append(current)
    return blocks


def _items(block: list[str], bullet: re.Pattern) -> list[list[str]]:
    items: list[list[str]] = []
    for line in block:
        if bullet.match(line):
            items.append([line])
        elif items and line.startswith((" ", "\t")):
            items[-1].append(line)
    return items


def passage_text(p: Passage) -> str:
    """The passage's text, as written in the file; LookupError when it cannot be found or is empty."""
    lines = lines_of(p.path)
    start, end, subs = _section(lines, p.heading)
    body = lines[start:end]
    own = lines[start:subs[0].line] if subs else body
    kind, _, arg = p.part.partition(":")
    if kind == "whole":
        text = "\n".join(body)
    elif kind == "opening":
        text = "\n".join(own)
    elif kind in ("first-paragraph", "last-paragraph"):
        blocks = _blocks(own)
        text = "\n".join(blocks[0 if kind == "first-paragraph" else -1]) if blocks else ""
    elif kind == "item":
        items = [item for block in _blocks(body) for item in _items(block, _NUMBERED)]
        n = int(arg)
        text = "\n".join(items[n - 1]) if 0 < n <= len(items) else ""
    elif kind == "lead":
        starts = (f"- **{arg}", f"* **{arg}", f"**{arg}")
        leads = [item for block in _blocks(body)
                 for item in (_items(block, _BULLET) or [block]) if item[0].startswith(starts)]
        text = "\n".join(leads[0]) if leads else ""
    elif kind == "with":
        text = "\n\n".join("\n".join(b) for b in _blocks(body) if any(arg in line for line in b))
    elif kind == "row":
        text = "\n".join(line for line in body if arg in line)
    elif kind == "headings":
        level = 2 if p.heading is None else min((h.level for h in subs), default=0)
        text = "\n".join(h.text for h in subs if h.level == level)
    else:
        raise LookupError(f"{p.part!r}: not a passage's part")
    if not text.strip():
        raise LookupError(f"{p.path} {p.heading!r} {p.part!r}: empty")
    return text
