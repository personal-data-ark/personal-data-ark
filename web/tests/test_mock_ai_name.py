"""The caller the demo's mock AI signs in as, named "Mock AI" on the demo page (DR-396): the names the page is given,
the one compose file that says the mock AI is there, and the header's ship, drawn as the README's first picture's."""

from __future__ import annotations

import contextlib
import re
from pathlib import Path

import pytest
import yaml

from demo import narrate
from pda import names
from pda.install import start
from web import server
from web.__main__ import main as web_main

REPO = Path(__file__).resolve().parents[2]
SHOWN = names.load(REPO / "names.example.yaml")


def test_the_mock_ais_caller_is_named_mock_ai_only_beside_its_connector():
    assert server.MOCK_AI_CALLER == narrate.CALLER
    beside = server.page_names(SHOWN, mock_ai=True)
    assert beside["callers.claude"] == "Mock AI" and beside["demo.mock_ai"] == "claude"
    plain = server.page_names(SHOWN)
    assert plain["callers.claude"] == "Claude" and "demo.mock_ai" not in plain


@pytest.mark.parametrize("said,demo_local,named", [("1", True, "Mock AI"), ("1", False, "Claude"), ("", True, "Claude")])
def test_the_server_names_it_on_the_demo_page_alone(said, demo_local, named, monkeypatch, tmp_path):
    """`python -m web serve` with compose's variable: the demo page takes it, any other page does not."""
    kept = {}

    def stop(address, config):
        kept.update(config.names)
        raise ValueError("stopped before it serves")

    monkeypatch.setattr(server, "PageServer", stop)
    monkeypatch.setattr("web.__main__.check_gateway", lambda *a, **k: None)
    monkeypatch.setattr("store.db.connect_service", lambda *a, **k: contextlib.nullcontext())
    monkeypatch.setattr("web.__main__.check_target", lambda *a, **k: None)
    monkeypatch.setenv("PDA_PAGE_MOCK_AI", said)
    monkeypatch.setenv("PDA_PAGE_GATEWAY", "http://gateway-for-page:7411" if demo_local else "")
    args = ["serve", "--mode", "demo", "--names", str(REPO / "names.example.yaml"), "--approval-key-dir", str(tmp_path)]
    assert web_main([*args, "--demo-local"] if demo_local else [*args, "--dev"]) == 2
    assert kept["callers.claude"] == named


def test_only_the_mock_ais_connector_says_so_in_compose():
    said = {}
    for path in sorted((REPO / "deploy").glob("compose*.yaml")):
        if "PDA_PAGE_MOCK_AI" in path.read_text(encoding="utf-8"):
            said[path.name] = path
    assert list(said) == [Path(start.CONNECTOR_DEV).name], "never Funnel's, where Claude itself signs in"
    page = yaml.safe_load(said[Path(start.CONNECTOR_DEV).name].read_text(encoding="utf-8"))["services"]["page"]
    assert page == {"environment": {"PDA_PAGE_MOCK_AI": "1"}}


def test_the_headers_ship_is_the_readmes():
    picture = (REPO / "docs" / "images" / "ark-intro.svg").read_text(encoding="utf-8")
    mark = (REPO / "web" / "app" / "src" / "components" / "ArkMark.svelte").read_text(encoding="utf-8")
    for shape in re.findall(r' d="([^"]+)"', mark):
        assert f'd="{shape}"' in picture
    assert 'x="24" y="48" width="72" height="16" rx="5"' in mark and 'x="24" y="48" width="72" height="16" rx="5"' in picture
