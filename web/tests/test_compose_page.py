"""The page's server in its container, in the tests' own project: it publishes no port, believes
the identity header from its sidecar alone (here a stand-in under the sidecar's service name, on
the internal page network, with no way out), admits the owner, refuses another login and no
login, refuses even the owner's login from the store's network, keeps errands in the user's
store, and has no way out itself. The real sidecar is never started in tests: there is no
tailnet here.

The demo page (deploy/compose.page-demo.yaml, the installer's Part 3.1; DR-191), last in this file: its
override read as YAML (no Docker), then in the tests' project beside the gateway serving the made-up life,
published on 127.0.0.1 alone at a port of the tests' own (never the live project's 7403): from this machine a
request with no identity header is the demo's owner and Approvals, Domains, Chat and the Log are the
gateway's; another login, another Host, a change without the page's header or with another Origin are refused;
from the store's network and from the gateway's its port does not answer (its name resolving there); another
container straight to its `page-demo` address is refused (not-the-published-port, DR-195), and one through this
machine's published port is either not connected or held to the page's Host (T7); and beside a gateway serving
the tests' own database, or with --mode own, it refuses to start. Its module fixture recreates `page`, so it
comes after the own page's tests, in this file's order, and it takes its gateway, its page and its network down
when it is done."""

from __future__ import annotations

import json
import socket
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import yaml

from gateway.tests.conftest import life_store, made  # noqa: F401 - the fixtures: the made-up life in the demo database

PROBE_FILE = Path(__file__).with_name("probe.compose.yaml")
DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
DEMO_FILE = DEPLOY / "compose.page-demo.yaml"
OWNER = "owner@example.org"
ENV = {"PDA_PAGE_OWNER": OWNER, "PDA_PAGE_TODAY": "2026-10-05", "PDA_PAGE_MODE": "own"}   # the tests' own database


@pytest.fixture(scope="module")
def page_up(test_store):
    test_store.compose("build", "page", timeout=230)
    test_store.compose("up", "-d", "--wait", "page", env=ENV, timeout=230)
    test_store.compose("-f", str(PROBE_FILE), "--profile", "probe", "up", "-d", "--no-deps", "page-sidecar",
                       env=ENV, timeout=120)
    with test_store.connect(test_store.settings.get("store.database"), autocommit=True) as conn:
        conn.execute("truncate errands.errands restart identity")
    yield test_store
    test_store.compose("-f", str(PROBE_FILE), "--profile", "probe", "rm", "-s", "-f", "page-sidecar", "page",
                       env=ENV, timeout=120)


def ask(store, service: str, requests: list[dict], *, run: bool = False) -> list:
    """Send each request to page:8080 from inside `service`, addressed to the sidecar's tailnet name
    (the default `<page_hostname>.*.ts.net`) as `tailscale serve` passes it on; each answer's
    status and error."""
    script = (
        "import http.client, json, sys\n"
        f"for r in json.loads({json.dumps(json.dumps(requests))}):\n"
        "    try:\n"
        "        c = http.client.HTTPConnection('page', 8080, timeout=5)\n"
        "        body = json.dumps(r['body']).encode() if r.get('body') is not None else None\n"
        "        headers = {'Host': 'ark-page.example-tailnet.ts.net', **r.get('headers', {})}\n"
        "        c.request(r.get('method', 'GET'), r['path'], body=body, headers=headers)\n"
        "        resp = c.getresponse(); data = resp.read()\n"
        "        try: error = json.loads(data).get('error')\n"
        "        except Exception: error = None\n"
        "        print(json.dumps([resp.status, error]))\n"
        "    except OSError as exc:\n"
        "        print(json.dumps(['unreachable', type(exc).__name__]))\n")
    files = ["-f", str(PROBE_FILE), "--profile", "probe"]
    if run:
        args = [*files, "run", "--rm", "--no-deps", "--entrypoint", "python", service, "-c", script]
    else:
        args = [*files, "exec", "-T", service, "python", "-c", script]
    out = store.compose(*args, env=ENV, timeout=120).stdout
    return [json.loads(line) for line in out.splitlines() if line.startswith("[")]


def login(name):
    return {"Tailscale-User-Login": name}


WRITE = {"Content-Type": "application/json", "X-Ark-Request": "page"}


