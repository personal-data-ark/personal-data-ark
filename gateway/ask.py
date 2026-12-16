"""The worded path (`ask`, stage G, DR-36): a caller's question answered in words by the assistant,
then held to the caller's levels by code before it is logged and sent (D23 of the design; PDA-23,
PDA-58).

    1. The gateway checks the caller, the budget, the purpose and the question (core.py), and
       logs nothing yet; no lock and no connection is held while the model works.
    2. It opens a **lease** for the assistant's ask profile (one at a time): while it is open, the
       model's reads through the gateway's tools (the assistant listener, assistant_api.py) are
       answered as **this caller, in this session**, at this caller's levels (the most allowed:
       the model cannot ask for more, PDA-21), each one logged (`via: ask`, not counted against
       the budget a second time). The records reach the model as quoted data, in the
       get_details layout, with placeholders already in place below full. The profile gets no
       other question until the Hermes run this one started is over (`Leases`): a run that
       outlives the gateway's wait reads fixed words, never as the next caller.
    3. The model's answer is checked by code (`place`): credentials removed; unless every domain
       is at full for this caller, the answer is held without asking the store whether it holds
       a name (DR-39): the words and contact details the question held are decided by the
       question and the answer alone, any other capitalised word the reads did not hold is taken
       out as `[a person]`, a placeholder stays only where a read the answer drew on gave it (since
       DR-96 those come from the reads' structured fields alone), and the scrubber knows no person or street but those a read at full
       showed in clear (each becomes the session's placeholder); every other contact detail a
       contact placeholder. Where no read went past summary, no person may be named at all, not
       even by placeholder or by a name the question held (PDA-13). Every kind of line break is
       one; a line that would pass for the gateway's own markers or footer is taken out. A detail
       the reads held beyond the level came with a ticket and a card; the answer carries the ticket.
    4. Code's figures travel with the model's words (gold first, GF9 and GF10): after the placed
       answer, a number it states that no read it drew on gave as code's figures (never a record's
       words) and the question did not hold is marked in fixed words ("Not in the records: 7."),
       never refused and never changed in the answer's words; then the figures
       block, the summary's lines of every read the answer drew on (no person, no words of a
       record: nothing a level withholds), and what a read's level added to them (who wrote
       most, each day's first event) where that may go out as the read gave it. The dates the
       question names, worked out by code (asked.py, DR-383), are checked against the reads': one
       no read covered is marked the same way ("Dates asked but not read: ..."). The chat gets
       all of it beside its words. What the answer says of itself is read too (said.py, DR-386): one
       that is the model's working notes (it speaks of the tool, its description, its parameters) is
       replaced whole by fixed words, on this path and in the chat; one that says it will change,
       send or add something, did, or offers to, is followed by the fixed line that nothing was
       changed (this path alone: nothing on it can act).
    5. It is logged (the question, the purpose, the reads, the answer as sent, how many numbers
       were marked) and committed
       before it is returned (P8). An assistant that fails or does not answer: `unavailable`, in
       fixed words, logged.
"""

from __future__ import annotations

import contextlib
import functools
import re
import sys
import threading
import time
from dataclasses import dataclass, field

from gateway import DOMAINS, asked, outside, rank, records, rules, said, words
from gateway import scrub as scrub_module
from gateway.placeholders import fill
from gateway.scrub import (COMMON, EMAIL, LINK, SHARED_NAME, Directory, Scrubber, fold, fold_key,
                           join_wrapped_streets, normalise, plain_lines, without_credentials, without_private)
from pda import deadlines, numbers

ASK_WAIT = deadlines.LEASE_WAIT   # seconds a question waits for the assistant's ask profile to be free
PERSON = re.compile(r"\b(?:Person|Place) [A-Z]{1,3}\b")
# A placeholder as the gateway shows one below full, or a contact placeholder: above summary it is
# kept as written (the caller's, or a read's), never read as a word of the question or a name.
SHOWN = re.compile(r"\b(?:Person|Place|Organisation) [A-Z]{1,3}\b"
                   r"|\[(?:email|phone|address)(?: \d+)?(?: of [^\]]{1,40})?\]")
# At summary, a placeholder however the model wrote it: any case, any separator or none before
# capitals ("person a", "PERSON B", "Person-C", "PersonD", "Organisation A").
SUMMARY_PLACEHOLDER = re.compile(r"\b(?i:(?P<kind>person|place|organi[sz]ation|org))"
                                 r"(?:[\s_.\-:#]+(?:[A-Z]{1,3}|[a-z])|[A-Z]{1,3})(?![A-Za-z])")
SUMMARY_WORDS = {"person": "[a person]", "place": "[a place]"}     # else "[an organisation]"
# Every contact placeholder, held or not: "[email of Person A]", "[email 2 of the user]", and the fixed
# words of a detail no one in particular owns, "[an email]", "[a phone]", "[an address]" (DR-100).
CONTACT = re.compile(r"\[(?:(?:email|phone|address)(?: \d+)?(?: of [^\]]{1,40})?|an email|a phone|an address)\]")
# A word as the question and the answer hold it: letters of any script, no digits or joiners.
WORD = re.compile(r"[^\W\d_]+")
_PERSON_MARK = "\U0010fffd"                     # private use: a word of the question taken out
A_CONTACT = "[a contact detail]"
# A ticket's id in a read's text (`t-` and 32 random characters, PDA-36): no word the read gave the model. Its letter
# runs are random ("t-x9Ai…" holds "Ai"), so a name the answer decodes would be kept or taken out by chance (DR-299).
_TICKET_ID = re.compile(r"\bt-[A-Za-z0-9_-]{6,}")
_KEPT_BASE = 0x100000                           # private use: a word of the question kept as written
_NEXT_TO = "[ \t'’-]{1,3}"                  # what joins two words of one name
# Where a word meets punctuation after it, or an opening bracket or quote before it: a separator,
# never a join.
_PUNCTUATION_EDGE = "(?=[.,;:!?)\\]”\"])|(?<=[(\\[“\"])"
MAX_ANSWER = 6000       # characters of the model's answer kept; more is cut, and says so
GRACE = 1.0             # seconds with no read after Hermes says it runs nothing, before a profile reopens
# A caller whose questions left the ask profile closed after their answers (the gateway stopped
# waiting while Hermes still ran) this many times in OVERRUN_WINDOW seconds gets `unavailable` at
# once, without the assistant, until the oldest of them is that old (DR-39).
MOST_OVERRUNS = 2
OVERRUN_WINDOW = 3600


