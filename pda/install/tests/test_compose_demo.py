"""INS-20: the demo publishes nothing but on loopback (docs/designs/install.md, section 10). `docker compose config`
of every line `start` can make (each answer combination of section 5.5, Funnel's among them since Part 6.1): every
published port's host_ip is 127.0.0.1, the demo page (Part 3.1) publishes the page's server and nothing else, Funnel's
node publishes nothing (it is reached through Tailscale), and no line holds both connector overrides. `config`
renders the files and starts nothing; it is
asked under the tests' project name, never `ark-demo`. Like the repository's other compose-config tests it needs the
docker command (no engine), so with the stand-in that always fails it fails as they do."""

from __future__ import annotations

import itertools
import json
import subprocess
from pathlib import Path

import pytest

from pda.install import start
from store import testing

REPO = Path(__file__).resolve().parents[3]
LINES = [{"machine.assistant": a, "tour.mock_ai": m, "demo.page": p, "connect.funnel": f}
         for a, m, p, f in itertools.product(("model", "standin", "none"), (True, False), (True, False), (False, True))]


@pytest.mark.parametrize("chosen", LINES, ids=lambda c: f"{c['machine.assistant']}-mock{int(c['tour.mock_ai'])}"
                                                        f"-page{int(c['demo.page'])}-funnel{int(c['connect.funnel'])}")
def test_every_line_start_makes_publishes_on_loopback_alone(chosen):
    ln = start.line(chosen)
    assert len([f for f in ln.files if f in start.CONNECTOR_OVERRIDES]) <= 1
    # with Funnel the dev connector is never in the line: the mock AI's connector publishes nothing then
    chosen = {**chosen, "tour.mock_ai": chosen["tour.mock_ai"] and not chosen["connect.funnel"]}
    command = ["docker", *ln.compose("ark-test"), "config", "--format", "json"]   # with --profile demo
    found = subprocess.run(command, capture_output=True, text=True, timeout=120, cwd=REPO, env=testing.TestStore().env,
                           stdin=subprocess.DEVNULL)
    assert found.returncode == 0, found.stderr
    services = json.loads(found.stdout)["services"]
    published = [(name, p) for name, s in services.items() for p in (s.get("ports") or []) if p.get("published")]
    assert all(p.get("host_ip") == "127.0.0.1" for _, p in published), published
    # the dev connector, for the mock AI, and the demo page: nothing else publishes
    assert sorted(name for name, _ in published) == sorted(
        [n for n, on in (("connector", chosen["tour.mock_ai"]), ("page", chosen["demo.page"])) if on])
    if chosen["demo.page"]:
        page = services["page"]
        assert [p["target"] for name, p in published if name == "page"] == [8080]
        assert set(page["networks"]) == {"store", "gateway-page", "page-demo"}
        assert page["environment"]["PDA_PAGE_DEMO_LOCAL"] == "1"
        assert page["environment"]["PDA_PAGE_DEMO_PEER"] == "gateway"          # its one peer (DR-195)
        # its approval key in memory, never the page's volume (DR-197); the gateway's token still mounted
        targets = {v["target"]: v for v in page.get("volumes") or []}
        assert "/var/lib/pda-page-approval" not in targets
        assert targets["/run/pda-gateway-page"]["source"].endswith("gateway-page-token")
        assert any(t.startswith("/var/lib/pda-page-approval:") for t in page["tmpfs"]) and "/tmp" in page["tmpfs"]
