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
       out as `[a person]`, and the scrubber knows no person or street but those a read at full
       showed in clear (each becomes the session's placeholder); every other contact detail a
       contact placeholder. Where no read went past summary, no person may be named at all, not
       even by placeholder or by a name the question held (PDA-13). Every kind of line break is
       one; a line that would pass for the gateway's own markers or footer is taken out. A detail
       the reads held beyond the level came with a ticket and a card; the answer carries the ticket.
    4. It is logged (the question, the purpose, the reads, the answer as sent) and committed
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

from gateway import DOMAINS, outside, rank, rules, words
from gateway import scrub as scrub_module
from gateway.scrub import (EMAIL, LINK, SHARED_NAME, Directory, Scrubber, fold, fold_key, join_wrapped_streets,
                           normalise, plain_lines, without_credentials, without_private)
from pda import deadlines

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
# Every contact placeholder, held or not: "[email of Person A]", "[email of someone]", "[phone]".
CONTACT = re.compile(r"\[(?:email|phone|address)(?: \d+)?(?: of [^\]]{1,40})?\]")
# A word as the question and the answer hold it: letters of any script, no digits or joiners.
WORD = re.compile(r"[^\W\d_]+")
# Words of a question kept as written in the answer at summary, capitalised or not: the words a
# question is asked with, the days and months, the domains. (A name among them is the residual
# DR-39 states: it crosses as the caller wrote it, the same whether the store holds it or not.)
KEEP = frozenset(
    "who whom whose what when where which why how did does do is are was were has have had can could will would "
    "should any anyone tell show list give please the this that these those my me i and or but for from with "
    "today tomorrow yesterday week month year monday tuesday wednesday thursday friday saturday sunday january "
    "february march april may june july august september october november december mail email calendar errand "
    "errands".split())
# Words often written with a capital that are no one's name (with KEEP's): below full, a capitalised
# word of an answer is taken out as a name (`names_out`) unless it is one of these, at a sentence's
# start, or a word of what the reads gave the model (DR-39). They never join a name taken out next
# to them either.
COMMON = KEEP | frozenset(
    "a an of in on at to by as into onto about above after before between during under over up down out off "
    "per via than then there here it its they them their we us our you your yours he she him her his hers "
    "not no yes none nothing all some most more less many much few several each every both either neither also "
    "only just still yet already again too very so if else while because since until unless although though "
    "however therefore otherwise instead meanwhile note notes summary total totals overview count counts "
    "number numbers ok okay sure sorry unfortunately thanks thank hello hi dear regards best kind warm cheers "
    "next last first second third new old open opened closed done due overdue waiting pending read unread sent "
    "received inbox outbox board list lists area areas life domain domains level levels basics full record records "
    "event events meeting meetings appointment appointments task tasks reminder reminders thread threads message "
    "messages reply replies answer answers question questions ticket tickets card cards approval approvals "
    "person people place places organisation organisations organization organizations contact detail details "
    "name names link links phone address removed someone user page morning afternoon evening night noon midnight "
    "am pm utc gmt mon tue tues wed thu thur thurs fri sat sun jan feb mar apr jun jul aug sep sept oct nov dec "
    "spring summer autumn fall winter weekend weekday weekdays weekly daily monthly yearly hour hours minute "
    "minutes day days weeks months years ask call write send check see reply text meet book pay buy remind let "
    "try look keep follow find get make take bring visit wait".split()) | frozenset(
    # (the third review) A modest lexicon of nouns an answer writes with a capital, and of widely known
    # services and bodies, generic and public: fixed here, never read from the store, so a word of it
    # reads the same whether the store holds it as someone's name or not. No common given name is in it.
    "important urgent action info tip tips step steps option options reason result results example overall "
    "finally upcoming recent recently tonight everything something anything nothing nobody everyone "
    "subject date time location status re fwd fw fyi cc bcc attachment attachments note reminder "
    "work personal family friends health finance finances money travel chores chore admin misc other others "
    "general home house flat apartment garden kitchen garage office school class lesson homework exam course "
    "dentist doctor clinic hospital pharmacy prescription surgery vet gym yoga checkup appointment physio "
    "budget invoice invoices receipt receipts order orders delivery deliveries shipping shipment parcel package "
    "payment payments bills rent mortgage insurance tax taxes bank account accounts statement statements "
    "subscription subscriptions renewal login password security alert alerts warning notice newsletter "
    "sale sales discount offer offers coupon promo deal deals refund return returns update updates "
    "review reviews report reports project projects plan plans agenda team teams standup sync workshop "
    "dinner lunch breakfast brunch coffee birthday anniversary wedding party holiday holidays vacation trip "
    "flight flights hotel train bus taxi car parking service repair plumber electrician cleaner cleaning "
    "groceries grocery shopping laundry water electricity gas energy broadband internet mobile laptop "
    "computer printer router wifi wi fi bluetooth usb pdf url api sms otp pin faq tv id "
    "invitation invite confirmation booking reservation concert movie film library museum church "
    "christmas easter halloween thanksgiving hanukkah diwali ramadan eid "
    "mr mrs ms mx dr prof uk us usa eu un "
    "amazon prime google gmail youtube microsoft outlook hotmail apple icloud iphone ipad mac macbook android "
    "samsung facebook instagram whatsapp messenger twitter linkedin github gitlab slack zoom skype dropbox "
    "netflix spotify paypal stripe ebay etsy uber lyft airbnb expedia tripadvisor ikea tesco walmart costco "
    "visa mastercard amex dhl ups fedex usps nhs irs hmrc dvla dmv gp vat bbc cnn wikipedia reddit tiktok "
    "pinterest yahoo bing chrome firefox safari linux openai chatgpt anthropic adobe oracle intel nvidia "
    "nike lidl aldi asda ocado deliveroo revolut monzo venmo zelle shopify trello notion jira atlassian "
    "figma canva duolingo strava fitbit garmin kindle audible hulu steam xbox playstation nintendo vodafone "
    "verizon comcast xfinity post".split())
_PERSON_MARK = "\U0010fffd"                     # private use: a word of the question taken out
A_CONTACT = "[a contact detail]"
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


def _markers_out(line: str) -> str:
    """A line of the model's answer that would pass for the gateway's own markers or footer."""
    return "(a line was taken out)" if marker_like(line) else line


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


def mask_question(answer: str, question: str, keep_shown: bool = False) -> tuple[str, list[str]]:
    """Below full, before the scrubber reads the answer (DR-39): every word of the answer that the
    question holds is decided by the two texts alone, never by what the store holds. Written with a
    capital (in the answer, or in the question past a sentence's start) and not a KEEP word, it is
    taken out ("[a person]"), and so is a capitalised word next to one; otherwise it is kept as
    written, out of the scrubber's sight. An address or a link the question holds is "[a contact
    detail]", held or not. Either way the scrubber never sees what the caller supplied, so the
    answer reads the same whether the store holds that name or address or not. With `keep_shown`
    (above summary), a placeholder is no word of either text: it stays as written."""
    kept: list[str] = []

    def keep(m: re.Match) -> str:
        kept.append(m.group())
        return chr(_KEPT_BASE + len(kept) - 1)

    if keep_shown:
        answer = SHOWN.sub(keep, answer)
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


def _directory(config, shown: list, full_texts: list[str]) -> Directory:
    """The scrubber's directory for a worded answer below full (DR-39): exactly the people the reads
    at full recorded as shown in clear (none when no read was at full), and the streets those reads'
    own words name. The store is not asked: never everyone sharing a name part, never a lookup by
    the words of a text, so the answer reads the same whether the store holds anyone else or not."""
    named = getattr(config, "named_organisations", None) or {}
    return Directory.of_shown(shown, [without_private(normalise(t)) for t in full_texts], named)


def place(conn, config, contract, fork, answer: str, lease: Lease, question: str = "") -> tuple[str, str, dict]:
    """The model's answer held to the caller's levels by code (PDA-58): (text, level, counts)."""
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
    counts = {"removed": 0, "names": 0, "contacts": 0}
    summary = rank(top) == rank("summary")
    # Credentials first, before the question's words are set aside: a caller's own wording ("my
    # wifi password") never shields a secret in the answer from removal (PDA-29).
    first = []
    for line in answer.split("\n"):
        clean, n = without_credentials(line)
        counts["removed"] += n
        first.append(clean or "")
    answer = "\n".join(first)
    if all(level == "full" for level in levels.values()):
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
        answer, kept = mask_question(answer, question, keep_shown=not summary)
        answer = names_out(answer, kept, words_of(text for _, text in seen) | named_words(config))
        scrubber = Scrubber(_directory(config, list(getattr(lease, "shown", ()) or ()),
                                       [text for level, text in seen if level == "full"]), fork)
        lines = [scrubber.text(line, marks=True) if line.strip() else "" for line in answer.split("\n")]
        counts["removed"] += scrubber.removed
        counts["contacts"] = len(scrubber.held)
        text = unmask("\n".join(lines), kept)
    text = "\n".join(_markers_out(line) for line in text.split("\n")).strip()
    if summary:
        text, counts["names"] = at_summary(text)
    if cut:
        text += "\n" + words.ANSWER_CUT
    return text or words.ANSWER_EMPTY, top, counts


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
            ticket = lease.tickets[0] if lease.tickets else None
            note = words.ASK_TICKETS.format(tickets=", ".join(lease.tickets)) if lease.tickets else None
            text = "\n".join([words.ANSWER_QUOTED.format(level=level), words.ANSWER_BEGIN, placed, words.ANSWER_END,
                              *([note] if note else [])])
            used = sorted(set(PERSON.findall(placed)))
            status, reason = ("partial", "beyond-ask") if ticket else ("ok", None)
            entry.update(level=level, status=status, reason=reason, ticket_id=ticket)
            entry["crossed"].update(text=text, removed=counts["removed"], held=counts["contacts"],
                                    placeholders={p: fork.lookup(p)[1] for p in used if fork.lookup(p)})
            return gateway._finish(conn, entry, session, fork if rank(level) > rank("summary") else None, text,
                                   status, current, now, reason=reason, level=level, ticket=ticket)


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
            text = config.chat.chat(turns, config.today)
    except LeaseBusy:
        raise ChatUnavailable("busy") from None
    except Exception as exc:  # noqa: BLE001 - the assistant failed; the page says so
        print(f"gateway: the assistant did not answer the chat ({_failure(exc)})", file=sys.stderr, flush=True)
        raise ChatUnavailable("assistant-unavailable") from None
    text, _ = without_credentials(plain_lines(normalise(text or "")).strip()[:MAX_ANSWER])
    if not (text or "").strip():
        raise ChatUnavailable("assistant-unavailable")
    return {"text": text, "proposals": lease.proposals, "actions": lease.actions, "reads": len(lease.reads)}