class LeaseBusy(Exception):
    """The assistant's profile is answering another question for longer than a caller waits."""


@dataclass
class Lease:
    """What the assistant reads through the gateway while one question (or one chat turn) is open."""
    identity: str                  # "ask" or "chat": which of the assistant's profiles
    caller: str
    session_id: str
    purpose: str
    reads: list = field(default_factory=list)       # {domain, level, status}: logged with the answer
    seen: list = field(default_factory=list)        # (level, text) of each read as the model saw it: never logged
    # (address, name shown, is the user) of each person a read at full showed in clear, as the read
    # itself recorded them (core.Result.shown): the worded answer's scrubber knows these alone
    shown: list = field(default_factory=list)
    tickets: list = field(default_factory=list)     # tickets the reads raised (a card each)
    # the placeholders the reads' structured fields gave (core.Result.given), never their free text's:
    # the only ones a worded answer below full keeps (`placeholders_of`, DR-102)
    given: list = field(default_factory=list)
    # each read's `data_as_of` (GF8): the answer's footer gives the oldest (`records.oldest`)
    as_of: list = field(default_factory=list)
    # each read's figures (core.Result.figures: its summary lines, no person): the figures block (GF9)
    figures: list = field(default_factory=list)
    # each given read's period, None for every record (the errands' default), and the dates the question names
    # as code worked them out (gateway/asked.py): what was asked against what was read (DR-383)
    periods: list = field(default_factory=list)
    named: list = field(default_factory=list)
    proposals: list = field(default_factory=list)   # chat alone: errands the assistant proposed
    actions: list = field(default_factory=list)     # chat alone: the action cards it raised (stage K)
    asked: str | None = None       # chat alone: the user's message that started this turn (an action card shows it)
    turn_at: object = None         # chat alone: when this turn began (datetime; an action card shows it)
    serving: bool = True           # False once its question is answered or given up on: reads get fixed words
    opened: float = field(default_factory=time.monotonic)
    last_seen: float = field(default_factory=time.monotonic)   # the last read of this profile, served or not
    active: int = 0                # reads being served under it now
    probe: object = None           # whether the Hermes that runs this question runs nothing now
    stuck: bool = False            # past the longest run while Hermes still says it runs: shown on the page


def idle_of(client) -> bool | None:
    """Whether an assistant profile's client says Hermes runs nothing now (its `idle`); with no
    profile set up there is no run; a stand-in without the question cannot tell."""
    if client is None:
        return True
    probe = getattr(client, "idle", None)
    return probe() if callable(probe) else None


def failed_deletes(config) -> dict:
    """Each assistant profile's deletes of Hermes's sessions that failed for good since the gateway
    started (DR-95: its log says each one's kind), and the sessions it left for a later sweep that
    no sweep has removed yet (DR-99: `pending_deletes`), by profile; a profile not set up is not
    named."""
    found = {}
    for identity, client in (("ask", getattr(config, "assistant", None)), ("chat", getattr(config, "chat", None))):
        count = getattr(client, "failed_deletes", None)
        if isinstance(count, int) and not isinstance(count, bool):
            pending = getattr(client, "pending_deletes", 0)
            found[identity] = count + (pending if isinstance(pending, int) and not isinstance(pending, bool) else 0)
    return found


def _said(probe) -> bool | None:
    try:
        said = probe() if probe is not None else None
    except Exception:  # noqa: BLE001 - what Hermes runs cannot be told
        return None
    return said if isinstance(said, bool) else None


