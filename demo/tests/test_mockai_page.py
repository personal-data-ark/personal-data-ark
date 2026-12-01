"""The mock AI's page itself (demo/mockai/; docs/designs/mock-ai-page.md, sections 2 and 6; DR-331): served with the
server's headers, held to its Content-Security-Policy (no inline script, style or handler), an answer put in the page
as text alone (no markup sink anywhere in its script), nothing on a timer, and every element its script names
present. The browser half (the page driven in a real browser, a planted `<script>` shown as text) waits for the
real-browser job of docs/designs/browser-sign-in-test.md."""

from __future__ import annotations

import re
from html.parser import HTMLParser

import pytest

from demo import mockai
from demo.tests.test_mockai import Client, page  # noqa: F401 (the fixture)

HTML = (mockai.STATIC / "index.html").read_text(encoding="utf-8")
JS = (mockai.STATIC / "mockai.js").read_text(encoding="utf-8")
CSS = (mockai.STATIC / "mockai.css").read_text(encoding="utf-8")


class _Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids: set[str] = set()
        self.scripts: list[dict] = []
        self.inline_script = False
        self.styles = 0
        self.attributes: list[tuple[str, str, str | None]] = []
        self._in_script = False

    def handle_starttag(self, tag, attrs):
        found = dict(attrs)
        if "id" in found:
            self.ids.add(found["id"])
        for name, value in attrs:
            self.attributes.append((tag, name, value))
        if tag == "script":
            self.scripts.append(found)
            self._in_script = True
        if tag == "style":
            self.styles += 1

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_script = False

    def handle_data(self, data):
        if self._in_script and data.strip():
            self.inline_script = True


def _tags() -> _Tags:
    t = _Tags()
    t.feed(HTML)
    return t


@pytest.mark.parametrize("path,ctype", [("/", "text/html"), ("/mockai.js", "text/javascript"),
                                        ("/mockai.css", "text/css")])
def test_the_page_is_served_with_the_servers_headers_and_no_key(page, path, ctype):  # noqa: F811
    status, headers, body = page.client.raw("GET", path, key=None)
    assert status == 200 and headers["content-type"].startswith(ctype) and body
    for name, value in mockai.HEADERS.items():
        assert headers[name.lower()] == value, name


def test_only_the_pages_own_files_are_served(page):  # noqa: F811
    for path in ("/index.html", "/../mockai.py", "/mockai/mockai.js", "/%2e%2e/mockai.py", "/favicon.ico"):
        assert page.client.raw("GET", path, key=None)[0] == 404, path


def test_the_page_holds_to_its_content_security_policy():
    t = _tags()
    assert t.scripts == [{"src": "/mockai.js", "defer": None}] and not t.inline_script and t.styles == 0
    assert not [a for a in t.attributes if a[1] == "style" or a[1].startswith("on")], "no inline style or handler"
    assert not [a for a in t.attributes if a[1] in ("href", "src") and a[2] and "//" in a[2]], "nothing from away"
    assert "<form" not in HTML.lower(), "no form: its writes are fetch() calls (DR-307)"


def test_an_answer_is_put_in_the_page_as_text_alone():
    code = re.sub(r"//[^\n]*", "", JS)
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                 "createContextualFragment", "DOMParser", "srcdoc"):
        assert sink not in code, sink
    assert "textContent" in code and "createTextNode" in code


def test_nothing_on_the_page_runs_on_a_timer():
    code = re.sub(r"//[^\n]*", "", JS)
    for timer in ("setInterval", "setTimeout", "requestAnimationFrame", "EventSource", "WebSocket"):
        assert timer not in code, timer


def test_every_element_its_script_names_is_on_the_page():
    named = set(re.findall(r'\$\("([a-z-]+)"\)', JS))
    assert named and named <= _tags().ids, named - _tags().ids


def test_its_script_sends_the_servers_key_header_and_no_cookie():
    assert f'const KEY_HEADER = "{mockai.KEY_HEADER}";' in JS
    assert 'credentials: "omit"' in JS and "document.cookie" not in JS
    assert "localStorage" not in JS, "the key is kept for this tab alone (sessionStorage)"


def test_each_mark_carries_its_word_not_colour_alone():
    assert 'content: " [" attr(data-kind) "]"' in CSS
    assert "span.dataset.kind = kind" in JS and 'aria-label' in JS


def test_the_page_names_the_arks_pages_as_the_user_sees_them():
    for word in ("Domains", "Approvals", "Open sign-ins", "Allow", "Sign in", "Sign out", "Stop the mock AI"):
        assert word in HTML, word
