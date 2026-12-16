"""The connector in its container (P4, DR-43), in the tests' project beside the gateway serving the
made-up life: on the `connector` network alone, it reaches the gateway's connector listener and
nothing else (not the store, the page listener, the gateway's other ports, this machine or the
internet); a request without the shared secret is refused there; it publishes nothing, runs
unprivileged on a read-only root, and answers its own paths alone. The local test override
publishes it on 127.0.0.1, where an unsigned MCP request is refused 401. And the compose files put
it on no other network, whichever overrides are added."""

from __future__ import annotations

import json
import subprocess
import urllib.error
import urllib.request

import pytest

from gateway.tests.conftest import life_store, made, test_store  # noqa: F401 - the fixtures
from store import testing

DEPLOY = testing.REPO / "deploy"
CONNECTOR = ["-f", str(DEPLOY / "compose.connector.yaml")]
DEV = ["-f", str(DEPLOY / "compose.connector-dev.yaml")]
ENV = {"PDA_GATEWAY_MODE": "demo"}

PROBE = """
import json, socket, urllib.request, urllib.error
out = {}
def get(url, secret=None):
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + secret} if secret else {})
    try:
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5).status
    except urllib.error.HTTPError as exc:
        return exc.code
    except OSError:
        return "unreachable"
secret = open("/run/pda-connector/secret").read().strip()
out["no_secret"] = get("http://gateway-for-connector:7414/v1/health")
out["wrong_secret"] = get("http://gateway-for-connector:7414/v1/health", "not-the-secret")
out["secret"] = get("http://gateway-for-connector:7414/v1/health", secret)
for name, host, port in (("store", "store", 5432), ("page_listener", "gateway-for-page", 7411),
                         ("gateway_page", "gateway", 7411), ("local", "gateway-for-connector", 7410),
                         ("internet", "example.org", 443), ("machine", "host.docker.internal", 7402),
                         ("page", "page", 7403)):
    try:
        socket.create_connection((host, port), 3).close()
        out[name] = "reached"
    except OSError:
        out[name] = "unreachable"
print(json.dumps(out))
"""

INSIDE = """
import json, urllib.request, urllib.error
def get(path):
    request = urllib.request.Request("http://127.0.0.1:7440" + path, headers={"Host": "ark-connector.invalid"})
    try:
        resp = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5)
        return resp.status, resp.read()[:200].decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()
print(json.dumps({"meta": get("/.well-known/oauth-authorization-server"), "other": get("/admin")}))
"""


def compose(store, *args, files=CONNECTOR, **kwargs):
    return store.compose(*files, *args, env=ENV, **kwargs)


@pytest.fixture(scope="module")
def connector_up(life_store):  # noqa: F811
    compose(life_store, "build", "gateway", "connector", timeout=400)
    try:
        compose(life_store, "up", "-d", "--wait", "gateway", "connector", timeout=300)
        yield life_store
    finally:
        compose(life_store, "rm", "-s", "-f", "-v", "connector", "gateway", timeout=120, check=False)
        # The store's own teardown knows compose.yaml alone: the connector's networks and volumes go here.
        project = life_store.project
        subprocess.run(["docker", "network", "rm", f"{project}_connector", f"{project}_connector-dev"],
                       capture_output=True, timeout=60)
        subprocess.run(["docker", "volume", "rm", f"{project}_connector-secret", f"{project}_connector-state"],
                       capture_output=True, timeout=60)


def test_the_connector_reaches_the_gateways_one_port_and_nothing_else(connector_up):
    out = json.loads(compose(connector_up, "exec", "-T", "connector", "python", "-c", PROBE, timeout=120).stdout)
    assert out["no_secret"] == 401 and out["wrong_secret"] == 401, "a call without the secret is refused"
    assert out["secret"] == 200
    for name in ("store", "page_listener", "gateway_page", "local", "internet", "machine", "page"):
        assert out[name] == "unreachable", name


def test_the_connector_publishes_nothing_runs_unprivileged_and_answers_its_paths_alone(connector_up):
    ports = compose(connector_up, "port", "connector", "7440", check=False)
    assert ports.returncode != 0 or not ports.stdout.strip()
    who = compose(connector_up, "exec", "-T", "connector", "sh", "-c", "id -u; touch /src/x 2>&1 || echo read-only",
                  timeout=60).stdout
    assert who.splitlines()[0] == "10001" and "read-only" in who
    out = json.loads(compose(connector_up, "exec", "-T", "connector", "python", "-c", INSIDE, timeout=60).stdout)
    assert out["meta"][0] == 200 and '"issuer":"https://ark-connector.invalid/"' in out["meta"][1]
    assert out["other"] == [404, ""]