class Leases:
    """One lease per profile at a time, and the profile closed until the Hermes run its question
    started is over (DR-36). Hermes sends nothing with a tool call that names the question it is
    for (one MCP connection, its headers fixed at start), so a read is bound to its question by
    time alone: no second question is given to a profile while a run of the first may still read.

    - The assistant answered (or failed with Hermes's own answer): its run is over; the lease
      closes once the reads under way are done.
    - The gateway stopped waiting, or lost the connection after sending, or failed in a way that
      cannot tell (`outstanding`, or any other error): the lease stops serving (every read of the
      profile gets fixed words and is no one's read, logged nowhere) and the profile stays closed
      until Hermes's API server says it runs nothing (the lease's `probe`: True twice, `poll`
      apart, with no read in between). When Hermes cannot say (None), it waits out the longest a
      run can last by its profile's limits (`deadlines.run_cap`), then `quiet` seconds with no read.
    - At the gateway's start each profile is closed the same way (`hold`): a run from before a
      restart is waited out too."""

    def __init__(self, probes: dict | None = None, *, cap: dict | None = None, quiet: float = deadlines.QUIET,
                 poll: float = deadlines.IDLE_POLL, grace: float = GRACE):
        self._locks = {"ask": threading.Lock(), "chat": threading.Lock()}
        self._open: dict[str, Lease] = {}
        self._guard = threading.Condition()
        self.probes = dict(probes or {})
        self.cap = cap or {identity: deadlines.run_cap(identity) for identity in self._locks}
        self.quiet, self.poll, self.grace = quiet, poll, grace
        self._overruns: dict[str, list[float]] = {}     # caller -> when its questions left the profile closed

    @contextlib.contextmanager
    def open(self, identity: str, caller: str, session_id: str, purpose: str, wait: float = ASK_WAIT,
             probe=None):
        """`probe`: asks the Hermes this question is given to whether it runs nothing (bound now, so
        a profile set up anew meanwhile is not the one asked); else the profile's own."""
        lock = self._locks[identity]
        if not lock.acquire(timeout=wait):
            raise LeaseBusy(identity)
        lease = Lease(identity, caller, session_id, purpose, probe=probe or self.probes.get(identity))
        with self._guard:
            self._open[identity] = lease
        over = False
        try:
            yield lease
            over = True                   # the assistant answered: Hermes's run is over
        except BaseException as exc:
            over = getattr(exc, "outstanding", None) is False   # Hermes answered, or was never asked
            raise
        finally:
            self._end(lease, over)

    def hold(self, identity: str) -> None:
        """Close a profile until Hermes runs nothing (the gateway's start)."""
        self._locks[identity].acquire()
        lease = Lease(identity, "", "", "", serving=False, probe=self.probes.get(identity))
        with self._guard:
            self._open[identity] = lease
        self._drain_in_thread(lease, quiet_start=True)

    @contextlib.contextmanager
    def reading(self, identity: str):
        """The lease a read of this profile is served under, or None: no question is open, or the
        profile is closed after its question (the read gets fixed words and reaches no caller)."""
        with self._guard:
            lease = self._open.get(identity)
            if lease is not None:
                lease.last_seen = time.monotonic()
                if lease.serving:
                    lease.active += 1
                else:
                    lease = None
        try:
            yield lease
        finally:
            if lease is not None:
                with self._guard:
                    lease.active -= 1
                    lease.last_seen = time.monotonic()
                    self._guard.notify_all()

    def is_open(self, identity: str) -> bool:
        """Whether the profile is taken (a question, or a run still being waited out)."""
        with self._guard:
            return identity in self._open

    def state(self, identity: str) -> dict:
        """The profile as the page shows it: `free`, `answering` (a question is open), `closed` (a
        run is waited out after its question), or `stuck` (past the longest run its profile allows,
        while Hermes still says it runs: it stays closed, and restarting the assistant ends it),
        with the seconds since it was taken."""
        with self._guard:
            lease = self._open.get(identity)
            if lease is None:
                return {"state": "free"}
            state = "answering" if lease.serving else ("stuck" if lease.stuck else "closed")
            return {"state": state, "seconds": round(time.monotonic() - lease.opened)}

    def held_back(self, caller: str) -> bool:
        """Whether this caller's questions left the ask profile closed MOST_OVERRUNS times lately."""
        now = time.monotonic()
        with self._guard:
            times = [t for t in self._overruns.get(caller, []) if now - t < OVERRUN_WINDOW]
            self._overruns[caller] = times
            return len(times) >= MOST_OVERRUNS

    def _end(self, lease: Lease, over: bool) -> None:
        with self._guard:
            lease.serving = False
            while lease.active:
                self._guard.wait()
        if over:
            self._close(lease)
        else:
            if lease.caller and lease.identity == "ask":
                with self._guard:
                    self._overruns.setdefault(lease.caller, []).append(time.monotonic())
            print(f"gateway: the assistant's {lease.identity} profile stays closed until Hermes's run is over",
                  file=sys.stderr, flush=True)
            self._drain_in_thread(lease)

    def _drain_in_thread(self, lease: Lease, quiet_start: bool = False) -> None:
        threading.Thread(target=self._drain, args=(lease, quiet_start), name=f"drain-{lease.identity}",
                         daemon=True).start()

    def _drain(self, lease: Lease, quiet_start: bool = False) -> None:
        cap_at = lease.opened + self.cap[lease.identity]
        idle_since = None
        while True:
            said = _said(lease.probe)
            now = time.monotonic()
            with self._guard:
                last = lease.last_seen
            if said is True and (idle_since is None or last > idle_since):
                idle_since = now
            elif said is True and now - idle_since >= self.poll and now - last >= self.grace:
                break                     # Hermes runs nothing, twice in a row, and nothing read since
            elif said is False:
                idle_since = None
                if now >= cap_at and not lease.stuck:
                    # Past the longest run its profile allows, and Hermes still says it runs: it is
                    # not reopened on a guess (a late read would be served under the next question);
                    # the page shows it, and restarting the assistant ends the run.
                    with self._guard:
                        lease.stuck = True
                    print(f"gateway: the assistant's {lease.identity} profile is still running past its longest "
                          "run; it stays closed until the run ends (restart the assistant to end it)",
                          file=sys.stderr, flush=True)
            elif said is None:
                idle_since = None
                if now >= cap_at and now - last >= self.quiet:
                    break                 # no word from Hermes: past the longest run, and quiet
            time.sleep(self.poll)
        if not quiet_start:
            print(f"gateway: the assistant's {lease.identity} profile is open again", file=sys.stderr, flush=True)
        self._close(lease)

    def _close(self, lease: Lease) -> None:
        with self._guard:
            if self._open.get(lease.identity) is lease:
                self._open.pop(lease.identity)
        self._locks[lease.identity].release()


def _failure(exc: Exception) -> str:
    """What went wrong, in words that hold no data: the client's own fixed words, or the kind."""
    if type(exc).__name__ == "AssistantError":
        return f"AssistantError: {exc}"[:120]
    return type(exc).__name__


@dataclass
class Pending:
    """An `ask` that passed the gateway's checks, waiting for the assistant (core.call finishes it)."""
    entry: dict
    question: str
    purpose: str
    now: object


FOOTER_KEYS = scrub_module.FOOTER_KEYS


def marker_like(line: str) -> bool:
    """Whether a line would pass for the gateway's own markers or footer however it is drawn
    (scrub.marker_like: split on every line break, then each piece by its skeleton: HTML and
    Markdown off, look-alike dashes and colons folded, at most one list bullet off)."""
    return scrub_module.marker_like(line)


def _own(line: str) -> bool:
    """A line of the model's answer that would pass for one the gateway alone writes: its markers and footer,
    and its line that nothing was changed (said.own_line, DR-386)."""
    return marker_like(line) or said.own_line(line)


def _markers_out(line: str) -> str:
    """A line of the model's answer that would pass for the gateway's own markers, footer or fixed line."""
    return "(a line was taken out)" if _own(line) else line


