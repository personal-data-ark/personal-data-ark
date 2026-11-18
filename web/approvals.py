"""The user's approval of an action, signed by the page's server (stage K's fix round, DR-68).

The gateway stores an action and its hash and hands it out once approved; but anything that can
speak for the gateway could make an action and a matching hash alike. So the approval itself is made
here, in the page's server, a container of its own: when the user presses Do it once on an action
card, this server reads the card from the gateway again, computes the hash itself from the action's
canonical text (the very text it showed: `shown` replaces the gateway's action and hash with the
ones it computes), checks it is the hash the user's page sent with the answer, and signs

    approve|<card>|<hash>|<lapse>

with an Ed25519 key it made at its first start in KEY_DIR, a volume the page's container alone
mounts (the gateway's container never sees it). The signature goes to the gateway with the answer;
the door on this machine and the agent in the VM check it with the page's public key before
anything runs. The public key leaves this container one way: `python -m web approval-key`, which the
host side runs (`docker exec`) and pins the first time (action_agent/approval.py). Its fingerprint
is shown on every action card and printed at the host side's start, so the user can compare them.

Whoever controls this container, or Docker on this machine, can sign; the gateway alone cannot.

Everything the page shows of an action, and everything it signs, comes from that one canonical text
(Part K's second fix round): never from the gateway's own `action` or `hash` fields. A card without
a text (its values wiped, or none given) shows its field names alone, no hash, and cannot be
approved. The page signs only a hash it computed itself from a text it served for that card (the
signer keeps, in memory, the hashes it showed for each card), only when the text it reads again at
the tap gives the same hash, only when the text is of the one action shape (`shape_problem`, the
same rule as the gateway's and the VM's: a test holds the three equal), and only when the signed
lapse lies ahead, within the gateway's lapse window (LAPSE_WINDOW) and a small allowance for the
clocks (CLOCK_ALLOWANCE).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

KEY_DIR = Path("/var/lib/pda-page-approval")   # the page's own volume (deploy/compose.yaml)
KEY_NAME = "approval.key"
_KEY = re.compile(r"^[0-9a-f]{64}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")
_CARD = re.compile(r"^c-[A-Za-z0-9_-]{16,40}$")

LAPSE_WINDOW = dt.timedelta(minutes=10)        # gateway/actions.py LAPSE (a test holds them equal)
CLOCK_ALLOWANCE = dt.timedelta(seconds=60)     # the containers' and this machine's clocks may differ a little
SERVED_S = 30 * 60                             # a hash shown is kept this long for the tap that approves it
SERVED_MOST = 2000                             # and at most this many (the oldest go first)

# The action's one shape, as the gateway (gateway/actions.py) and the VM (action_agent/vm/act.py)
# check it: the page checks it again before it signs (a test holds the three rules equal).
FORMAT = "personal-data-ark/action/1"
KIND = "fill-form"
PAGES = ("http://127.0.0.1:7463/form",)
MOST_FIELDS = 8
MOST_VALUE = 200
MOST_PRESS = 40
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_AT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
# Code points that show as nothing, or as something else (the gateway's table: Default_Ignorable_Code_Point,
# then blank look-alikes: the braille blank, the object replacement character, the null notehead).
UNSEEN = ((0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
          (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164),
          (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
          (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
          (0x2800, 0x2800), (0xFFFC, 0xFFFC), (0x1D159, 0x1D159))
UNSHOWN_CATEGORIES = frozenset(("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Mn", "Me"))
RIGHT_TO_LEFT = frozenset(("R", "AL"))


class NoKey(Exception):
    """The page has no approval key (its volume is not mounted, or the key cannot be read)."""


class Unsignable(ValueError):
    """Do it once that the page does not sign; str() is the reason: `unreadable` (no text of the one
    shape for this card), `changed` (not the hash this page showed for it), `lapse` (the signed lapse
    is past, or further ahead than the gateway's window)."""


def _shown(ch: str) -> bool:
    """Whether a character shows as itself (the gateway's and the VM's rule)."""
    point = ord(ch)
    if any(low <= point <= high for low, high in UNSEEN):
        return False
    category = unicodedata.category(ch)
    if category in UNSHOWN_CATEGORIES or (category == "Zs" and ch != " "):
        return False
    return unicodedata.bidirectional(ch) not in RIGHT_TO_LEFT


def _plain(value, most: int) -> bool:
    """One line of text, NFC, every character shown as itself, no space at either end."""
    if not (isinstance(value, str) and 0 < len(value) <= most and value.isprintable() and value == value.strip()):
        return False
    return value.isascii() or (unicodedata.normalize("NFC", value) == value and all(map(_shown, value)))


def shape_problem(action) -> str | None:
    """Why `action` is not of the one shape (the VM's words: bad-action, page-not-allowed), or None."""
    keys = {"format", "card", "kind", "page", "fields", "press", "lapses_at"}
    if not isinstance(action, dict) or set(action) != keys:
        return "bad-action"
    if action["format"] != FORMAT or action["kind"] != KIND:
        return "bad-action"
    if not (isinstance(action["card"], str) and _CARD.fullmatch(action["card"])):
        return "bad-action"
    if not (isinstance(action["lapses_at"], str) and _AT.fullmatch(action["lapses_at"])):
        return "bad-action"
    if not _plain(action["press"], MOST_PRESS):
        return "bad-action"
    fields = action["fields"]
    if not isinstance(fields, list) or not 0 < len(fields) <= MOST_FIELDS:
        return "bad-action"
    seen = set()
    for item in fields:
        if not isinstance(item, dict) or set(item) != {"name", "value"}:
            return "bad-action"
        if not (isinstance(item["name"], str) and _NAME.fullmatch(item["name"])) or item["name"] in seen:
            return "bad-action"
        if not _plain(item["value"], MOST_VALUE):
            return "bad-action"
        seen.add(item["name"])
    if action["page"] not in PAGES:
        return "page-not-allowed"
    return None


def canonical(action: dict) -> bytes:
    """The action's one byte form, as the gateway and the VM compute it (a test holds them equal)."""
    return json.dumps(action, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def fingerprint(public_hex: str) -> str:
    """SHA-256 of the public key's 32 bytes, its first 32 hex digits in groups of four (the host
    side prints the same: action_agent/approval.py)."""
    digest = hashlib.sha256(bytes.fromhex(public_hex)).hexdigest()[:32]
    return " ".join(digest[i:i + 4] for i in range(0, 32, 4))


def message(card: str, hashed: str, lapses_at: str) -> bytes:
    return f"approve|{card}|{hashed}|{lapses_at}".encode("ascii")


class Signer:
    def __init__(self, private_hex: str):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        self._key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(private_hex))
        self.public_hex = self._key.public_key().public_bytes(serialization.Encoding.Raw,
                                                              serialization.PublicFormat.Raw).hex()
        self.fingerprint = fingerprint(self.public_hex)
        self._served: dict[tuple[str, str], float] = {}     # (card, hash) this page showed -> when
        self._lock = threading.Lock()

    def sign(self, card: str, hashed: str, lapses_at: str) -> str:
        return self._key.sign(message(card, hashed, lapses_at)).hex()

    def served(self, card: str, hashed: str, now: float | None = None) -> None:
        """Remember that this page showed `hashed` for `card` (computed here from a text it read)."""
        now = time.monotonic() if now is None else now
        with self._lock:
            self._served.pop((card, hashed), None)
            self._served[(card, hashed)] = now
            for key in [k for k, at in self._served.items() if at <= now - SERVED_S]:
                del self._served[key]
            while len(self._served) > SERVED_MOST:
                del self._served[next(iter(self._served))]

    def showed(self, card: str, hashed: str, now: float | None = None) -> bool:
        """Whether this page showed `hashed` for `card` within SERVED_S."""
        now = time.monotonic() if now is None else now
        with self._lock:
            at = self._served.get((card, hashed))
        return at is not None and at > now - SERVED_S


def _read(path: Path) -> str:
    text = path.read_text(encoding="ascii")[:200].strip()
    if not _KEY.fullmatch(text):
        raise NoKey("the approval key file is not a key")
    return text


def load_or_make(folder: Path = KEY_DIR) -> Signer:
    """The page's signer: its key from `folder`, made there the first time (readable by this
    container's user alone). NoKey when the folder is not there (no volume: nothing is signed)."""
    folder = Path(folder)
    if not folder.is_dir():
        raise NoKey(f"no folder for the approval key ({folder})")
    path = folder / KEY_NAME
    try:
        return Signer(_read(path))
    except FileNotFoundError:
        pass
    except (OSError, UnicodeError) as exc:
        raise NoKey(f"the approval key cannot be read ({type(exc).__name__})") from None
    private = os.urandom(32).hex()
    # Written whole beside it first, then linked into place (round 2 review, crypto-auth info): the key file is
    # never there empty or in part, after a crash or for another process reading it meanwhile, and a link never
    # replaces one made meanwhile by another process (that one stands).
    new = folder / f".{KEY_NAME}.{os.getpid()}.{os.urandom(4).hex()}.new"
    fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(private + "\n")
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(new, path)
        except FileExistsError:
            return Signer(_read(path))
    finally:
        new.unlink(missing_ok=True)
    return Signer(private)


def public_key(folder: Path = KEY_DIR) -> str | None:
    """The public key (hex) of the key in `folder`, made by the server: None when there is none."""
    try:
        return Signer(_read(Path(folder) / KEY_NAME)).public_hex
    except (OSError, UnicodeError, NoKey, ValueError):
        return None


def checked(card: dict) -> tuple[dict, str] | None:
    """An action card's action and the hash computed HERE from its canonical text, or None when the
    text is missing (wiped), not canonical, not this card's, or not of the one action shape."""
    text = card.get("text")
    if not isinstance(text, str) or not text.isascii():
        return None
    try:
        action = json.loads(text)
        whole = (isinstance(action, dict) and canonical(action).decode("ascii") == text
                 and action.get("card") == card.get("card") and shape_problem(action) is None)
    except (ValueError, TypeError):
        whole = False
    return (action, hashlib.sha256(text.encode("ascii")).hexdigest()) if whole else None


def _names(action) -> list[dict]:
    """The field names of a card without a text (its values wiped), as the gateway lists them: names
    alone, never a value (the page has no text to show a value from)."""
    fields = action.get("fields") if isinstance(action, dict) else None
    return [{"name": f["name"], "value": None} for f in fields or ()
            if isinstance(f, dict) and isinstance(f.get("name"), str) and _NAME.fullmatch(f["name"])]


def shown(card, signer: Signer | None) -> None:
    """An action card as the page shows it, in place: its action and hash computed here from the
    stored text (never the gateway's word for them; the hash remembered by the signer as shown for
    this card), the text itself dropped, and the fingerprint of the key that signs approvals. A card
    with no text (wiped) shows its field names alone and no hash; a text that is not the card's own,
    or not of the one shape, shows no action. Without a hash shown, Do it once cannot be pressed."""
    if not isinstance(card, dict) or card.get("kind") != "action":
        return
    found = checked(card)
    if found is not None:
        action, hashed = found
        card["action"] = {"page": action["page"], "fields": action["fields"], "press": action["press"],
                          "lapses_at": action["lapses_at"]}
        card["hash"] = hashed
        if signer is not None and card.get("state") == "waiting":
            signer.served(action["card"], hashed)
    elif card.get("text") is None and card.get("action_wiped"):
        card["action"] = {"page": None, "fields": _names(card.get("action")), "press": None, "lapses_at": None}
        card["hash"] = None
    else:
        card["action"], card["hash"] = None, None
    card.pop("text", None)
    card["approval_key"] = signer.fingerprint if signer is not None else None


def lapse_problem(lapses_at: str, now: dt.datetime) -> bool:
    """Whether a signed lapse is not one to sign: past, or further ahead than the gateway's window."""
    try:
        at = dt.datetime.strptime(lapses_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return True
    return not now < at <= now + LAPSE_WINDOW + CLOCK_ALLOWANCE


def approve(card: dict, shown_hash, signer: Signer, now: dt.datetime | None = None) -> str:
    """The signature of the user's Do it once on `card` (as the gateway gives it now), when the hash
    computed from its text is the one this page showed for it and the user's page sent back, and its
    lapse is within the window; Unsignable otherwise."""
    found = checked(card)
    if found is None or not (isinstance(shown_hash, str) and _HASH.fullmatch(shown_hash)):
        raise Unsignable("unreadable")
    action, hashed = found
    if hashed != shown_hash or not signer.showed(action["card"], hashed):
        raise Unsignable("changed")
    if lapse_problem(action["lapses_at"], now or dt.datetime.now(dt.timezone.utc)):
        raise Unsignable("lapse")
    return signer.sign(action["card"], hashed, action["lapses_at"])
