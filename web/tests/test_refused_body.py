"""A refusal sent before the request's body was read reaches the client whole (DR-304). The socket closed with the
body unread sent a reset, which on Windows reached the client before it read the answer about one time in four
(WinError 10053: the fuzz tests' flake). No store: each request is refused before anything is read."""

from __future__ import annotations

from collections import Counter

from pda import names
from web import server
from web.tests.conftest import OWNER, REPO, TODAY, start


def test_a_body_refused_unread_never_loses_its_answer_to_a_reset():
    shown = names.load(REPO / "names.example.yaml")
    config = server.Config(owner=OWNER, names=server.page_names(shown), connect=lambda: None, mode="own",
                           today=TODAY, trusted_peers=("127.0.0.1",), dist=None)
    httpd, client = start(config)
    try:
        answers = Counter()
        for n in range(150):
            size = server.MAX_BODY + 1 + (n % 7) * 9_000          # beyond MAX_BODY: 413 before a byte is read
            try:
                answers[client.request("POST", "/api/errands", raw=b"x" * size).status] += 1
            except OSError as exc:                                # the answer lost to a reset
                answers[type(exc).__name__] += 1
        # a write that is not JSON: refused (415) before its body is read, too
        for _ in range(50):
            try:
                answers[client.request("POST", "/api/errands", raw=b"{}" * 5_000, write_headers=False).status] += 1
            except OSError as exc:
                answers[type(exc).__name__] += 1
        assert answers == {413: 150, 415: 50}, answers
    finally:
        httpd.shutdown()
        httpd.server_close()