# Names a word may be and still join a name next to it ("May Kowalski", "Will Turner"): COMMON's
# months and modal verbs; any other COMMON word never joins one.
_JOINS = frozenset("will may can april june august march".split())
# What may stand before a sentence's first word on its line: a list bullet, a number, a heading's or
# a quote's mark, Markdown's emphasis.
_LINE_LEAD = re.compile(r"^[ \t]*(?:(?:[-+*•‣◦∙·>#]+|\d{1,3}[.)])[ \t]*)*[\"'(“‘*_`\[]*$")


def _sentence_start(text: str, at: int) -> bool:
    before = text[:at].rstrip(" \t\"'(“‘*_`[")
    if not before or before[-1] in ".!?:;\n":
        return True
    return bool(_LINE_LEAD.match(text[:at].rsplit("\n", 1)[-1]))


def _outside_links(text: str) -> str:
    """The text with its addresses and links blanked: their words are a contact detail's, read whole."""
    for pattern in (LINK, EMAIL):
        text = pattern.sub(lambda m: " " * len(m.group()), text)
    return text


def _blank(pattern: re.Pattern, text: str) -> str:
    return pattern.sub(lambda m: " " * len(m.group()), text)


def _contact_key(kind: str, value: str) -> str:
    """An address or a link as a key: folded, case and spaces off."""
    return kind + ":" + re.sub(r"\s", "", fold(normalise(value))).casefold().rstrip(".,;:!?)")


def question_contacts(question: str) -> frozenset:
    """The addresses and links a question holds, as keys."""
    text = plain_lines(normalise(question))
    return frozenset([_contact_key("link", m.group()) for m in LINK.finditer(text)]
                     + [_contact_key("email", m.group()) for m in EMAIL.finditer(_blank(LINK, text))])


def question_words(question: str, keep_shown: bool = False) -> tuple[frozenset, frozenset]:
    """The question's words as keys (scrub.fold_key: accents, case and look-alikes off), and those
    of them written with a capital past a sentence's start (a name the question held). With
    `keep_shown` (above summary), a placeholder the question holds is no word of it."""
    text = _outside_links(plain_lines(normalise(question)))
    if keep_shown:
        text = _blank(SHOWN, text)
    keys, capital = set(), set()
    for m in WORD.finditer(text):
        key = fold_key(m.group())
        if len(key) < 2:
            continue
        keys.add(key)
        if m.group()[0].isupper() and not _sentence_start(text, m.start()):
            capital.add(key)
    return frozenset(keys), frozenset(capital)


def _is_upper(word: str, kept: list[str]) -> bool:
    """Whether a word (or a kept word) is written with a capital; a kept placeholder never joins a name."""
    word = _kept_word(word, kept)
    return word[:1].isupper() and not SHOWN.fullmatch(word)


def mask_question(answer: str, question: str, keep_shown: bool = False,
                  allowed: frozenset | None = None) -> tuple[str, list[str]]:
    """Below full, before the scrubber reads the answer (DR-39): every word of the answer that the
    question holds is decided by the two texts alone, never by what the store holds. Written with a
    capital (in the answer, or in the question past a sentence's start) and not a KEEP word, it is
    taken out ("[a person]"), and so is a capitalised word next to one; otherwise it is kept as
    written, out of the scrubber's sight. An address or a link the question holds is "[a contact
    detail]", held or not. Either way the scrubber never sees what the caller supplied, so the
    answer reads the same whether the store holds that name or address or not. With `keep_shown`
    (above summary), a placeholder is no word of either text: it stays as written when `allowed`
    is None or holds it; one `allowed` does not hold (DR-96: a placeholder no read the answer drew
    on gave) is taken out, a person's, place's or organisation's as "[a person]" and a contact
    placeholder as "[a contact detail]"."""
    kept: list[str] = []

    def keep(m: re.Match) -> str:
        kept.append(m.group())
        return chr(_KEPT_BASE + len(kept) - 1)

    def shown(m: re.Match) -> str:
        if allowed is None or m.group() in allowed:
            return keep(m)
        if m.group().startswith("["):
            kept.append(A_CONTACT)
            return chr(_KEPT_BASE + len(kept) - 1)
        return _PERSON_MARK

    if keep_shown:
        answer = SHOWN.sub(shown, answer)
    contacts = question_contacts(question)
    if contacts:
        def caller_contact(m: re.Match, kind: str) -> str:
            if _contact_key(kind, m.group()) not in contacts:
                return m.group()
            kept.append(A_CONTACT)
            return chr(_KEPT_BASE + len(kept) - 1)

        answer = LINK.sub(lambda m: caller_contact(m, "link"), answer)
        answer = EMAIL.sub(lambda m: caller_contact(m, "email"), answer)
    keys, capital = question_words(question, keep_shown)
    if not keys:
        return answer, kept
    blank = _outside_links(answer)
    out, last = [], 0
    for m in WORD.finditer(blank):
        word = answer[m.start():m.end()]
        key = fold_key(word)
        if key not in keys:
            continue
        out.append(answer[last:m.start()])
        if key not in COMMON and (word[0].isupper() or key in capital):
            out.append(_PERSON_MARK)
        else:
            kept.append(word)
            out.append(chr(_KEPT_BASE + len(kept) - 1))
        last = m.end()
    out.append(answer[last:])
    # A capitalised word, kept or not, next to a word taken out is part of the same name.
    return _join_marks("".join(out), kept, lambda key: True), kept


def _join_marks(text: str, kept: list[str], joins) -> str:
    """A capitalised word (or a kept word written with one) next to a word taken out is part of the
    same name, when `joins` says its key may be; marks next to each other are one. Punctuation
    after a word ("Ann Smith.") or an opening bracket or quote before one stands apart, so it does
    not hide a word from the mark beside it, and nothing joins across it (stage J, step 0)."""
    tokens = re.split(rf"({_NEXT_TO}|{_PUNCTUATION_EDGE})", text)
    changed = True
    while changed:
        changed = False
        for i in range(0, len(tokens), 2):
            word = tokens[i]
            if word == _PERSON_MARK or not word:
                continue
            near = [j for j in (i - 2, i + 2) if 0 <= j < len(tokens) and tokens[j] == _PERSON_MARK]
            lone = re.fullmatch("[^\\W\\d_]+|[\U00100000-\U0010fffc]", word)
            if near and lone and _is_upper(word, kept) and joins(fold_key(_kept_word(word, kept))):
                tokens[i] = _PERSON_MARK
                changed = True
    text = "".join(tokens)
    return re.sub(rf"{_PERSON_MARK}(?:{_NEXT_TO}{_PERSON_MARK})+", _PERSON_MARK, text)


