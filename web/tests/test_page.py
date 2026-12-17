"""The page itself: the built files served with the display names in them (escaped), the
manifest named from the names file, nothing outside the built folder served, a plain notice when
the page is not built; and the page's own tests (web/app/tests, run with Node) pass unchanged
under each theme, given the names the loader gives."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from web import server

APP = Path(__file__).resolve().parents[1] / "app"
INDEX = ("<!doctype html><html><head><title>__PDA_APP_TITLE__</title>"
         "<meta name=\"apple-mobile-web-app-title\" content=\"__PDA_SHORT_TITLE__\"></head><body></body></html>")


@pytest.fixture
def built(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(INDEX, encoding="utf-8")
    (dist / "assets" / "app-1a2b.js").write_text("console.log('page')", encoding="utf-8")
    (dist / ".hidden.js").write_text("secret", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("outside", encoding="utf-8")
    return dist


def test_the_page_carries_the_names_of_the_theme(make_page, theme, built):
    client = make_page(theme, dist=built)
    html = client.get("/").body.decode()
    assert f"<title>{theme['app.title']}</title>" in html and theme["app.short_title"] in html
    assert "__PDA_" not in html
    session = client.get("/api/session").json
    assert session["names"] == server.page_names(theme) and "assistant.persona" not in session["names"]
    assert session["names"]["pages.errands"] == theme["pages.errands"]
    manifest = client.get("/manifest.webmanifest")
    assert manifest.headers["content-type"] == "application/manifest+json"
    data = json.loads(manifest.body)
    assert (data["name"], data["short_name"], data["display"], data["start_url"]) == (
        theme["app.title"], theme["app.short_title"], "standalone", "/")
    assert {i["purpose"] for i in data["icons"]} == {"any", "maskable"}


def test_names_are_escaped_into_the_page(make_page, theme, built):
    names = {**server.page_names(theme), "app.title": "Fern & Gravel's"}
    client = make_page(theme, dist=built, names=names)
    assert "<title>Fern &amp; Gravel&#x27;s</title>" in client.get("/").body.decode()


def test_only_the_built_files_are_served(make_page, theme, built):
    client = make_page(theme, dist=built)
    asset = client.get("/assets/app-1a2b.js")
    assert asset.status == 200 and "immutable" in asset.headers["cache-control"]
    assert asset.headers["content-type"].startswith("text/javascript")
    for path in ("/../outside.txt", "/assets/../../outside.txt", "/%2e%2e/outside.txt", "/.hidden.js",
                 "/assets\\..\\..\\outside.txt", "/nothing.js", "/index.html/x"):
        assert client.get(path).status == 404, path


def test_an_unbuilt_page_says_how_to_build_it(make_page, theme, tmp_path):
    client = make_page(theme, dist=tmp_path / "nothing-here")
    reply = client.get("/")
    assert reply.status == 503 and b"npm run build" in reply.body
    assert client.get("/api/session").status == 200, "the API works without the built page"


SKIP_NODE_VARIABLE = "PDA_SKIP_NODE_TESTS"  # set to 1 to skip the page's own tests knowingly


def run_page_tests(names_json: Path) -> subprocess.CompletedProcess:
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    return subprocess.run([npm, "test"], cwd=APP, capture_output=True, text=True, timeout=200,
                          env={**os.environ, "PDA_TEST_NAMES": str(names_json)})


def test_the_pages_own_tests_pass_unchanged_under_each_theme(theme, tmp_path):
    """P9: the Svelte page's tests take the display names from the loader (as /api/session would
    hand them over) and pass with the plain default and with the lighthouse theme alike."""
    if not (shutil.which("npm") or shutil.which("npm.cmd")) or not (APP / "node_modules").is_dir():
        if os.environ.get(SKIP_NODE_VARIABLE) == "1":
            pytest.skip(f"the page's Node packages are not installed and {SKIP_NODE_VARIABLE}=1")
        pytest.fail("npm or the page's Node packages are missing, so the page's own tests cannot run: "
                    f"run npm ci in web/app, or set {SKIP_NODE_VARIABLE}=1 to skip them knowingly")
    names_json = tmp_path / "names.json"
    names_json.write_text(json.dumps(server.page_names(theme)), encoding="utf-8")
    result = run_page_tests(names_json)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
    assert "failed" not in result.stdout.lower().replace("0 failed", "")


def test_the_guides_list_of_ais_that_sign_in_is_the_connectors():
    """Part J2 (DR-57): "Connect your actual AI" lets an AI go on only when the connector's fixed list of
    clients (connector/oauth.py PROVIDERS) takes it; the page's list must say the same."""
    import re

    from connector import oauth

    text = (APP / "src" / "lib" / "connect.js").read_text(encoding="utf-8")
    found = re.search(r"export const SIGNS_IN = \[([^\]]*)\];", text)
    assert found, "connect.js names the AIs that sign in"
    page = [x.strip().strip("'\"") for x in found.group(1).split(",") if x.strip()]
    connector = ["claude" if p is oauth.CLAUDE_AI else p.name for p in oauth.PROVIDERS]
    assert page == connector == ["claude", "chatgpt"]
