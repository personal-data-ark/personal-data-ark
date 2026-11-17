#!/usr/bin/env python3
"""The action agent's gate inside its VM (stage K, DR-65, DR-66): it acts on an approved action alone,
exactly as approved, once.

The host-side door hands the VM's agent (vm_agent.py) an action and the hash the gateway took of it
when the user's card was raised. Before anything happens here:

1. the action must be of the one shape there is (`fill-form`: the made-up test page, 1 to 8 fields
   each with its exact value, the button, the card's id, its lapse): `shape_problem`;
2. its hash, computed HERE over its canonical JSON, must equal the hash it came with: any field,
   value, page, button or card changed on the way, or the hash itself, and it is refused;
3. it must carry the user's approval, signed by the page's server (Ed25519, over
   `approve|<card>|<hash>|<lapse>`: `approval_message`) with the key whose public half the seed put
   in APPROVAL_KEY_FILE: the gateway, the act link and the host side carry the approval and cannot
   make one (DR-68). No key here, or a missing or bad signature, and it is refused;
4. its card must never have run on this VM: the card's id is written to RAN_FILE before the page is
   touched, so a card runs once even if this process stops half way (a rebuild starts afresh: a
   new VM has never run anything, and the gateway hands each card out once). A RAN_FILE that cannot
   be read, or holds a line that is not a card's id, refuses every action (`not-recorded`) until it
   is fixed: it never starts empty.

A field's value (and the button's label) is one line of text that shows as it is: NFC, and none of
the characters that display as nothing or as something else (`_shown`: controls and format
characters, line and paragraph separators, spaces but the ASCII one, combining marks, the default
ignorable code points carried as a table, blank look-alikes, unassigned and private-use code points)
and, for now, no right-to-left letters (their reordering could make a value read differently: a
right-to-left value cannot be put in an action yet). The gateway refuses the same (a test holds the
two rules equal).

Then `fill` does exactly that and nothing else, at the HTTP level (no browser): it reads the page,
finds the one form whose button carries the approved label, checks that every approved field is a
text field of that form and that the form answers to the same page's address, and sends the approved
fields alone (in order, with the button's own name and value when it has them). Redirects are not
followed. What comes back to the door is fixed words and numbers alone: the outcome, a reason from
WHY, the page's HTTP status and the names of the fields sent. Never a word of the page.

The test page's lapse is checked by the gateway and the door (this VM has no clock source of its own).
Standard library alone; the same canonical form as gateway/actions.py (a test holds them equal).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

FORMAT = "personal-data-ark/action/1"
KIND = "fill-form"
TEST_PAGE = "http://127.0.0.1:7463/form"        # testpage.py, on this VM's own loopback
PAGES = (TEST_PAGE,)
RAN_FILE = "/var/lib/pda-vm-agent/ran"          # one card id a line (systemd's StateDirectory)
APPROVAL_KEY_FILE = "/etc/pda/approval.pub"     # the page's public key (hex), from the seed; "none": no key
PAGE_S = 10
PAGE_MAX = 256 * 1024
MOST_FIELDS = 8
MOST_VALUE = 200
MOST_PRESS = 40
TEXT_TYPES = ("text", "email", "tel", "search", "url", "number", "date", "textarea")
WHY = ("hash-differs", "bad-action", "run-before", "not-recorded", "page-not-allowed", "page-silent", "form-not-found",
       "field-missing", "form-elsewhere", "not-approved", "no-approval-key")
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")
_CARD = re.compile(r"^c-[A-Za-z0-9_-]{16,40}$")
_AT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_SIGNATURE = re.compile(r"^[0-9a-f]{128}$")
_PUBLIC = re.compile(r"^[0-9a-f]{64}$")

# Code points that show as nothing, or as something else, refused in a value whatever this Python's
# Unicode version says of them: Unicode's Default_Ignorable_Code_Point (DerivedCoreProperties.txt),
# then blank look-alikes (the braille blank, the object replacement character, the null notehead). The gateway carries
# the same table (gateway/actions.py; a test holds them equal).
UNSEEN = ((0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
          (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164),
          (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
          (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
          (0x2800, 0x2800), (0xFFFC, 0xFFFC), (0x1D159, 0x1D159))
# General categories refused: controls, format characters, surrogates, private use, unassigned,
# line and paragraph separators, and the marks that combine with the character before them.
UNSHOWN_CATEGORIES = frozenset(("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Mn", "Me"))
RIGHT_TO_LEFT = frozenset(("R", "AL"))


def canonical(action: dict) -> bytes:
    return json.dumps(action, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def digest(action: dict) -> str:
    return hashlib.sha256(canonical(action)).hexdigest()


def _shown(ch: str) -> bool:
    """Whether a character shows as itself (the rule in this module's docstring)."""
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
    """Why `action` is not of the one shape (a word of WHY), or None."""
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


class Ran:
    """The cards run on this VM, kept in a file (one id a line) so a restart does not forget them.
    A file that is there but cannot be read, or holds a line that is not a card's id, is `broken`:
    every take refuses (OSError, so the action is `not-recorded`) until it is fixed and the agent
    restarted; it never starts empty, which would let a card run again. No file: nothing ran yet."""

    def __init__(self, path: str | None = RAN_FILE):
        self.path = path
        self.ids: set[str] = set()
        self.broken = False
        if path:
            try:
                with open(path, encoding="ascii", newline="") as f:
                    lines = f.read().split("\n")
            except FileNotFoundError:
                lines = [""]
            except (OSError, UnicodeError, ValueError):
                self.broken, lines = True, [""]
            if lines[-1] != "" or not all(_CARD.fullmatch(line) for line in lines[:-1]):
                self.broken = True       # a part line, a stray byte, anything but whole card ids
            else:
                self.ids = set(lines[:-1])

    def take(self, card: str) -> bool:
        """True the first time for a card (and it is written down before anything runs); False after."""
        if self.broken:
            raise OSError("the list of cards run cannot be read")
        if card in self.ids:
            return False
        self.ids.add(card)
        if self.path:
            with open(self.path, "a", encoding="ascii", newline="\n") as f:
                f.write(card + "\n")
                f.flush()
                os.fsync(f.fileno())
        return True


class Forms(HTMLParser):
    """The page's forms: each {action, method, fields: {name: type}, buttons: [(label, name, value)]}."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms: list[dict] = []
        self._form: dict | None = None
        self._button: dict | None = None

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "form":
            self._form = {"action": a.get("action", ""), "method": a.get("method", "get").lower(), "fields": {},
                          "buttons": [], "names": []}
            self.forms.append(self._form)
            return
        if self._form is None:
            return
        name = a.get("name", "")
        if tag == "input":
            kind = a.get("type", "text").lower()
            if kind == "submit":
                self._form["buttons"].append((a.get("value", "Submit"), name, a.get("value", "")))
            elif name:
                self._form["fields"].setdefault(name, kind)
                self._form["names"].append(name)
        elif tag in ("textarea", "select") and name:
            self._form["fields"].setdefault(name, "textarea" if tag == "textarea" else "select")
            self._form["names"].append(name)
        elif tag == "button" and a.get("type", "submit").lower() == "submit":
            self._button = {"label": "", "name": name, "value": a.get("value", "")}

    def handle_data(self, data):
        if self._button is not None:
            self._button["label"] += data

    def handle_endtag(self, tag):
        if tag == "button" and self._button is not None and self._form is not None:
            b = self._button
            self._form["buttons"].append((" ".join(b["label"].split()), b["name"], b["value"]))
            self._button = None
        elif tag == "form":
            self._form = None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _opener():
    # No proxy (the page is this VM's own loopback) and no redirect followed.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def _origin(url: str) -> tuple:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme, parts.hostname, parts.port


def fill(action: dict, opener=None) -> dict:
    """Fill in and send the approved form: {"outcome": "done", "status", "sent"} or {"outcome":
    "refused" | "failed", "why"}. Nothing the page says is passed on."""
    opener = opener or _opener()
    try:
        with opener.open(urllib.request.Request(action["page"], method="GET"), timeout=PAGE_S) as response:
            html = response.read(PAGE_MAX + 1)
    except (OSError, urllib.error.URLError, ValueError):
        return {"outcome": "failed", "why": "page-silent"}
    if len(html) > PAGE_MAX:
        return {"outcome": "failed", "why": "page-silent"}
    parser = Forms()
    try:
        parser.feed(html.decode("utf-8", "replace"))
        parser.close()
    except Exception:  # noqa: BLE001 - a page that cannot be read has no form
        return {"outcome": "refused", "why": "form-not-found"}
    found = [(f, b) for f in parser.forms for b in f["buttons"] if b[0] == action["press"]]
    if len(found) != 1:
        return {"outcome": "refused", "why": "form-not-found"}
    form, (_, button_name, button_value) = found[0]
    names = [f["name"] for f in action["fields"]]
    if any(form["fields"].get(n) not in TEXT_TYPES for n in names):
        return {"outcome": "refused", "why": "field-missing"}
    target = urllib.parse.urljoin(action["page"], form["action"] or action["page"])
    if _origin(target) != _origin(action["page"]) or form["method"] not in ("get", "post"):
        return {"outcome": "refused", "why": "form-elsewhere"}
    pairs = [(f["name"], f["value"]) for f in action["fields"]]
    if button_name:
        pairs.append((button_name, button_value))
    body = urllib.parse.urlencode(pairs).encode("ascii")
    if form["method"] == "post":
        request = urllib.request.Request(target, data=body, method="POST",
                                         headers={"Content-Type": "application/x-www-form-urlencoded"})
    else:
        split = urllib.parse.urlsplit(target)
        request = urllib.request.Request(urllib.parse.urlunsplit(split._replace(query=body.decode("ascii"))), method="GET")
    try:
        with opener.open(request, timeout=PAGE_S) as response:
            status = response.status
    except urllib.error.HTTPError as exc:
        status = exc.code
    except (OSError, urllib.error.URLError, ValueError):
        return {"outcome": "failed", "why": "page-silent"}
    return {"outcome": "done", "status": int(status), "sent": names}


# --- the user's approval: Ed25519 (RFC 8032), verified in pure Python (the VM has no package for it) ---------

_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _recover_x(y: int, sign: int) -> int | None:
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P:
        return None
    return _P - x if (x & 1) != sign else x


def _point(raw: bytes):
    """A point from its 32-byte encoding (extended coordinates), or None when it is not one."""
    y = int.from_bytes(raw, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def _add(p, q):
    a = (p[1] - p[0]) * (q[1] - q[0]) % _P
    b = (p[1] + p[0]) * (q[1] + q[0]) % _P
    c = 2 * p[3] * q[3] * _D % _P
    d = 2 * p[2] * q[2] % _P
    e, f, g, h = b - a, d - c, d + c, b + a
    return e * f % _P, g * h % _P, f * g % _P, e * h % _P


def _times(n: int, p):
    q = (0, 1, 1, 0)
    while n:
        if n & 1:
            q = _add(q, p)
        p = _add(p, p)
        n >>= 1
    return q


def _same(p, q) -> bool:
    return (p[0] * q[2] - q[0] * p[2]) % _P == 0 and (p[1] * q[2] - q[1] * p[2]) % _P == 0


_BASE = _point((4 * pow(5, _P - 2, _P) % _P).to_bytes(32, "little"))


def weak_key(raw) -> bool:
    """Whether a public key is not one to trust (Part K's second fix round, L1): not 32 bytes, not the
    encoding of a point, or a point of small order (eight times it is the identity: the eight such
    points, the identity and the order-2 point among them), for which a signature of any message can
    be made without a private key."""
    point = _point(raw) if isinstance(raw, (bytes, bytearray)) and len(raw) == 32 else None
    return point is None or _same(_times(8, point), (0, 1, 1, 0))


def verify(public: bytes, message: bytes, signature: bytes) -> bool:
    """Whether `signature` is `public`'s Ed25519 signature of `message` (RFC 8032, 5.1.7), by a key
    that is not weak (`weak_key`: stricter than RFC 8032, which lets a small-order key pass)."""
    if len(public) != 32 or len(signature) != 64:
        return False
    a, r = _point(public), _point(signature[:32])
    s = int.from_bytes(signature[32:], "little")
    if a is None or r is None or s >= _L or weak_key(public):
        return False
    h = int.from_bytes(hashlib.sha512(signature[:32] + public + message).digest(), "little") % _L
    return _same(_times(s, _BASE), _add(r, _times(h, a)))


def approval_message(action: dict, hashed: str) -> bytes:
    """What the page's server signs when the user presses Do it once on the card."""
    return f"approve|{action['card']}|{hashed}|{action['lapses_at']}".encode("ascii")


def approval_key(path: str = APPROVAL_KEY_FILE) -> bytes | None:
    """The page's public key the seed put here, or None (no file, "none", not a key, or a weak one)."""
    try:
        with open(path, encoding="ascii") as f:
            text = f.read(200).strip()
    except (OSError, UnicodeError):
        return None
    return bytes.fromhex(text) if _PUBLIC.fullmatch(text) and not weak_key(bytes.fromhex(text)) else None


def approved(action: dict, hashed: str, approval, key: bytes | None) -> str | None:
    """Why the approval does not hold (a word of WHY), or None when the page's key signed this action."""
    if key is None or weak_key(key):
        return "no-approval-key"
    if not (isinstance(approval, str) and _SIGNATURE.fullmatch(approval)):
        return "not-approved"
    return None if verify(key, approval_message(action, hashed), bytes.fromhex(approval)) else "not-approved"


def act(action, hashed, ran: Ran, opener=None, *, approval=None, key: bytes | None = None) -> dict:
    """The gate here, then the action: the reply's fields but its kind (vm_agent.py adds that)."""
    card = action.get("card") if isinstance(action, dict) else None
    card = card if isinstance(card, str) and _CARD.fullmatch(card) else None
    base = {"card": card, "hash": hashed if isinstance(hashed, str) and _HASH.fullmatch(hashed) else None}
    problem = shape_problem(action)
    if problem:
        return {**base, "outcome": "refused", "why": problem}
    if base["hash"] is None or digest(action) != hashed:
        return {**base, "outcome": "refused", "why": "hash-differs"}
    problem = approved(action, hashed, approval, key)
    if problem:
        return {**base, "outcome": "refused", "why": problem}
    try:
        first = ran.take(card)
    except OSError:
        # A card that cannot be written down first is not run (it could run again after a restart).
        return {**base, "outcome": "refused", "why": "not-recorded"}
    if not first:
        return {**base, "outcome": "refused", "why": "run-before"}
    return {**base, **fill(action, opener)}