def words_of(texts) -> frozenset:
    """The words of some texts as keys (what the reads gave the model)."""
    return frozenset(fold_key(m.group()) for text in texts for m in WORD.finditer(without_private(normalise(text or ""))))


def named_words(config) -> frozenset:
    """The words of the organisations the user named as safe to name (settings
    gateway.named_organisations): their labels and their domains' parts, as keys."""
    named = scrub_module._named(getattr(config, "named_organisations", None) or {})
    return words_of([label or "" for label in named.values()] + [re.sub(r"[.-]+", " ", d) for d in named])


def names_out(text: str, kept: list[str], known: frozenset = frozenset()) -> str:
    """Below full, after `mask_question` and before the scrubber (DR-39): every word of the answer
    written with a capital past a sentence's start that is not a COMMON word nor a word of what the
    reads gave the model (`known`) is taken out as a name ("[a person]"), and so is a capitalised
    word next to one. Decided without the store, so a name the caller had the model decode or spell
    (reversed, in another alphabet, encoded) reads the same whether the store holds it or not;
    placeholders and the question's own words stand aside as kept words."""
    blank = _outside_links(text)
    out, last = [], 0
    for m in WORD.finditer(blank):
        word = m.group()
        key = fold_key(word)
        if (not word[:1].isupper() or len(key) < 2 or key in COMMON or key in known
                or _sentence_start(blank, m.start())):
            continue
        out.append(text[last:m.start()])
        out.append(_PERSON_MARK)
        last = m.end()
    out.append(text[last:])
    return _join_marks("".join(out), kept, lambda key: key not in COMMON or key in _JOINS)


def _kept_word(word: str, kept: list[str]) -> str:
    if len(word) == 1 and _KEPT_BASE <= ord(word) < _KEPT_BASE + len(kept):
        return kept[ord(word) - _KEPT_BASE]
    return word


def unmask(text: str, kept: list[str]) -> str:
    text = text.replace(_PERSON_MARK, "[a person]")
    return re.sub("[\U00100000-\U0010fffc]",
                  lambda m: kept[ord(m.group()) - _KEPT_BASE] if ord(m.group()) - _KEPT_BASE < len(kept) else "",
                  text)


def at_summary(text: str) -> tuple[str, int]:
    """Nothing past summary was read: no person, place or contact may be named (PDA-13). Taken out
    after the scrubber: a placeholder however it is written ("person a", "PERSON B", "Person-C",
    "Organisation A"), a name several people share, and every contact placeholder whole, held or
    not ("[email of Person A]" and "[phone]" both "[a contact detail]"); the words the caller's
    question held went before it (`mask_question`)."""
    def placeholder(m: re.Match) -> str:
        return SUMMARY_WORDS.get(m.group("kind").casefold(), "[an organisation]")

    # Contact placeholders first: "[email of Person A]" whole, never "[email of [a person]]" with a
    # stray bracket that would tell a held address from an unknown one.
    text, m = CONTACT.subn("[a contact detail]", text)
    text, n = SUMMARY_PLACEHOLDER.subn(placeholder, text)
    text, k = re.subn(re.escape(SHARED_NAME), "[a person]", text)
    text = re.sub(rf"\[a person\](?:{_NEXT_TO}\[a person\])+", "[a person]", text)
    return text, n + m + k


def placeholders_of(given) -> frozenset:
    """The placeholders a worded answer below full may keep: those the reads' structured fields gave
    (a sender, recipients, an event's people: `Lease.given`, from `Scrubber.who`), never one their
    free text holds (DR-102): a subject that says "Person B" gives no placeholder, whatever it
    reads as (since DR-102 free text below full writes it `[a person]` anyway)."""
    return frozenset(p for p in given or () if isinstance(p, str) and SHOWN.fullmatch(p))


def _directory(config, shown: list, full_texts: list[str]) -> Directory:
    """The scrubber's directory for a worded answer below full (DR-39): exactly the people the reads
    at full recorded as shown in clear (none when no read was at full), and the streets those reads'
    own words name. The store is not asked: never everyone sharing a name part, never a lookup by
    the words of a text, so the answer reads the same whether the store holds anyone else or not."""
    named = getattr(config, "named_organisations", None) or {}
    return Directory.of_shown(shown, [without_private(normalise(t)) for t in full_texts], named)


