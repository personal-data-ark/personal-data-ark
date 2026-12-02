"""Stage F's chain in its containers, in the tests' own project: a ticket raised through the gateway's
local entry makes a card; the page's server takes it from the gateway's page listener (on their own
network, with the gateway's token) and hands its id to the push sender; the push sender sends a
notification signed with VAPID and encrypted for the device to the fake push service on the
internal network, which keeps it; the payload decrypts to fixed words and the card's id; the page
opens at that card from the notification's address; the owner's Send once releases the detail
once. The push sender has no other way out here. The real phone part (a phone with the page
installed, a tap) needs the user's tailnet: deploy/README.md, "Notifications"."""

from __future__ import annotations

import ipaddress
import json
import subprocess
import time
from pathlib import Path

import pytest

from push.tests import fakepush
from push.tests.test_sender import CONTACT, device

PROBE = Path(__file__).with_name("probe.compose.yaml")
PAGE_PROBE = Path(__file__).resolve().parents[2] / "web" / "tests" / "probe.compose.yaml"
PUSH_FILE = Path(__file__).resolve().parents[2] / "deploy" / "compose.push.yaml"
OWNER = "owner@example.org"
ENV = {"PDA_PAGE_OWNER": OWNER, "PDA_PAGE_TODAY": "2026-10-05", "PDA_PUSH_CONTACT": CONTACT,
       "PDA_GATEWAY_TODAY": "2026-10-05", "PDA_PAGE_MODE": "own", "PDA_GATEWAY_MODE": "own"}
FILES = ["-f", str(PUSH_FILE), "-f", str(PROBE), "-f", str(PAGE_PROBE), "--profile", "push-probe",
         "--profile", "probe"]
SERVICES = ["push-keys", "fake-push", "push", "page", "page-sidecar", "gateway"]
PHONE = "555-0" + "199"
HOST = {"Host": "ark-page.example-tailnet.ts.net", "Tailscale-User-Login": OWNER}
WRITE = {**HOST, "Content-Type": "application/json", "X-Ark-Request": "page"}


@pytest.fixture(scope="module")
def chain(test_store):
    store = test_store
    store.compose(*FILES, "build", "gateway", "page", "push", env=ENV, timeout=230)
    with store.connect(store.settings.get("store.database"), autocommit=True) as conn:
        conn.execute("truncate errands.errands restart identity")
        conn.execute("insert into errands.errands (title, due_on, source) values (%s, '2026-10-07', 'page')",
                     ("Ring the locksmith on " + PHONE,))
    store.compose(*FILES, "up", "-d", "--wait", *SERVICES[1:], env=ENV, timeout=230)
    yield store
    store.compose(*FILES, "rm", "-s", "-f", "-v", *SERVICES, env=ENV, timeout=120, check=False)
    for leftover in ("volume rm ark-test_test-push-keys ark-test_push-subscriptions",
                     "network rm ark-test_push ark-test_push-egress"):
        import subprocess

        subprocess.run(["docker", *leftover.split()], capture_output=True, timeout=60)
    with store.connect(store.settings.get("store.database"), autocommit=True) as conn:
        conn.execute("truncate errands.errands restart identity")


def run_in(store, service: str, script: str) -> str:
    return store.compose(*FILES, "exec", "-T", service, "python", "-c", script, env=ENV, timeout=120).stdout


def page(store, requests: list[dict]) -> list:
    """Requests to the page's server from the sidecar's stand-in, as the tailnet passes them on."""
    script = (
        "import http.client, json\n"
        f"for r in json.loads({json.dumps(json.dumps(requests))}):\n"
        "    c = http.client.HTTPConnection('page', 8080, timeout=10)\n"
        "    body = json.dumps(r['body']).encode() if r.get('body') is not None else None\n"
        "    c.request(r.get('method', 'GET'), r['path'], body=body, headers=r['headers'])\n"
        "    resp = c.getresponse(); print(json.dumps([resp.status, json.loads(resp.read() or b'null')]))\n")
    return [json.loads(line) for line in run_in(store, "page-sidecar", script).splitlines() if line.startswith("[")]


def tool(store, name: str, arguments: dict) -> dict:
    """One call of the local caller `desktop` through the gateway's local listener, inside its container."""
    script = (
        "import http.client, json\n"
        "token = open('/run/pda-gateway/local.token').read().strip()\n"
        "c = http.client.HTTPConnection('127.0.0.1', 7410, timeout=20)\n"
        f"c.request('POST', '/v1/call', body=json.dumps({{'caller': 'desktop', 'session': 'push-test-1', "
        f"'tool': {name!r}, 'arguments': json.loads({json.dumps(json.dumps(arguments))})}}), "
        "headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})\n"
        "print(c.getresponse().read().decode())\n")
    return json.loads(run_in(store, "gateway", script).strip().splitlines()[-1])


