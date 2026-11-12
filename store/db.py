"""Connecting to the data store from this machine, for development and tests.

The default start publishes no port, so this needs the dev override (deploy/compose.dev.yaml),
which publishes the store on 127.0.0.1 alone. It connects to the loopback address only, and only
to the two databases the settings name: the user's own and the demo's.
"""

from __future__ import annotations

import os

from pda.settings import Settings

LOOPBACK = "127.0.0.1"
HOST_VARIABLE = "PDA_STORE_HOST"
# Names and addresses that reach this machine (its loopback, or Docker Desktop's way to the host),
# never the compose network's store: PDA_STORE_HOST may not name them.
NOT_A_STORE_HOST = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0", "::", "host.docker.internal",
                              "gateway.docker.internal", "host-gateway", "docker.for.win.localhost",
                              "docker.for.mac.localhost", "kubernetes.docker.internal"})


class StoreRefused(ValueError):
    """A connection this module will not open."""


def connect(settings: Settings, database: str, *, test: bool = False, **kwargs):
    """A psycopg connection to `database` (the settings' store or demo database) on the port
    the dev override publishes (`test`: the tests' project's port)."""
    allowed = (settings.get("store.database"), settings.get("store.demo_database"))
    if database not in allowed:
        raise StoreRefused(f"store: {database!r} is not one of the Ark's databases {allowed}")
    import psycopg

    port = settings.get("ports.store_test" if test else "ports.store_dev")
    return psycopg.connect(host=LOOPBACK, port=port, dbname=database,
                           user=settings.get("store.user"), password=settings.get("store.password"),
                           connect_timeout=10, **kwargs)


def connect_service(settings: Settings, database: str, *, test: bool = False):
    """The store as a service sees it: inside compose, the host PDA_STORE_HOST names (the `store`
    service on its internal network, never this machine); on this machine, `connect()` above.
    The session's time zone is UTC."""
    host = os.environ.get(HOST_VARIABLE)
    if host:
        name = host.lower().strip("[]").rstrip(".")
        if name in NOT_A_STORE_HOST or name.startswith("127."):
            raise StoreRefused(f"store: {HOST_VARIABLE} names this machine; it is for the compose network only")
        import psycopg

        conn = psycopg.connect(host=host, port=5432, dbname=database,
                               user=os.environ.get("PDA_STORE_USER") or settings.get("store.user"),
                               password=os.environ.get("PDA_STORE_PASSWORD") or settings.get("store.password"),
                               connect_timeout=10)
    else:
        conn = connect(settings, database, test=test)
    conn.execute("set time zone 'UTC'")
    conn.commit()
    return conn
