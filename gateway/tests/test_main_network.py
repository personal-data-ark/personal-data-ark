"""The gateway's start beside a remade connector network (Part I's review, DR-48): it stops with
what to do, not a resolver's traceback. No store, no Docker; made-up values only."""

from __future__ import annotations

import socket

import pytest

from gateway import __main__ as main


def test_a_gateway_left_off_a_remade_connector_network_stops_with_the_way_out(monkeypatch):
    """Part I's review: adding the Funnel override to a stage-H install remakes the `connector`
    network (a fixed subnet); a gateway that was not taken down is left off it, and its alias there
    does not resolve. It stops saying so and what to do, not with a resolver's traceback."""
    def gone(name):
        raise socket.gaierror(-3, "Temporary failure in name resolution")

    monkeypatch.setattr(main, "page_bind_address", gone)
    with pytest.raises(SystemExit) as stopped:
        main.connector_bind_address("gateway-for-connector")
    said = str(stopped.value)
    assert "gateway-for-connector" in said and "compose.funnel.yaml" in said and "down" in said
    monkeypatch.setattr(main, "page_bind_address", lambda name: "10.240.74.2")
    assert main.connector_bind_address("gateway-for-connector") == "10.240.74.2"