def test_through_the_sidecar_the_owner_is_admitted_and_no_one_else(page_up):
    answers = ask(page_up, "page-sidecar", [
        {"path": "/api/session", "headers": login(OWNER)},
        {"path": "/api/session", "headers": login("someone-else@example.org")},
        {"path": "/api/session"},
        {"path": "/", "headers": login("someone-else@example.org")},
        {"path": "/api/session", "headers": {**login(OWNER), "Host": "rebound.example"}},
    ])
    assert answers == [[200, None], [403, "not-the-owner"], [401, "no-identity"], [403, "not-the-owner"],
                       [403, "not-this-host"]]


def test_from_the_stores_network_the_page_does_not_answer_at_all(page_up):
    """(Round 1 review, infrastructure L4) The page listens on its `page` address alone: from the
    store's network its port does not answer, the owner's login or not (the peer check stays behind
    that, web/tests/test_gate.py)."""
    answers = ask(page_up, "probe-store-side", [
        {"path": "/api/session", "headers": login(OWNER)},
        {"method": "POST", "path": "/api/errands", "headers": {**login(OWNER), **WRITE}, "body": {"title": "x"}},
    ], run=True)
    assert len(answers) == 2 and all(a[0] == "unreachable" for a in answers), answers


def test_errands_through_the_sidecar_land_in_the_users_store(page_up):
    answers = ask(page_up, "page-sidecar", [
        {"method": "POST", "path": "/api/errands", "headers": {**login(OWNER), **WRITE},
         "body": {"title": "pick up dry cleaning", "due_on": "2026-10-09"}},
        {"method": "PATCH", "path": "/api/errands/1", "headers": {**login(OWNER), **WRITE}, "body": {"state": "done"}},
    ])
    assert answers == [[201, None], [200, None]]
    with page_up.connect(page_up.settings.get("store.database")) as conn:
        assert conn.execute("select title, due_on::text, state from errands.errands").fetchall() == [
            ("pick up dry cleaning", "2026-10-09", "done")]


def test_the_page_server_publishes_nothing_and_has_no_way_out(page_up):
    ports = page_up.compose("port", "page", "8080", check=False, env=ENV)
    assert ports.returncode != 0 or not ports.stdout.strip(), "no port published"
    probe = ("import socket\n"
             "for host, port in [('example.org', 443), ('host.docker.internal', 443), ('host.docker.internal', 5432)]:\n"
             "    try:\n"
             "        socket.create_connection((host, port), 3).close(); print('reached', host, port)\n"
             "    except OSError:\n"
             "        print('no route to', host, port)\n")
    out = page_up.compose("exec", "-T", "page", "python", "-c", probe, env=ENV, timeout=60).stdout
    assert "reached" not in out and out.count("no route to") == 3, out


def test_the_stores_network_carries_no_address_of_this_machine(page_up):
    """The leak scan's store case (DR-63): `store` is on the tests' fixed subnet, its first address
    kept as the network's gateway and given to no one. From the page's server (on `store`) that
    address does not answer, not even with a refusal (which would be this machine's kernel), on
    the ports the leak scan tries; the store and the page hold addresses of the subnet's own."""
    import ipaddress
    import subprocess

    from deploy import leakscan
    from store.testing import network_env

    net = network_env()
    subnet, gateway = ipaddress.ip_network(net["PDA_STORE_SUBNET"]), net["PDA_STORE_GATEWAY"]
    held = {}
    for service in ("store", "page"):
        cid = page_up.compose("ps", "-q", service, env=ENV).stdout.strip()
        found = subprocess.run(["docker", "inspect", cid, "--format",
                                "{{range $k, $v := .NetworkSettings.Networks}}{{$k}}={{$v.IPAddress}} {{end}}"],
                               capture_output=True, text=True, check=True, timeout=60).stdout.split()
        held[service] = dict(pair.split("=", 1) for pair in found)[f"{page_up.project}_store"]
        if service == "page":
            page_id = cid
    assert all(ipaddress.ip_address(a) in subnet and a != gateway for a in held.values()), held
    ports = (22, 80, 443, 445, 2375, 7401, 7402, 7403, 8080)
    targets = {"tcp": [{"label": "this machine", "host": gateway, "port": p} for p in ports],
               "names": [], "name_ports": [], "through": []}
    states = {row[3] for row in leakscan.probe(page_id, targets)["tcp"]}
    assert states <= set(leakscan.UNREACHED), states


# --- the demo page (deploy/compose.page-demo.yaml; Part 3.1, DR-191) ---------------------------------------------

class _Compose(yaml.SafeLoader):
    """Compose's `!override` read as its plain value."""


