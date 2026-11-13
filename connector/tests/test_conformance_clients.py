"""The conformance suite's clients (stage H2, DR-46): on the fixed list only when the connector is
started with them, shut out (the fixed page, no card) unless the gateway says its conformance mode
is on, and each enrols its own fixture caller. Made-up values only."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from connector.oauth import CONFORMANCE_CALLBACK, CONFORMANCE_CLIENT, PROVIDERS, conformance_providers
from connector.tests.conftest import FakeLink, Running, authorize, pkce


class ConformanceLink(FakeLink):
    def __init__(self, on: bool):
        super().__init__()
        self.conformance = on

    async def state(self):
        return {**(await super().state()), "conformance": self.conformance}


def test_without_the_flag_there_is_no_conformance_client(tmp_path):
    with Running(tmp_path, link=ConformanceLink(True)) as r:
        _, challenge = pkce()
        found = authorize(r, client=f"{CONFORMANCE_CLIENT}/conformance-1", callback=CONFORMANCE_CALLBACK,
                          challenge=challenge)
        assert found.status_code == 400 and not r.link.consents


def test_a_conformance_client_is_shut_out_unless_the_gateway_is_in_conformance_mode(tmp_path):
    providers = PROVIDERS + conformance_providers(["conformance-1"])
    with Running(tmp_path, link=ConformanceLink(False), providers=providers) as r:
        _, challenge = pkce()
        found = authorize(r, client=f"{CONFORMANCE_CLIENT}/conformance-1", callback=CONFORMANCE_CALLBACK,
                          challenge=challenge)
        assert found.status_code == 302 and found.headers["location"].endswith("/authorize/shut")
        assert not r.link.consents


def test_a_conformance_client_signs_in_as_its_own_caller(tmp_path):
    providers = PROVIDERS + conformance_providers(["conformance-1", "conformance-2"])
    with Running(tmp_path, link=ConformanceLink(True), providers=providers, caller="claude") as r:
        verifier, challenge = pkce()
        client = f"{CONFORMANCE_CLIENT}/conformance-2"
        wait = authorize(r, client=client, callback=CONFORMANCE_CALLBACK, challenge=challenge).headers["location"]
        assert "/authorize/wait?" in wait and r.link.consents[-1]["caller"] == "conformance-2"
        r.link.cards[r.link.consents[-1]["card"]] = "approved"
        back = urlparse(r.http.get(wait).headers["location"])
        assert f"{back.scheme}://{back.netloc}{back.path}" == CONFORMANCE_CALLBACK
        token = r.http.post("/token", data={"grant_type": "authorization_code", "code": parse_qs(back.query)["code"][0],
                                            "redirect_uri": CONFORMANCE_CALLBACK, "client_id": client,
                                            "code_verifier": verifier}).json()["access_token"]
        assert r.store.token(token, "access")["caller"] == "conformance-2"