def test_the_local_override_publishes_it_on_the_loopback_where_unsigned_calls_are_refused(connector_up):
    port = connector_up.settings.get("ports.connector_dev")
    compose(connector_up, "up", "-d", "--wait", "connector", files=CONNECTOR + DEV, timeout=300)
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        meta = json.loads(opener.open(f"http://127.0.0.1:{port}/.well-known/oauth-authorization-server",
                                      timeout=10).read())
        assert meta["issuer"] == f"http://127.0.0.1:{port}/" and "registration_endpoint" not in meta
        with pytest.raises(urllib.error.HTTPError) as refused:
            opener.open(urllib.request.Request(f"http://127.0.0.1:{port}/mcp", data=b"{}", method="POST",
                                               headers={"Content-Type": "application/json"}), timeout=10)
        assert refused.value.code == 401
    finally:
        compose(connector_up, "up", "-d", "--wait", "connector", timeout=300, check=False)


def test_the_connector_is_on_no_other_network_whatever_is_added():
    files = ["compose.yaml", "compose.assistant.yaml", "compose.push.yaml", "compose.connector.yaml"]
    command = ["docker", "compose", "-p", "ark-test"]
    for name in files:
        command += ["-f", str(DEPLOY / name)]
    found = subprocess.run([*command, "config", "--format", "json"], capture_output=True, text=True, timeout=60,
                           cwd=testing.REPO, env={**testing.TestStore().env, "PDA_PUSH_CONTACT": "mailto:a@example.org"})
    assert found.returncode == 0, found.stderr
    services = json.loads(found.stdout)["services"]
    assert set(services["connector"]["networks"]) == {"connector"} and not services["connector"].get("ports")
    on_connector = {name for name, s in services.items() if "connector" in (s.get("networks") or {})}
    assert on_connector == {"connector", "gateway"}
    assert json.loads(found.stdout)["networks"]["connector"]["internal"] is True


def _config(*names: str) -> dict:
    command = ["docker", "compose", "-p", "ark-test"]
    for name in names:
        command += ["-f", str(DEPLOY / name)]
    found = subprocess.run([*command, "--profile", "demo", "config", "--format", "json"], capture_output=True,
                           text=True, timeout=60, cwd=testing.REPO, env=testing.TestStore().env)
    assert found.returncode == 0, found.stderr
    return json.loads(found.stdout)["services"]


def test_the_conformance_mode_is_the_overrides_alone_and_publishes_no_control():
    """Stage H2 (DR-46): without compose.conformance.yaml nothing of the mode is set; with it the gateway
    gets the fixture, the connector the fixture's clients and the loader the fixture, and still no
    port of the gateway is published (its controls are reached by `docker compose exec` alone)."""
    base = ["compose.yaml", "compose.connector.yaml", "compose.connector-dev.yaml"]
    plain = _config(*base)
    assert "PDA_GATEWAY_CONFORMANCE" not in (plain["gateway"].get("environment") or {})
    assert "PDA_CONNECTOR_CONFORMANCE_CALLERS" not in (plain["connector"].get("environment") or {})
    tested = _config(*base, "compose.conformance.yaml")
    assert tested["gateway"]["environment"]["PDA_GATEWAY_CONFORMANCE"] == "/conformance/life.json"
    assert tested["connector"]["environment"]["PDA_CONNECTOR_CONFORMANCE_CALLERS"] == \
        "conformance-1,conformance-2,conformance-3"
    assert "--fixture" in tested["demo-generate"]["command"]
    assert not tested["gateway"].get("ports") and set(tested["gateway"]["networks"]) == set(plain["gateway"]["networks"])


def test_the_leak_scan_finds_only_the_gateways_port_from_inside_the_connector(connector_up, tmp_path):
    """Stage I (DR-49): `python -m deploy.leakscan` against the tests' project, the connector on
    `connector` alone (no dev override, no Funnel): passes, and names the gateway's port alone."""
    import sys

    report = tmp_path / "scan.json"
    done = subprocess.run([sys.executable, "-m", "deploy.leakscan", "--project", connector_up.project,
                           "--report", str(report)], cwd=testing.REPO, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-500:]
    verdict = json.loads(report.read_text(encoding="utf-8"))
    assert verdict["passed"] and not verdict["unexpected"]
    assert {e["what"] for e in verdict["expected"]} == {"the gateway's connector port"}
    assert "store" not in verdict["resolved"] and "example.com" not in verdict["resolved"]