def place(conn, config, contract, fork, answer: str, lease: Lease, question: str = "") -> tuple[str, str, dict]:
    """The model's answer held to the caller's levels by code (PDA-58): (text, level, counts). The counts
    say what placement changed, never what it took out: credentials removed, contact details held,
    names taken out as `[a person]` and lines taken out as a marker or footer (DR-112)."""
    # The marks this path sets words aside with (plane 16, private use), and every other private-use
    # character, noncharacter or unassigned code point, out of the answer and the question before
    # they are used: one there must neither stand for a word of the question nor split a name (R1).
    answer = plain_lines(without_private(normalise(answer)))
    question = without_private(normalise(question))
    cut = len(answer) > MAX_ANSWER
    answer = answer[:MAX_ANSWER]
    levels = {d: contract.levels[d][0] for d in DOMAINS}
    read = [r["level"] for r in lease.reads if r.get("level")]
    top = max(read, key=rank) if read else "summary"
    counts = {"removed": 0, "names": 0, "contacts": 0, "markers": 0}
    summary = rank(top) == rank("summary")
    # Credentials first, before the question's words are set aside: a caller's own wording ("my
    # wifi password") never shields a secret in the answer from removal (PDA-29).
    first = []
    for line in answer.split("\n"):
        clean, n = without_credentials(line)
        counts["removed"] += n
        first.append(clean or "")
    answer = "\n".join(first)
    if all(level in ("full", "none") for level in levels.values()):   # none: nothing read there (DR-391)
        # No scrubber: nothing is asked of the store. Where nothing past summary was read, the
        # question's words still go as at summary (PDA-13), and come back after the credentials.
        answer, kept = mask_question(answer, question) if summary else (answer, [])
        lines = []
        for line in answer.split("\n"):
            clean, n = without_credentials(line)
            counts["removed"] += n
            lines.append(clean or "")
        text = unmask("\n".join(lines), kept)
    else:
        # Below full, nothing here asks the store whether it holds a name the answer carries (DR-39):
        # the question's words and contacts are decided by the two texts, any other name-like word
        # the reads did not give is taken out, and the scrubber knows only the people the reads at
        # full recorded as shown in clear and the streets their words name (none, when no read was
        # at full).
        seen = list(getattr(lease, "seen", ()) or ())
        answer = join_wrapped_streets(answer)          # read line by line below: a wrapped street, joined
        # A placeholder the answer carries stays only where a read it drew on gave it (DR-96, "item
        # 6"): below full those come from the reads' structured fields (a sender, recipients, an
        # event's people); any other is taken out, never kept as the caller or the model wrote it.
        answer, kept = mask_question(answer, question, keep_shown=not summary,
                                     allowed=placeholders_of(getattr(lease, "given", ())))
        known = words_of(_TICKET_ID.sub(" ", text or "") for _, text in seen)    # never a ticket's letters
        answer = names_out(answer, kept, known | named_words(config))
        counts["names"] += answer.count(_PERSON_MARK)
        scrubber = Scrubber(_directory(config, list(getattr(lease, "shown", ()) or ()),
                                       [text for level, text in seen if level == "full"]), fork)
        lines = [scrubber.text(line, marks=True) if line.strip() else "" for line in answer.split("\n")]
        counts["removed"] += scrubber.removed
        counts["contacts"] = len(scrubber.held)
        text = unmask("\n".join(lines), kept)
    lines = text.split("\n")
    counts["markers"] = sum(1 for line in lines if _own(line))
    text = "\n".join(_markers_out(line) for line in lines).strip()
    if summary:
        text, taken = at_summary(text)
        counts["names"] += taken
    if cut:
        text += "\n" + words.ANSWER_CUT
    return text or words.ANSWER_EMPTY, top, counts


# --- code's figures beside the model's words (gold first, GF9 and GF10) -----------------------------------

# Page numbers and years are not counts (GF10): set aside before the shared reader reads a text.
_PAGES = re.compile(r"(?i)\bpages?\s+\d{1,5}(?:\s+(?:of|out of)\s+\d{1,5})?\b|\b\d{1,5}\s+pages?\b")
_YEAR = re.compile(r"(?<![\w.,/-])(?:19|20)\d{2}(?![\w/-]|[.,]\d)")   # a year alone: never "2026-10-06"'s
# An answer's own list numbering ("1. ", "2) ", "(3) ", a Markdown ordered list's, bold or quoted) is no count
# (the G3 review's Medium 1): set aside at a line's start before the answer's counts are read.
_LIST_MARKER = re.compile(r"^[ \t>*_-]*(?:\d{1,3}[.)]|\(\d{1,3}\))[*_]*(?=[ \t]+\S)", re.M)


def numbers_in(text: str) -> set[int]:
    """The counts a text states, read by the quality judge's own reader (`pda.numbers.counts`, shared: DR-265):
    dates, times, ratios and labels set aside there, page numbers and years here."""
    return numbers.counts(_YEAR.sub(" ", _PAGES.sub(" ", text or "")))


def answer_numbers(text: str) -> set[int]:
    """The counts an answer states: `numbers_in`, its own list numbering set aside first (DR-266, amended)."""
    return numbers_in(_LIST_MARKER.sub(" ", text or ""))


def given_numbers(figures, said=()) -> frozenset:
    """The numbers code gave the model (GF10, DR-266 amended): each read's figures as code wrote them, its counts
    lines (the summary's lines, GF6) and the numbers its layout wrote beyond them (a thread's size, how many
    others or more, a page's records in all: `layouts.Laid.stated`), never a number from a record's own words (a
    subject, a title, a note); and the numbers the user's own words held (`said`: the question)."""
    found: set[int] = set()
    for f in figures or ():
        # the counts lines alone are read for numbers: a read's detail lines (DR-383) hold records' own words (a
        # title, a name at full), so the numbers code worked out for them come as `stated`, never from their text
        found |= numbers_in("\n".join(str(line) for line in f.get("lines") or ()))
        found |= {n for n in f.get("stated") or () if isinstance(n, int) and not isinstance(n, bool) and n >= 0}
    for text in said or ():
        found |= numbers_in(text)
    return frozenset(found)


def marked(text: str, figures, said=()) -> list[int]:
    """The numbers an answer states that no read it drew on gave (GF10): marked after it, never refused, and the
    answer's words never changed. A right number is not marked, nor one the question held; a sum the model worked
    out itself is, and so is a number it quotes from a record's own words (DR-266, amended)."""
    return sorted(answer_numbers(text) - given_numbers(figures, said))


def mark_line(marks: list[int]) -> str | None:
    return words.NOT_IN_RECORDS.format(numbers=", ".join(str(n) for n in marks)) if marks else None


