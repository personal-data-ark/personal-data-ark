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
       is at full for this caller, every person's name and personal place becomes the session's
       placeholder and every contact detail a contact placeholder; where no read went past
       summary, no person may be named at all, not even by placeholder or by a name the question
       held (PDA-13). Every kind of line break is one; a line that would pass for the gateway's
       own markers or footer is taken out. A detail the reads held
       beyond the level came with a ticket and a card; the answer carries the ticket.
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

from gateway import DOMAINS, rank, records, rules, words
from gateway.scrub import Scrubber, normalise, plain_lines, without_credentials
from pda import deadlines

ASK_WAIT = deadlines.LEASE_WAIT   # seconds a question waits for the assistant's ask profile to be free
PERSON = re.compile(r"\b(?:Person|Place) [A-Z]{1,3}\b")
# At summary, a placeholder however the model wrote it: any case, any separator or none before
# capitals ("person a", "PERSON B", "Person-C", "PersonD", "Organisation A").
SUMMARY_PLACEHOLDER = re.compile(r"\b(?i:(?P<kind>person|place|organi[sz]ation|org))"
                                 r"(?:[\s_.\-:#]+(?:[A-Z]{1,3}|[a-z])|[A-Z]{1,3})(?![A-Za-z])")
SUMMARY_WORDS = {"person": "[a person]", "place": "[a place]"}     # else "[an organisation]"
CONTACT = re.compile(r"\[(?:email|phone|address)(?: \d+)? of [^\]]{1,40}\]")
# A name as a question may hold one: two capitalised words or more in a row ("Ann Smith"), less the
# words a question starts with or a date is named by.
NAME_LIKE = re.compile(r"\b[A-Z][a-z'’\-]+(?:[ \t]+[A-Z][a-z'’\-]+){1,4}\b")
NOT_NAMES = frozenset(
    "who whom whose what when where which why how did does do is are was were has have had can could will would "
    "should any anyone tell show list give please the this that these those my me i and or but for from with "
    "today tomorrow yesterday week month year monday tuesday wednesday thursday friday saturday sunday january "
    "february march april may june july august september october november december mail email calendar errand "
    "errands".split())
MAX_ANSWER = 6000       # characters of the model's answer kept; more is cut, and says so
GRACE = 1.0             # seconds with no read after Hermes says it runs nothing, before a profile reopens


class LeaseBusy(Exception):
    """The assistant's profile is answering another question for longer than a caller waits."""


@dataclass
class Lease:
    """What the assistant reads through the gateway while one question (or one chat turn) is open."""
    identity: str                  # "ask" or "chat": which of the assistant's profiles
    caller: str
    session_id: str
    purpose: str
    reads: list = field(default_factory=list)       # {domain, level, status, records}
    tickets: list = field(default_factory=list)     # tickets the reads raised (a card each)
    proposals: list = field(default_factory=list)   # chat alone: errands the assistant proposed
    serving: bool = True           # False once its question is answered or given up on: reads get fixed words
    opened: float = field(default_factory=time.monotonic)
    last_seen: float = field(default_factory=time.monotonic)   # the last read of this profile, served or not
    active: int = 0                # reads being served under it now
    probe: object = None           # whether the Hermes that runs this question runs nothing now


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

    def _end(self, lease: Lease, over: bool) -> None:
        with self._guard:
            lease.serving = False
            while lease.active:
                self._guard.wait()
        if over:
            self._close(lease)
        else:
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


def _markers_out(line: str) -> str:
    """A line of the model's answer that would pass for the gateway's own markers or footer."""
    bare = line.strip()
    if bare.startswith(words.FOOTER_LINE) or bare.startswith("---") or bare in (words.BEGIN, words.END):
        return "(a line was taken out)"
    if re.match(r"^(status|reason|contract|level|ticket|given_at)\s*:", bare, re.IGNORECASE):
        return "(a line was taken out)"
    return line


def _names_asked(question: str) -> list[str]:
    """The names a caller's question holds, as far as code can tell: runs of two capitalised words
    or more ("Ann Smith"), less the words a question starts with or a date is named by."""
    found = []
    for m in NAME_LIKE.finditer(plain_lines(normalise(question))):
        kept = [w for w in m.group().split() if w.casefold() not in NOT_NAMES]
        if len(kept) >= 2:
            found.append(" ".join(kept))
    return found


