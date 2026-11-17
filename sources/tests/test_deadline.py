"""The calendar download's one wall-clock deadline holds over the connect, the TLS handshake, the
headers and the body: a local server on 127.0.0.1 that answers a byte at a time (well inside the
per-read timeout) is cut off at the deadline. No outside network."""

from __future__ import annotations

import socket
import ssl
import threading
import time

import pytest

from sources import config
from sources.calendar_ics import pipeline

DEADLINE = 1.5


class Trickler:
    """A server on 127.0.0.1 that holds a connection open by sending a byte every `every` seconds:
    nothing at all (`silent`, so the client's handshake waits), or, after the TLS handshake, the
    status line and then header bytes (`headers`) or a body that never completes (`body`)."""

    def __init__(self, mode: str, tls_dir=None, every: float = 0.2, lasts: float = 8.0):
        self.mode, self.every, self.lasts = mode, every, lasts
        self.stop = threading.Event()
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.context = None
        if tls_dir is not None:
            self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.context.load_cert_chain(tls_dir / "server.crt", tls_dir / "server.key")
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        self.sock.settimeout(10)
        try:
            conn, _ = self.sock.accept()
        except OSError:
            return
        end = time.monotonic() + self.lasts
        try:
            if self.mode == "silent":
                self.stop.wait(self.lasts)
                return
            conn = self.context.wrap_socket(conn, server_side=True)
            conn.settimeout(5)
            data = b""
            while b"\r\n\r\n" not in data:
                data += conn.recv(4096)
            head = b"HTTP/1.1 200 OK\r\n"
            if self.mode == "body":
                head += b"Content-Type: text/calendar\r\nContent-Length: 100000\r\n\r\nBEGIN:VCALENDAR\r\n"
            conn.sendall(head)
            while time.monotonic() < end and not self.stop.is_set():
                conn.sendall(b"x")
                self.stop.wait(self.every)
        except OSError:
            pass
        finally:
            conn.close()

    def close(self):
        self.stop.set()
        self.sock.close()
        self.thread.join(5)


def _read(port: int, ca_file) -> float:
    context = ssl.create_default_context(cafile=str(ca_file))
    watch = pipeline.Deadline(DEADLINE)
    opener = pipeline.build_opener(deadline=watch, vet=lambda host, port, resolver: "127.0.0.1", context=context)
    source = config.CalendarSource("slow", url=f"https://localhost:{port}/feed.ics")
    started = time.monotonic()
    with pytest.raises(config.SourceError) as caught:
        pipeline.read_source(source, opener=opener)
    elapsed = time.monotonic() - started
    assert "localhost" not in str(caught.value), "the address is never repeated"
    return elapsed


@pytest.mark.parametrize("mode", ["silent", "headers", "body"])
def test_a_trickling_server_is_cut_off_at_the_deadline(certs, monkeypatch, mode):
    monkeypatch.setattr(pipeline, "DEADLINE", DEADLINE)
    server = Trickler(mode, certs / "tls")
    try:
        elapsed = _read(server.port, certs / "ca" / "ca.crt")
    finally:
        server.close()
    # Each byte comes well inside the 30-second read timeout: only the deadline ends it.
    assert elapsed < DEADLINE + 2.5, f"{mode}: the download lasted {elapsed:.1f} s"


def test_the_deadline_is_worded_as_such(certs, monkeypatch):
    monkeypatch.setattr(pipeline, "DEADLINE", DEADLINE)
    server = Trickler("body", certs / "tls")
    try:
        context = ssl.create_default_context(cafile=str(certs / "ca" / "ca.crt"))
        # The opener's own deadline a little past the one read_source starts after it (made a moment later), so
        # the socket's timeout never falls before read_source's deadline on a slow machine (CI, stage L).
        opener = pipeline.build_opener(deadline=pipeline.Deadline(DEADLINE + 0.5),
                                       vet=lambda host, port, resolver: "127.0.0.1", context=context)
        with pytest.raises(config.SourceError, match="longer than"):
            pipeline.read_source(config.CalendarSource("slow", url=f"https://localhost:{server.port}/x.ics"),
                                 opener=opener)
    finally:
        server.close()


def test_a_deadline_already_passed_refuses_any_step():
    ticks = iter([0.0, 10.0])
    watch = pipeline.Deadline(5, clock=lambda: next(ticks))
    with pytest.raises(TimeoutError):
        watch.left()


def test_a_name_lookup_that_hangs_is_cut_off_at_the_deadline(monkeypatch):
    monkeypatch.setattr(pipeline, "DEADLINE", DEADLINE)
    released = threading.Event()

    def hangs(host, port):
        released.wait(10)
        return ["203.0.113.14"]

    started = time.monotonic()
    try:
        with pytest.raises(config.SourceError, match="longer than"):
            pipeline.read_source(config.CalendarSource("slow", url="https://calendar.example.org/x.ics"), resolver=hangs)
    finally:
        released.set()
    assert time.monotonic() - started < DEADLINE + 1.5, "the lookup counts against the one deadline"
