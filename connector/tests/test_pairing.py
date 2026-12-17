"""The enrolment window bound to the user (stage I's step 0, DR-42): the sign-in page asks for the
pairing code the user's page shows before any consent card is raised, so an outside poller cannot
take the window's one card. Made-up values only."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from connector.tests.conftest import CALLBACK, CLIENT, authorize, pkce, sign_in, until


def _form(page: str) -> dict:
    return dict(re.findall(r'<input type=hidden name=([a-z_]+) value="([^"]*)">', page))


def test_a_sign_in_without_the_pairing_code_gets_the_form_and_raises_nothing(running):
    _, challenge = pkce()
    first = authorize(running, challenge=challenge, pairing=None)
    assert first.status_code == 302
    where = urlparse(first.headers["location"])
    assert where.path == "/authorize/pair" and "again" not in parse_qs(where.query)
    assert running.link.consents == [] and running.link.window == 300
    form = running.http.get(where.path + "?" + where.query)
    assert form.status_code == 200 and "name=pairing" in form.text and "method=post action=/authorize" in form.text
    fields = _form(form.text)
    assert fields["client_id"] == CLIENT and fields["redirect_uri"] == CALLBACK and fields["code_challenge"] == challenge
    assert form.headers["x-frame-options"] == "DENY" and form.headers["referrer-policy"] == "same-origin"
    # The owner is told to pair only a sign-in they started themselves, in this tab (security review)
    assert "from your own Claude settings, in this browser tab" in form.text and "someone sent you" in form.text
    assert running.link.refusals == []          # the form's first showing is not a refusal


def test_the_form_sends_the_request_back_with_the_code_and_the_card_shows_it(running):
    _, challenge = pkce()
    where = urlparse(authorize(running, challenge=challenge, pairing=None).headers["location"])
    fields = _form(running.http.get(where.path + "?" + where.query).text)
    sent = running.http.post("/authorize", data={**fields, "pairing": "2468 1357"},
                             headers={"Origin": running.public})
    assert sent.status_code == 302 and "/authorize/wait?" in sent.headers["location"], sent.text
    assert len(running.link.consents) == 1 and running.link.consents[0]["pairing"] == "2468 1357"
    assert running.link.window == 0             # the window's one card took it


def browser_origin(policy: str, page: str, target: str) -> str:
    """The `Origin` a browser sends with a form's POST from `page` to `target`, under the page's
    `Referrer-Policy` (the Fetch standard, "append a request Origin header", for a request whose mode
    is not cors): what the earlier tests set by hand, worked out the way a browser does."""
    if policy == "no-referrer":
        return "null"
    if policy == "same-origin":
        return page if page == target else "null"
    if policy in ("no-referrer-when-downgrade", "strict-origin", "strict-origin-when-cross-origin", ""):
        return "null" if page.startswith("https:") and target.startswith("http:") else page
    return page


def test_the_form_posted_as_a_browser_posts_it_reaches_the_card(running):
    """The demo's first install (Windows, Edge): every pairing code got a bare 403. The form was served
    with `Referrer-Policy: no-referrer`, under which a browser posts it with `Origin: null`, and the
    guard refuses that origin before /authorize reads the code. The tests above set the connector's
    own origin by hand, which no browser sent. Now the post carries the origin the form's own policy
    gives it, and reaches the card."""
    _, challenge = pkce()
    where = urlparse(authorize(running, challenge=challenge, pairing=None).headers["location"])
    form = running.http.get(where.path + "?" + where.query)
    origin = browser_origin(form.headers["referrer-policy"], running.public, running.public)
    assert origin == running.public
    sent = running.http.post("/authorize", data={**_form(form.text), "pairing": running.link.pairing},
                             headers={"Origin": origin})
    assert sent.status_code == 302 and "/authorize/wait?" in sent.headers["location"], sent.text
    assert len(running.link.consents) == 1


def test_a_post_with_origin_null_is_still_refused(running):
    """The guard is unchanged: `Origin: null` (a sandboxed frame, or a page under `no-referrer`) is not
    the connector's, and gets the bare 403 before any route, so the fix is the form's policy alone."""
    _, challenge = pkce()
    where = urlparse(authorize(running, challenge=challenge, pairing=None).headers["location"])
    fields = _form(running.http.get(where.path + "?" + where.query).text)
    refused = running.http.post("/authorize", data={**fields, "pairing": running.link.pairing},
                                headers={"Origin": browser_origin("no-referrer", running.public, running.public)})
    assert refused.status_code == 403 and refused.text == ""
    assert running.link.consents == [] and running.link.window == 300


def test_the_waiting_page_says_where_the_card_waits(running):
    """The demo's first install: after the code, the waiting page said only "on their own page", and the owner went
    looking for the card. It now names Approvals, says to check the code matches the card's, and to allow it there
    (DR-321); the code is still shown, escaped, and the page still refreshes itself."""
    _, challenge = pkce()
    where = urlparse(authorize(running, challenge=challenge, pairing=None).headers["location"])
    fields = _form(running.http.get(where.path + "?" + where.query).text)
    sent = running.http.post("/authorize", data={**fields, "pairing": running.link.pairing},
                             headers={"Origin": running.public})
    waiting = running.http.get(sent.headers["location"])
    assert waiting.status_code == 200 and "<h1>Waiting for approval</h1>" in waiting.text
    assert "go to Approvals" in waiting.text and "this same code" in waiting.text and "allow it there" in waiting.text
    assert "class=code>" in waiting.text and 'http-equiv="refresh"' in waiting.text
    assert waiting.headers["cache-control"] == "no-store" and waiting.headers["x-frame-options"] == "DENY"


def test_a_wrong_code_raises_nothing_counts_and_leaves_the_window_open(running):
    _, challenge = pkce()
    for typed in ("13579913", "", "x" * 40):
        wrong = authorize(running, challenge=challenge, pairing=typed)
        where = urlparse(wrong.headers["location"])
        assert wrong.status_code == 302 and where.path == "/authorize/pair"
        assert parse_qs(where.query)["again"] == ["1"]
    assert "did not match" in running.http.get(where.path + "?" + where.query).text
    assert running.link.consents == [] and running.link.window == 300
    assert until(lambda: [w for w, _ in running.link.refusals].count("authorize-pairing") == 3)
    assert running.built.door.refusals.count() == 3        # toward the spike close
    assert sign_in(running)["access_token"]                # the user's own sign-in still goes through


def test_an_outside_poller_cannot_take_the_window_from_the_user(running):
    """Part H's finding: polling /authorize with claude.ai's public client id took the window's only
    card the moment the user opened it. Without the code, a poller raises nothing at all."""
    _, challenge = pkce()
    for _ in range(12):
        assert "/authorize/pair" in authorize(running, challenge=challenge, pairing=None).headers["location"]
    assert running.link.consents == [] and running.link.window == 300
    assert sign_in(running)["access_token"]
    assert len(running.link.consents) == 1


def test_the_form_escapes_what_the_request_carried(running):
    query = "/authorize/pair?state=%22%3E%3Cscript%3Ealert(1)%3C%2Fscript%3E&client_id=x&other=%3Cb%3E"
    found = running.http.get(query)
    assert "<script>" not in found.text and "&lt;script&gt;" in found.text
    assert "other" not in found.text                       # only the request's own fields are carried


def test_a_pairing_code_in_a_get_query_is_not_read(running):
    """Part I's review: the code was accepted on a GET's query too (browser history, a proxy's log, a
    referrer). Now only the pairing form's post carries it: a GET with the right code in its query
    is shown the form, as if it carried none, and nothing is raised or counted."""
    _, challenge = pkce()
    params = {"response_type": "code", "client_id": CLIENT, "redirect_uri": CALLBACK, "state": "st-1",
              "resource": running.public + "/mcp", "code_challenge": challenge, "code_challenge_method": "S256",
              "pairing": running.link.pairing}
    got = running.http.get("/authorize", params=params)
    where = urlparse(got.headers["location"])
    assert got.status_code == 302 and where.path == "/authorize/pair" and "again" not in parse_qs(where.query)
    assert "pairing" not in parse_qs(where.query)                     # not carried into the form either
    assert running.link.consents == [] and running.link.window == 300 and running.link.refusals == []
    posted = running.http.post("/authorize", data=params)
    assert posted.status_code == 302 and "/authorize/wait?" in posted.headers["location"]


def test_the_fifth_wrong_code_closes_the_window_and_the_right_one_then_finds_it_shut(running):
    """The window's count of wrong codes (the gateway's, mirrored by the fake link): after it, the
    sign-in page is the fixed shut page."""
    _, challenge = pkce()
    for k in range(5):
        wrong = authorize(running, challenge=challenge, pairing=str(11111111 + k))
        assert urlparse(wrong.headers["location"]).path == "/authorize/pair"
    assert running.link.window == 0
    late = authorize(running, challenge=challenge)
    assert urlparse(late.headers["location"]).path == "/authorize/shut" and running.link.consents == []


def test_the_guides_drawing_of_the_pairing_form_says_what_the_form_says():
    """DR-388: "Connect your actual AI" draws the sign-in tab's question before it is asked (web/app/src/lib/connect.js
    `ASK`); its heading and its button must be the connector's own pairing form's words."""
    from pathlib import Path

    from connector import app

    page = (Path(__file__).resolve().parents[2] / "web" / "app" / "src" / "lib" / "connect.js").read_text(encoding="utf-8")
    found = re.search(r"export const ASK = \{ heading: '([^']+)', button: '([^']+)' \};", page)
    assert found, "connect.js draws the pairing form's question"
    heading, button = found.groups()
    assert f"<h1>{heading}</h1>" in app.PAIRING
    assert f"<button>{button}</button>" in app.PAIRING