_Compose.add_constructor("!override", lambda loader, node: (
    loader.construct_sequence(node) if isinstance(node, yaml.SequenceNode) else loader.construct_mapping(node)))


def test_the_demo_pages_override_publishes_the_page_on_127_0_0_1_alone():
    """No Docker: the override as written. The page on 127.0.0.1 at ports.page_dev alone, its server in demo-local
    mode on the made-up life with the page's dev role, listening on its address on `page-demo` alone, kept on
    `gateway-page` (its alias the gateway believes) and `store`, never on `page` (the sidecar's), never the VM's
    link, after a healthy gateway; `page-demo` is an ordinary network (the published port's way in)."""
    from pda import settings
    from pda.install import start

    text = DEMO_FILE.read_text(encoding="utf-8")
    found = yaml.load(text, Loader=_Compose)
    assert set(found["services"]) == {"page"} and found["networks"] == {"page-demo": {}}
    page = found["services"]["page"]
    assert page["ports"] == ["127.0.0.1:${PDA_PAGE_PORT:-7403}:8080"]
    assert page["environment"] == {"PDA_STORE_USER": "${PDA_STORE_PAGE_DEV_USER:-ark_page_dev}",
                                   "PDA_STORE_PASSWORD": "${PDA_STORE_PAGE_DEV_PASSWORD:-ark-page-dev-demo-only}",
                                   "PDA_PAGE_DEMO_LOCAL": "1", "PDA_PAGE_PORT": "${PDA_PAGE_PORT:-7403}",
                                   "PDA_PAGE_VM_LINK": "", "PDA_PAGE_DEMO_PEER": "gateway"}
    command = page["command"]
    assert command[command.index("--mode") + 1] == "demo" and "--demo-local" in command and "--dev" not in command
    assert command[command.index("--listen") + 1] == "page-for-demo"
    assert "networks: !override" in text
    assert page["networks"] == {"store": {}, "gateway-page": {"aliases": ["page-for-gateway"]},
                                "page-demo": {"aliases": ["page-for-demo"]}}
    assert page["depends_on"] == {"gateway": {"condition": "service_healthy"}}
    assert "page-for-demo" in page["healthcheck"]["test"][-1]
    # The base file's volumes but the approval key, which is in memory instead (the review, L2; DR-197): an own-data
    # page in this project never signs with a key a demo page used.
    base = yaml.load((DEPLOY / "compose.yaml").read_text(encoding="utf-8"), Loader=_Compose)["services"]["page"]
    own_key = "page-approval-key:/var/lib/pda-page-approval"
    assert "volumes: !override" in text and own_key in base["volumes"]
    assert page["volumes"] == [v for v in base["volumes"] if v != own_key]
    assert "gateway-page-token:/run/pda-gateway-page:ro" in page["volumes"]
    assert page["tmpfs"] == ["/var/lib/pda-page-approval:uid=10001,gid=10001,mode=0700"]
    assert start.PAGE_DEMO == "deploy/compose.page-demo.yaml"
    assert settings.load(settings.EXAMPLE_FILE).get("ports.page_dev") == 7403


def _free_port() -> int:
    """A free port of this machine's loopback in the Ark's own range (7450 to 7499: above every port the Ark
    publishes, never 7403, the demo page's own), so a test never takes a port outside 7400 to 7499."""
    for port in range(7450, 7500):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    pytest.skip("no free port from 7450 to 7499 on this machine's loopback")


@pytest.fixture(scope="module")
def demo_page_up(life_store):  # noqa: F811
    """The demo page in the tests' project (`ark-test`, never `ark-demo`), beside the gateway serving the made-up life,
    published at a free port of this machine's loopback."""
    env = {"PDA_GATEWAY_MODE": "demo", "PDA_PAGE_PORT": str(_free_port())}
    files = ["-f", str(DEMO_FILE)]
    life_store.compose(*files, "build", "gateway", "page", env=env, timeout=400)
    try:
        up = life_store.compose(*files, "up", "-d", "--wait", "gateway", "page", env=env, timeout=300, check=False)
        if up.returncode != 0:
            said = life_store.compose(*files, "logs", "--no-color", "page", env=env, check=False, timeout=60)
            pytest.fail(f"the demo page did not come up:\n{up.stderr[-1500:]}\npage's log:\n{said.stdout[-3000:]}"
                        f"{said.stderr[-500:]}")
        yield life_store, files, env
    finally:
        life_store.compose(*files, "rm", "-s", "-f", "page", "gateway", env=env, timeout=120, check=False)
        # the store's own teardown knows compose.yaml alone: the override's network goes here
        subprocess.run(["docker", "network", "rm", f"{life_store.project}_page-demo"], capture_output=True, timeout=60)