def at_summary(text: str, question: str) -> tuple[str, int]:
    """Nothing past summary was read: no person, place or contact may be named (PDA-13). Taken out:
    a placeholder however it is written ("person a", "PERSON B", "Person-C", "Organisation A"), a
    contact placeholder, and every name the caller's question held, whole or word by word (a name
    the store does not hold is no one's to the scrubber; said back, it would confirm or deny it)."""
    def placeholder(m: re.Match) -> str:
        return SUMMARY_WORDS.get(m.group("kind").casefold(), "[an organisation]")

    # Contact placeholders first: "[email of Person A]" whole, never "[email of [a person]]" with a
    # stray bracket that would tell a held address from an unknown one.
    text, m = CONTACT.subn("[a contact detail]", text)
    text, n = SUMMARY_PLACEHOLDER.subn(placeholder, text)
    names = _names_asked(question)
    parts = {w for name in names for w in name.split() if len(w) >= 3}
    for what in [*sorted(names, key=len, reverse=True), *sorted(parts, key=len, reverse=True)]:
        text, k = re.subn(r"(?<!\w)" + re.escape(what) + r"(?!\w)", "[a person]", text,
                          flags=re.IGNORECASE if " " in what else 0)
        n += k
    return text, n + m


def place(conn, config, contract, fork, answer: str, lease: Lease, question: str = "") -> tuple[str, str, dict]:
    """The model's answer held to the caller's levels by code (PDA-58): (text, level, counts)."""
    answer = plain_lines(normalise(answer))
    cut = len(answer) > MAX_ANSWER
    answer = answer[:MAX_ANSWER]
    levels = {d: contract.levels[d][0] for d in DOMAINS}
    read = [r["level"] for r in lease.reads if r.get("level")]
    top = max(read, key=rank) if read else "summary"
    counts = {"removed": 0, "names": 0, "contacts": 0}
    if all(level == "full" for level in levels.values()):
        lines = []
        for line in answer.split("\n"):
            kept, n = without_credentials(line)
            counts["removed"] += n
            lines.append(kept or "")
    else:
        directory = records.directory(conn, config.named_organisations)
        scrubber = Scrubber(directory, fork)
        lines = [scrubber.text(line) if line.strip() else "" for line in answer.split("\n")]
        counts["removed"] = scrubber.removed
        counts["contacts"] = len(scrubber.held)
    text = "\n".join(_markers_out(line) for line in lines).strip()
    if rank(top) == rank("summary"):
        text, counts["names"] = at_summary(text, question)
    if cut:
        text += "\n" + words.ANSWER_CUT
    return text or words.ANSWER_EMPTY, top, counts


def complete(gateway, pending: Pending, caller: str, session_id: str, session, contract) -> object:
    """Run the assistant on a checked question, then place, log and return its answer (a Result)."""
    config, entry, now = gateway.config, pending.entry, pending.now
    answer, failure, lease, started = None, None, None, time.monotonic()
    try:
        with gateway.leases.open("ask", caller, session_id, pending.purpose,
                                 wait=getattr(config, "ask_wait", ASK_WAIT),
                                 probe=functools.partial(idle_of, config.assistant)) as lease:
            answer = config.assistant.ask(pending.question, pending.purpose, config.today)
    except LeaseBusy:
        failure = "busy"
    except Exception as exc:  # noqa: BLE001 - whatever the assistant did, nothing of it goes out
        failure = _failure(exc)
        print(f"gateway: the assistant did not answer a question ({failure})", file=sys.stderr, flush=True)
    entry["crossed"]["assistant"] = {"seconds": round(time.monotonic() - started, 1),
                                     **({"failure": failure} if failure else {})}
    if lease is not None:
        entry["crossed"]["reads"] = lease.reads
    with config.connect() as conn:
        current = rules.contract(conn, caller)
        with session.guard:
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
            text = config.chat.chat(turns, config.today)
    except LeaseBusy:
        raise ChatUnavailable("busy") from None
    except Exception as exc:  # noqa: BLE001 - the assistant failed; the page says so
        print(f"gateway: the assistant did not answer the chat ({_failure(exc)})", file=sys.stderr, flush=True)
        raise ChatUnavailable("assistant-unavailable") from None
    text, _ = without_credentials(plain_lines(normalise(text or "")).strip()[:MAX_ANSWER])
    if not (text or "").strip():
        raise ChatUnavailable("assistant-unavailable")
    return {"text": text, "proposals": lease.proposals, "reads": len(lease.reads)}