def distinct_figures(figures, clear: bool = False, session=None) -> list[dict]:
    """Each read's figures once ({title, person, lines}): a second page of one read gives the same lines. After
    the counts lines, what the read's level added to them (`detail`: who wrote most, each day's first event,
    DR-383), as that read showed them: a read below full's as they are (placeholders, and words already placed
    for its level); a read at full's only when `clear`, where real names may go out as the read gave them (every
    domain at full for this caller, or the user's own chat). Otherwise a full read's detail stays out of the
    block, since the answer beside it has its names replaced by placeholders, but for the lines the read laid
    out a second time as basics lays them (`placed`: who wrote most, DR-386): those are given with the
    placeholders of `session`, the one the answer's own names were placed with, so a sender has the same
    letter in the answer and in the block, and no name or address is in the line at all. A read of one
    person's records never gives its detail here, at any level and whoever asks: the block says such a read is
    one person's, never whose (DR-264), and the line would name them."""
    out, keys = [], set()
    for f in figures or ():
        shown = (clear or f.get("level") != "full") and not f.get("person")
        detail = list(f.get("detail") or ()) if shown else []
        placed = f.get("placed") or {}
        if not shown and not f.get("person") and session is not None and placed.get("lines"):
            detail = [fill(line, [tuple(r) for r in placed.get("refs") or ()], session) for line in placed["lines"]]
        lines = list(f["lines"]) + detail
        key = (f["title"], bool(f.get("person")), tuple(lines))
        if key not in keys:
            keys.add(key)
            out.append({"title": f["title"], "person": bool(f.get("person")), "lines": lines})
    return out


def dates_line(named, periods) -> str | None:
    """The fixed line for the dates a question names that no read covered (DR-383), in code's own dates; None
    when every one was covered, when the question names none code could work out, or when nothing with a
    period was read."""
    left = asked.missed(list(named or ()), list(periods or ()))
    if not left:
        return None
    return words.DATES_NOT_READ.format(asked="; ".join(asked.asked_label(item) for item in left),
                                       read=asked.read_label(periods))


def figures_block(figures, clear: bool = False, session=None) -> list[str]:
    """The fixed figures block that ends a worded answer (GF9): code's summary lines of every read the answer
    drew on, under each read's domain and period (a read of one person's records says so, never whose), then
    what its level added to them where the block may show it (`distinct_figures`)."""
    out = [words.FIGURES_BEGIN]
    for f in distinct_figures(figures, clear, session):
        out.append((words.FIGURES_ONE_PERSON if f["person"] else words.FIGURES_TITLE).format(title=f["title"]))
        out += f["lines"]
    if len(out) == 1:
        out.append(words.FIGURES_NONE)
    return out + [words.FIGURES_END]


def worded(level: str, placed: str, marks: list[int], note: str | None, figures, dates: str | None = None,
           clear: bool = False, acted: bool = False, session=None) -> str:
    """A worded answer's text, before its footer: the placed answer between its markers, the line that nothing
    was changed where the answer says otherwise (`acted`, DR-386), the mark (GF10), the dates asked that no read
    covered (`dates`, DR-383), the tickets' note, then the figures block (GF9; `session`: the placeholders the
    answer was placed with, for a full read's lines the block gives as basics would)."""
    mark = mark_line(marks)
    return "\n".join([words.ANSWER_QUOTED.format(level=level), words.ANSWER_BEGIN, placed, words.ANSWER_END,
                      *([words.NOTHING_CHANGED] if acted else []),
                      *([mark] if mark else []), *([dates] if dates else []), *([note] if note else []),
                      *figures_block(figures, clear, session)])


def checked(placed: str, figures: bool = False) -> tuple[str, bool, bool]:
    """A placed answer read for what it says of itself (said.py, DR-386): (the answer, whether it was the
    model's working notes and is replaced by fixed words, whether it says it will act, did or offers to).
    `figures`: whether code's figures stand with the answer, which the fixed words then point to, and only then.
    Fixed words claim nothing: a replaced answer is never marked."""
    if said.notes(placed):
        return (words.NOT_AN_ANSWER_FIGURES if figures else words.NOT_AN_ANSWER), True, False
    return placed, False, said.acts(placed)


def complete(gateway, pending: Pending, caller: str, session_id: str, session, contract) -> object:
    """Run the assistant on a checked question, then place, log and return its answer (a Result)."""
    config, entry, now = gateway.config, pending.entry, pending.now
    answer, failure, lease, started = None, None, None, time.monotonic()
    try:
        if gateway.leases.held_back(caller):
            raise LeaseBusy("held-back")
        with gateway.leases.open("ask", caller, session_id, pending.purpose,
                                 wait=getattr(config, "ask_wait", ASK_WAIT),
                                 probe=functools.partial(idle_of, config.assistant)) as lease:
            lease.named = asked.named(pending.question, config.today)     # the dates it names (DR-383)
            answer = config.assistant.ask(pending.question, pending.purpose, config.today)
    except LeaseBusy as exc:
        failure = "held-back" if str(exc) == "held-back" else "busy"
    except Exception as exc:  # noqa: BLE001 - whatever the assistant did, nothing of it goes out
        failure = _failure(exc)
        print(f"gateway: the assistant did not answer a question ({failure})", file=sys.stderr, flush=True)
    entry["crossed"]["assistant"] = {"seconds": round(time.monotonic() - started, 1),
                                     **({"failure": failure} if failure else {})}
    if lease is not None:
        entry["crossed"]["reads"] = lease.reads
    with config.connect() as conn:
        # The gateway's work after the answer (GATEWAY_WORK): no statement of it may take longer.
        conn.execute(f"set statement_timeout = {int(deadlines.GATEWAY_WORK * 1000)}")
        current = rules.contract(conn, caller)
        with session.guard:
            if entry["crossed"].get("door") == "connector" and not outside.switched_on(conn):
                # The kill switch went off while the model worked: nothing goes out (PDA-46).
                entry.update(status="refused", reason="connector-off")
                return gateway._finish(conn, entry, session, None, words.REFUSED["connector-off"], "refused",
                                       current, now, reason="connector-off")
            signed_out = outside.state(conn)["signed_out_at"] if entry["crossed"].get("door") == "connector" else None
            if signed_out is not None and signed_out >= now.timestamp():
                # The user signed every outside client out while the model worked: this sign-in has
                # ended, so nothing goes out (DR-44); the connector's next call of it is refused.
                entry["crossed"]["sign_in"] = "signed-out"
                return gateway._finish(conn, entry, session, None, words.ASK_UNAVAILABLE, "unavailable", current, now)
            if current is None or not current.is_on:
                entry.update(status="refused", reason="caller-off")
                return gateway._finish(conn, entry, session, None, words.REFUSED["caller-off"], "refused", current,
                                       now, reason="caller-off")
            if failure or not (answer or "").strip():
                return gateway._finish(conn, entry, session, None, words.ASK_UNAVAILABLE, "unavailable", current, now)
            fork = session.fork()
            placed, level, counts = place(conn, config, current, fork, answer, lease, pending.question)
            # what the answer says of itself (DR-386): working notes are no answer; a promise to act is marked
            clear = all(current.levels[d][0] in ("full", "none") for d in DOMAINS)   # none reads nothing (DR-391)
            placed, notes, acted = checked(placed, bool(distinct_figures(lease.figures, clear, fork)))
            ticket = lease.tickets[0] if lease.tickets else None
            note = words.ASK_TICKETS.format(tickets=", ".join(lease.tickets)) if lease.tickets else None
            # after placement (PDA-58): code's check of the numbers, and code's figures (GF9, GF10)
            marks = marked(placed, lease.figures, [pending.question])
            # the dates asked against the dates read (DR-383), and whether the block may show a full read's
            # people as the read gave them: only where the answer's own words are not held to placeholders
            dates = dates_line(lease.named, lease.periods)
            text = worded(level, placed, marks, note, lease.figures, dates, clear, acted, fork)
            used = sorted(set(PERSON.findall(text)))      # the answer's placeholders, and the figures block's
            status, reason = ("partial", "beyond-ask") if ticket else ("ok", None)
            entry.update(level=level, status=status, reason=reason, ticket_id=ticket)
            entry["crossed"].update(text=text, removed=counts["removed"], held=counts["contacts"],
                                    names=counts["names"], markers=counts["markers"], marked=len(marks),
                                    dates_marked=1 if dates else 0, acts_marked=1 if acted else 0,
                                    notes_replaced=1 if notes else 0,
                                    placeholders=gateway.logged_placeholders(fork, used))
            return gateway._finish(conn, entry, session, fork if rank(level) > rank("summary") else None, text,
                                   status, current, now, reason=reason, level=level, ticket=ticket,
                                   data_as_of=records.oldest(lease.as_of))