def _from_here(port: int, method: str, path: str, headers: dict | None = None, body=None) -> tuple:
    """A request from this machine to the published port, as a browser or any program here sends it."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=headers or {})
    try:
        resp = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=30)
        return resp.status, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as exc:
        found = exc.read()
        try:
            return exc.code, json.loads(found)
        except ValueError:
            return exc.code, None


def test_the_demo_page_is_published_on_127_0_0_1_alone(demo_page_up):
    store, files, env = demo_page_up
    published = store.compose(*files, "port", "page", "8080", env=env).stdout.strip().splitlines()
    assert published == [f"127.0.0.1:{env['PDA_PAGE_PORT']}"], published
    gateway = store.compose(*files, "port", "gateway", "7411", check=False, env=env)
    assert gateway.returncode != 0 or not gateway.stdout.strip(), "the gateway publishes nothing"


def test_from_this_machine_the_demo_page_is_the_demos_owner_and_the_gateway_answers(demo_page_up):
    _, _, env = demo_page_up
    port = int(env["PDA_PAGE_PORT"])
    status, session = _from_here(port, "GET", "/api/session")
    assert status == 200 and session["owner"] == "demo-owner" and session["mode"] == "demo"
    for path in ("/api/cards", "/api/domains", "/api/log"):
        status, found = _from_here(port, "GET", path)
        assert status == 200, (path, found)
    # Chat: no assistant in this line, so the gateway's own answer says so, and nothing else (the review, L5)
    origin = {"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json", "X-Ark-Request": "page"}
    status, said = _from_here(port, "POST", "/api/chat", origin, {"messages": [{"role": "user", "text": "hello"}]})
    assert (status, (said or {}).get("error")) == (503, "no-assistant"), (status, said)
    # a change from the page reaches the gateway: an unknown caller is the gateway's 404, nothing changed
    status, said = _from_here(port, "PATCH", "/api/callers/nobody", origin, {"on": True})
    assert (status, said["error"]) == (404, "not-found")


def test_from_this_machine_the_demo_page_refuses_what_is_not_its_own(demo_page_up):
    _, _, env = demo_page_up
    port = int(env["PDA_PAGE_PORT"])
    write = {"Content-Type": "application/json", "X-Ark-Request": "page"}
    origin = {"Origin": f"http://127.0.0.1:{port}"}
    cases = [
        ("GET", "/api/session", {"Tailscale-User-Login": "someone-else@example.org"}, None, (403, "not-the-owner")),
        ("GET", "/api/session", {"Host": f"rebound.example:{port}"}, None, (403, "not-this-host")),
        ("PATCH", "/api/callers/nobody", {**origin, "Content-Type": "application/json"}, {"on": True},
         (403, "not-from-the-page")),
        ("PATCH", "/api/callers/nobody", write, {"on": True}, (403, "not-from-the-page")),
        ("PATCH", "/api/callers/nobody", {**write, "Origin": "http://rebound.example"}, {"on": True},
         (403, "not-from-the-page")),
    ]
    for method, path, headers, body, expected in cases:
        status, said = _from_here(port, method, path, headers, body)
        assert (status, (said or {}).get("error")) == expected, (method, path, headers)


# A request from a throwaway container of the pinned Python image (the leak scan's), on one network of the tests'
# project: the name is resolved first, then /api/session asked at its first address with the published Host.
PROBE_SCRIPT = """
import http.client, json, socket, sys
name, port, host = sys.argv[1], int(sys.argv[2]), sys.argv[3]
out = {"resolved": [], "answer": None}
try:
    out["resolved"] = sorted({i[4][0] for i in socket.getaddrinfo(name, port, type=socket.SOCK_STREAM)})
except OSError as exc:
    out["answer"] = ["unresolved", type(exc).__name__]
if out["resolved"]:
    try:
        c = http.client.HTTPConnection(out["resolved"][0], port, timeout=5)
        c.request("GET", "/api/session", headers={"Host": host})
        r = c.getresponse()
        data = r.read()
        try:
            error = json.loads(data).get("error")
        except Exception:
            error = None
        out["answer"] = [r.status, error]
    except OSError as exc:
        out["answer"] = ["unreachable", type(exc).__name__]