def test_a_card_reaches_the_fake_push_service_and_its_approval_releases_the_detail_once(chain):
    key, auth, keys = device()
    endpoint = "http://fake-push:8443/sub/phone"
    assert page(chain, [{"method": "POST", "path": "/api/push/subscribe", "headers": WRITE,
                         "body": {"endpoint": endpoint, "keys": keys}}]) == [[201, {"subscribed": True}]]

    # The Domains page: errands at basics for the local caller, so its phone is held as a contact.
    changed = page(chain, [{"method": "PATCH", "path": "/api/callers/desktop", "headers": WRITE,
                            "body": {"levels": {"errands": {"level": "basics"}}}}])
    assert changed[0][0] == 200 and changed[0][1]["levels"]["errands"] == {"level": "basics", "beyond": "ask"}
    asked = tool(chain, "get_details", {"domain": "errands", "level": "basics", "purpose": "calling the locksmith"})
    assert asked["fields"]["status"] == "partial" and PHONE not in asked["text"]
    ticket = asked["fields"]["ticket"]

    kept = []
    for _ in range(40):
        out = chain.compose(*FILES, "exec", "-T", "fake-push", "cat", "/tmp/kept.json", env=ENV, check=False).stdout
        kept = json.loads(out) if out.strip().startswith("[") else []
        if kept:
            break
        time.sleep(1)
    assert len(kept) == 1, "one notice for the one card"
    public = chain.compose(*FILES, "exec", "-T", "push", "cat", "/keys/vapid_public.txt", env=ENV).stdout.strip()
    note = fakepush.check(kept[0], vapid_public=public, sub_private=key, auth=auth, origin="http://fake-push:8443",
                          contact=CONTACT)
    card = note["card"]
    assert note["url"] == f"/#/approvals/{card}" and set(note) == {"title", "body", "card", "url"}
    assert PHONE not in json.dumps(note) and "locksmith" not in json.dumps(note) and "desktop" not in json.dumps(note)

    # The page opens at the card the notification names; the owner sends it once.
    opened, answered, again = page(chain, [
        {"path": f"/api/cards/{card}", "headers": HOST},
        {"method": "POST", "path": f"/api/cards/{card}/answer", "headers": WRITE, "body": {"answer": "send-once"}},
        {"method": "POST", "path": f"/api/cards/{card}/answer", "headers": WRITE, "body": {"answer": "send-once"}},
    ])
    assert opened[0] == 200 and opened[1]["ticket"] == ticket and opened[1]["purpose"] == "calling the locksmith"
    assert any(PHONE in item["text"] for item in opened[1]["value"])
    assert answered[0] == 200 and answered[1]["state"] == "approved" and again[0] == 409
    released = tool(chain, "get_answer", {"ticket": ticket})
    assert released["fields"]["status"] == "released" and PHONE in released["text"]
    collected = tool(chain, "get_answer", {"ticket": ticket})
    assert collected["fields"]["status"] == "collected" and PHONE not in collected["text"]


def test_the_push_sender_reaches_nothing_but_the_fake_service_here(chain):
    probe = ("import socket\n"
             "for host, port in [('fcm.googleapis.com', 443), ('web.push.apple.com', 443), ('gateway', 7411)]:\n"
             "    try:\n"
             "        socket.create_connection((host, port), 3).close(); print('reached', host)\n"
             "    except OSError:\n"
             "        print('no route to', host)\n")
    out = run_in(chain, "push", probe)
    assert "reached" not in out and out.count("no route to") == 3, out


