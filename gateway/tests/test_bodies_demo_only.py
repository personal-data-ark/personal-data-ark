"""Mail bodies are the demo's alone (DR-398, the final security round): a gateway serving an Ark of the user's own
(`bodies` off, as `gateway.mode: own` starts it) gives no message's body at full, through a read or a ticket's
detail, while the demo's gateway gives them as DR-390 says. Made-up data only."""

from __future__ import annotations

import pytest

from gateway import core
from gateway.tests.conftest import details


TEXT = ' - text: "'


def test_the_config_serves_no_body_unless_told():
    assert core.Config.__dataclass_fields__["bodies"].default is False


def test_at_full_the_demo_gives_bodies_and_an_ark_of_ones_own_none(gateway, caller):
    who = caller(mail=("full", "ask"))
    assert TEXT in details(gateway, who, domain="mail").text, "the demo's gateway gives bodies at full"
    gateway.config.bodies = False
    try:
        own = details(gateway, who, "s-own", domain="mail")
        assert own.fields["level"] == "full" and TEXT not in own.text
    finally:
        gateway.config.bodies = True


def test_the_served_gateway_sets_bodies_by_its_mode():
    import inspect

    from gateway import __main__ as served

    assert 'bodies=mode == "demo"' in inspect.getsource(served.serve)
