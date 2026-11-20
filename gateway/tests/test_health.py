"""`python -m gateway health`: the running gateway's health from its local listener, inside its container, as the
demo installer reads it through `docker compose exec -T gateway` (docs/designs/install.md, section 5.5). The
served database's mark and nothing else of what it serves; no answer is `{"ok": false}`, exit 1. No store here:
the health route never touches one."""

from __future__ import annotations

import json
import threading

import pytest

from gateway import __main__ as gateway_main
from gateway import api


@pytest.fixture
def listening(tmp_path):
    def make(mode: str):
        token_file = tmp_path / "run" / "local.token"
        server = api.LocalListener(("127.0.0.1", 0), None, api.make_token(token_file), None, mode=mode)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        made.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}", token_file

    made = []
    yield make
    for server in made:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("mode", ["demo", "own", "unmarked"])
def test_health_prints_the_served_mode(mode, listening, capsys):
    url, token_file = listening(mode)
    assert gateway_main.main(["health", "--api", url, "--token-file", str(token_file)]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "mode": mode}


def test_without_its_token_or_its_listener_it_says_no_answer(listening, tmp_path, capsys):
    url, token_file = listening("demo")
    wrong = tmp_path / "wrong.token"
    wrong.write_text("not-the-token", encoding="ascii")
    for argv in (["--api", url, "--token-file", str(wrong)], ["--api", url, "--token-file", str(tmp_path / "none")],
                 ["--api", "http://127.0.0.1:9", "--token-file", str(token_file)]):
        assert gateway_main.main(["health", *argv]) == 1
        assert json.loads(capsys.readouterr().out) == {"ok": False}


def test_the_listeners_health_carries_the_mode_and_nothing_more(listening):
    import urllib.request

    url, token_file = listening("demo")
    request = urllib.request.Request(url + "/v1/health",
                                     headers={"Authorization": f"Bearer {token_file.read_text().strip()}"})
    with urllib.request.urlopen(request, timeout=10) as answer:
        assert json.loads(answer.read()) == {"ok": True, "mode": "demo"}


@pytest.mark.parametrize("api", ["file:///etc/passwd", "https://127.0.0.1:7410", "http://example.invalid:7410",
                                 "http://10.0.0.5:7410", "ftp://127.0.0.1/x", "not a url"])
def test_the_token_goes_to_loopback_over_http_alone(api, listening, capsys, monkeypatch):
    _, token_file = listening("demo")
    opened = []
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: opened.append(a) or (_ for _ in ()).throw(OSError))
    assert gateway_main.main(["health", "--api", api, "--token-file", str(token_file)]) == 1
    assert json.loads(capsys.readouterr().out) == {"ok": False}
    assert opened == []