def test_only_the_page_reaches_the_gateways_page_listener(chain):
    probe = ("import http.client\n"
             "c = http.client.HTTPConnection('gateway-for-page', 7411, timeout=5)\n"
             "try:\n"
             "    c.request('GET', '/v1/health'); print(c.getresponse().status)\n"
             "except OSError as exc:\n"
             "    print('unreachable')\n")
    assert run_in(chain, "page-sidecar", probe).strip() == "unreachable", "the sidecar is not on that network"
    assert run_in(chain, "page", probe).strip() == "401", "the page's network, but no token: refused"
    # From the store's network, where the gateway has an address too: its page listener is bound
    # to its address on `gateway-page` alone. The probe tries the gateway's store-side name and that
    # very address (read from Docker: its alias resolves on `gateway-page` alone): neither answers.
    gateway_id = chain.compose(*FILES, "ps", "-q", "gateway", env=ENV).stdout.strip()
    networks = json.loads(subprocess.run(["docker", "inspect", "-f", "{{json .NetworkSettings.Networks}}", gateway_id],
                                         capture_output=True, text=True, timeout=60, check=True).stdout)
    page_side = [n["IPAddress"] for name, n in networks.items() if name.endswith("_gateway-page")]
    assert len(page_side) == 1 and page_side[0], networks
    store_side = ("import http.client, sys\n"
                  "for host in sys.argv[1:]:\n"
                  "    c = http.client.HTTPConnection(host, 7411, timeout=5)\n"
                  "    try:\n"
                  "        c.request('GET', '/v1/health'); print('answered', host, c.getresponse().status)\n"
                  "    except OSError:\n"
                  "        print('unreachable', host)\n")
    out = chain.compose(*FILES, "run", "--rm", "--no-deps", "--entrypoint", "python", "probe-store-side", "-c",
                        store_side, "gateway", page_side[0], env=ENV, timeout=120).stdout
    assert "answered" not in out and out.count("unreachable") == 2, out
    assert f"unreachable {page_side[0]}" in out, "the listener's own address, tried from the store's side"


EGRESS_PROBE = """
import base64, json, os, socket, tempfile
from pathlib import Path
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pda import names
from push import sender

def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

point = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
    serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
keys = {"p256dh": b64(point), "auth": b64(os.urandom(16))}
handle, path = tempfile.mkstemp(suffix=".json")
os.close(handle)
subs = Path(path)
subs.write_text(json.dumps([{"endpoint": "https://fcm.googleapis.com/fcm/send/probe", "keys": keys}]))
made = sender.Sender("/keys/vapid_private.pem", "mailto:push-tests@example.org", subs,
                     names.load("/src/names.example.yaml"), allow_reserved_for_tests=True)
print("RESOLVED", json.dumps(sorted({i[4][0] for i in socket.getaddrinfo("fcm.googleapis.com", 443)})))
print("SEND", json.dumps(made.send("c-" + "p" * 22)))
try:   # the Sender's own session, as send() uses it: refused by the vetting before any byte is sent
    made.session.post("https://fcm.googleapis.com/fcm/send/probe", data=b"x", timeout=5)
    print("OWN-SESSION reached")
except requests.ConnectionError as exc:
    print("OWN-SESSION", "refused" if "push: refused" in str(exc) else "failed")
session = requests.Session()
session.trust_env = False
session.mount("https://", sender.vetted_adapter())
for url in ("https://store:5432/", "https://host.docker.internal/"):
    try:
        session.get(url, timeout=5)
        print("REACHED", url)
    except requests.ConnectionError as exc:
        print("REFUSED" if "push: refused" in str(exc) else "FAILED", url)
socket.create_connection(("store", 5432), 5).close()
print("STORE-ROUTE open")
"""


def test_the_push_senders_own_code_refuses_the_host_and_the_store_from_its_way_out(chain):
    """push-egress is an ordinary network. On it, beside the store, with a push service's name
    pointed at the host's gateway, the sender's own code refuses both before connecting, though
    the network itself would carry the connection (the store's port answers a plain socket)."""
    try:
        out = chain.compose(*FILES, "--profile", "push-egress-probe", "run", "--rm", "--no-deps", "-T",
                            "push-egress-probe", "-c", EGRESS_PROBE, env=ENV, timeout=180).stdout
    finally:
        chain.compose(*FILES, "--profile", "push-egress-probe", "rm", "-s", "-f", "push-egress-probe", env=ENV,
                      timeout=60, check=False)
    lines = dict(line.split(" ", 1) for line in out.splitlines()
                 if line.split(" ", 1)[0] in ("RESOLVED", "SEND", "STORE-ROUTE", "OWN-SESSION"))
    resolved = json.loads(lines["RESOLVED"])
    assert resolved and all(not ipaddress.ip_address(a).is_global for a in resolved), "pointed at the host's gateway"
    assert json.loads(lines["SEND"]) == {"sent": 0, "gone": [], "failed": 1}
    assert lines["OWN-SESSION"] == "refused", "the failure is the vetting's refusal, not any failure"
    assert "REACHED" not in out and "FAILED" not in out, out
    assert out.count("REFUSED") == 2, out
    assert lines["STORE-ROUTE"] == "open", "the network would carry it: the refusal is the code's"