print(json.dumps(out))
"""


def _probe_on(network: str | None, name: str, port: int, host: str, *extra: str) -> dict:
    from deploy import leakscan

    args = ["docker", "run", "--rm", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "65534:65534",
            "--read-only", *(["--network", network] if network else []), *extra, leakscan.PROBE_IMAGE,
            "python", "-c", PROBE_SCRIPT, name, str(port), host]
    done = subprocess.run(args, capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stderr[-500:]
    return json.loads(done.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("network, name", [("store", "page"), ("gateway-page", "page-for-gateway")])
def test_from_the_stores_and_the_gateways_networks_the_demo_page_does_not_answer(demo_page_up, network, name):
    """It listens on its address on `page-demo` alone: from the store's network, and from `gateway-page` (the
    gateway's side), the page's name resolves there (so the probe did reach the page's address) and its port
    does not answer (the review, L5: a failed lookup is never counted as unreachable)."""
    store, _, env = demo_page_up
    found = _probe_on(f"{store.project}_{network}", name, 8080, f"127.0.0.1:{env['PDA_PAGE_PORT']}")
    assert found["resolved"], found                                   # the name resolves on that network
    assert found["answer"][0] == "unreachable" and found["answer"][1] != "unresolved", found


def test_from_another_container_the_demo_page_answers_its_published_port_alone(demo_page_up):
    """The review, M1 and L1 (DR-195). A connection through the published port comes from the `page-demo`
    network's gateway, and is answered (the tests above; the page's log names the address it admits). Another
    container on `page-demo` itself, straight to the page's address there (as a machine on the LAN routed to it
    by a Docker Engine before 28 would be), is refused with its own code whatever it sends. Another container
    through this machine's published port (`host.docker.internal`): on Linux the port is on 127.0.0.1 alone and
    does not connect; on Docker Desktop it arrives as the published port's does, so with its own Host it is
    refused (not-this-host) and with the page's Host it is the demo's owner: "any program on this machine"
    includes containers (the threat model, T7)."""
    store, files, env = demo_page_up
    port = int(env["PDA_PAGE_PORT"])
    logs = store.compose(*files, "logs", "page", env=env).stdout
    assert "the demo page answers its published port alone: connections from" in logs, logs[-1000:]
    assert "EVERY REQUEST IS REFUSED" not in logs
    straight = _probe_on(f"{store.project}_page-demo", "page-for-demo", 8080, f"127.0.0.1:{port}")
    assert straight["resolved"] and straight["answer"] == [403, "not-the-published-port"], straight
    through = ["--add-host", "host.docker.internal:host-gateway"]
    own_host = _probe_on(None, "host.docker.internal", port, f"host.docker.internal:{port}", *through)
    assert own_host["answer"][0] == "unreachable" or own_host["answer"] == [403, "not-this-host"], own_host
    page_host = _probe_on(None, "host.docker.internal", port, f"127.0.0.1:{port}", *through)
    assert page_host["answer"][0] == "unreachable" or page_host["answer"] == [200, None], page_host


def test_the_demo_page_refuses_mode_own_and_a_gateway_not_serving_the_made_up_life(demo_page_up):
    store, files, env = demo_page_up
    serve = ["python", "-m", "web", "serve", "--demo-local", "--listen", "127.0.0.1", "--port", "8080",
             "--names", "/src/names.yaml"]
    own = store.compose(*files, "run", "--rm", "--no-deps", "-T", "page", *serve, "--mode", "own",
                        env=env, check=False, timeout=120)
    assert own.returncode == 2 and "serves the made-up life alone" in own.stderr, own.stderr[-500:]
    # the gateway on the tests' own database: the demo page refuses to start beside it
    own_env = {**env, "PDA_GATEWAY_MODE": "own"}
    try:
        store.compose(*files, "up", "-d", "--wait", "--no-deps", "gateway", env=own_env, timeout=300)
        # --use-aliases: the gateway trusts the page by its alias (page-for-gateway), which a one-off run lacks
        refused = store.compose(*files, "run", "--rm", "--no-deps", "--use-aliases", "-T", "page", *serve,
                                "--mode", "demo", env=own_env, check=False, timeout=120)
        assert refused.returncode == 2 and "this one answers own" in refused.stderr, refused.stderr[-500:]
    finally:
        store.compose(*files, "up", "-d", "--wait", "--no-deps", "gateway", env=env, timeout=300, check=False)