# --- the user's own chat (the page's Chat, through the page listener) -----------------------------

MOST_MESSAGES = 20
MOST_MESSAGE = 2000


class ChatUnavailable(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def chat_messages(messages) -> list[dict]:
    """The conversation as the page sends it: at most 20 turns, user and assistant, the last the
    user's; ValueError otherwise."""
    if not isinstance(messages, list) or not 0 < len(messages) <= MOST_MESSAGES:
        raise ValueError("messages")
    out = []
    for item in messages:
        if not isinstance(item, dict) or set(item) != {"role", "text"} or item["role"] not in ("user", "assistant"):
            raise ValueError("messages")
        text = item["text"]
        if not isinstance(text, str) or not text.strip() or len(text) > MOST_MESSAGE:
            raise ValueError("messages")
        out.append({"role": item["role"], "text": plain_lines(normalise(text))})
    if out[-1]["role"] != "user":
        raise ValueError("messages")
    return out


def converse(gateway, messages) -> dict:
    """One turn of the user's chat: the assistant's chat profile answers, reading as the caller
    `assistant` (DR-35) while the chat's lease is open; any errand it proposes comes back for the
    page to show. The chat stays inside (the user's own page): its reads are logged, its words are
    not a crossing; credentials are taken out of them all the same (PDA-16)."""
    from gateway.assistant_api import ASSISTANT, CHAT_PURPOSE, CHAT_SESSION

    config = gateway.config
    if getattr(config, "chat", None) is None:
        raise ChatUnavailable("no-assistant")
    turns = chat_messages(messages)
    with config.connect() as conn:
        found = rules.contract(conn, ASSISTANT)
    if found is None or found.kind != "assistant":
        # A caller of that name from before the assistant (an outside or local one) is never read as.
        raise ChatUnavailable("no-assistant")
    try:
        with gateway.leases.open("chat", ASSISTANT, CHAT_SESSION, CHAT_PURPOSE, wait=config.ask_wait,
                                 probe=functools.partial(idle_of, config.chat)) as lease:
            lease.asked, lease.turn_at = without_credentials(turns[-1]["text"])[0], config.clock()
            lease.named = asked.named(turns[-1]["text"], config.today)    # the dates this turn names (DR-383)
            text = config.chat.chat(turns, config.today)
    except LeaseBusy:
        raise ChatUnavailable("busy") from None
    except Exception as exc:  # noqa: BLE001 - the assistant failed; the page says so
        print(f"gateway: the assistant did not answer the chat ({_failure(exc)})", file=sys.stderr, flush=True)
        raise ChatUnavailable("assistant-unavailable") from None
    text, _ = without_credentials(plain_lines(normalise(text or "")).strip()[:MAX_ANSWER])
    if not (text or "").strip():
        raise ChatUnavailable("assistant-unavailable")
    figures = distinct_figures(lease.figures, clear=True)     # the user's own page: nothing is held
    proposals = lease.proposals
    if said.notes(text):
        # the model's working notes are no answer (DR-386): fixed words in their place, the figures stay. An
        # errand it proposed goes with the words that explained it: nothing of it was kept anywhere. An action
        # card stays: it was written and logged when it was raised, it waits on the page whatever this reply
        # says, and it shows the whole action and the message it came from, so hiding it here would only hide it
        text = words.NOT_AN_ANSWER_CHAT_FIGURES if figures else words.NOT_AN_ANSWER_CHAT
        proposals = []
    # code's figures beside the chat's words, and a number they state that no read gave (GF9, GF10): shown under
    # the reply on the page, not logged (the chat's words are no crossing)
    return {"text": text, "proposals": proposals, "actions": lease.actions, "reads": len(lease.reads),
            "figures": figures,
            "dates": dates_line(lease.named, lease.periods),
            "marked": mark_line(marked(text, lease.figures, [t["text"] for t in turns if t["role"] == "user"]))}
