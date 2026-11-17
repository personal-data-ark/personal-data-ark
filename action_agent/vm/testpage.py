#!/usr/bin/env python3
"""The made-up test page (stage K, S6, DR-66): a plain HTML form, served inside the action agent's VM
on the VM's own loopback, for the demo action to fill in. Nothing real is behind it: it signs no one
up and sends nothing anywhere.

    python3 testpage.py [--port 7463]

    GET  /form    a made-up sign-up form: full_name, email, phone, message, and a "Send" button
    POST /form    the form's answer: 200 and a fixed thank-you page when every field is one of the
                  form's and none is too long, else 400. Nothing is kept: the server counts the
                  answers it took (GET /count, a number), never what they said.

Run by systemd in the VM as a user of its own (DynamicUser), listening on 127.0.0.1 alone, so only
programs inside the VM reach it. Standard library alone.
"""

from __future__ import annotations

import argparse
import html
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl

PORT = 7463
FIELDS = ("full_name", "email", "phone", "message")
MOST = 200
BODY_MAX = 4096
FORM = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>A made-up form</title></head>
<body>
<h1>A made-up sign-up form</h1>
<p>This page is a test page inside the action agent's VM. Nothing is signed up and nothing is sent.</p>
<form action="/form" method="post">
  <label>Full name <input type="text" name="full_name"></label>
  <label>Email <input type="email" name="email"></label>
  <label>Phone <input type="tel" name="phone"></label>
  <label>Message <textarea name="message"></textarea></label>
  <button type="submit" name="send" value="1">Send</button>
</form>
</body></html>
"""
THANKS = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Thank you</title></head>
<body><h1>Thank you</h1><p>The made-up form was received ({count} so far).</p></body></html>
"""


class Page(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address):
        self.count = 0
        self.lock = threading.Lock()
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server: Page
    timeout = 10

    def log_message(self, fmt, *args):  # nothing: nothing of an answer is kept
        pass

    def _send(self, status: int, body: str, kind: str = "text/html; charset=utf-8") -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/form":
            return self._send(200, FORM)
        if self.path == "/count":
            return self._send(200, str(self.server.count), "text/plain; charset=utf-8")
        return self._send(404, "<p>Not here.</p>")

    def do_POST(self):
        if self.path != "/form":
            return self._send(404, "<p>Not here.</p>")
        try:
            length = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            length = -1
        if not 0 <= length <= BODY_MAX:
            return self._send(413, "<p>Too long.</p>")
        try:
            pairs = parse_qsl(self.rfile.read(length).decode("utf-8"), keep_blank_values=True, strict_parsing=True)
        except (UnicodeDecodeError, ValueError):
            return self._send(400, "<p>Not a form's answer.</p>")
        given = [k for k, _ in pairs if k != "send"]
        if not given or len(set(given)) != len(given) or any(k not in FIELDS for k in given) \
                or any(len(v) > MOST for _, v in pairs):
            return self._send(400, "<p>Not this form's answer.</p>")
        with self.server.lock:
            self.server.count += 1
            count = self.server.count
        return self._send(200, THANKS.format(count=html.escape(str(count))))


def serve(port: int = PORT, host: str = "127.0.0.1") -> Page:
    if host != "127.0.0.1":
        raise ValueError("the test page listens on the VM's loopback alone")
    return Page((host, port))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The made-up test page, inside the action agent's VM.")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args(argv)
    serve(args.port).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
