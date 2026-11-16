"""The proxy: the action agent's VM's one way out, to the web alone (stage J, DR-52).

It listens on this machine's address on the VM's switch, at the proxy's port; the port ACLs and the
firewall let the VM reach that and nothing else. The VM has no DNS: it asks the proxy for a site by
name, as an HTTPS tunnel (`CONNECT host:443`) or a plain request (`GET http://host/...`), and the
proxy looks the name up HERE, refuses it unless every address it gives is a public one (never this
machine, loopback, link-local, a private, shared or reserved network: `pda.addresses`) and not one
of this machine's own nor one of this home's public (WAN) addresses the settings list
(`action_agent.refuse_addresses`: the router answers on them, and with hairpin NAT it would hand a
connection to itself or to a port it forwards to a machine of the home), and connects to the address it vetted (never resolving again, so a name
cannot be pointed elsewhere between the check and the connection). Ports 80 and 443 alone.

It answers its peer only when that is the VM's address (`peers`); everyone else is closed at once.
It keeps no log of hosts (where the agent goes is the user's): a refusal is one line of fixed words
on its standard error.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import sys
from dataclasses import dataclass, field
from typing import Callable

from pda import addresses

PORTS = (80, 443)
LIMIT = 64                  # connections open at once
IDLE_S = 120                # a tunnel quiet this long is closed
HEAD_MAX = 16 * 1024        # the largest request head read
HEAD_S = 15                 # the head must arrive within this
CONNECT_S = 15


def own_addresses() -> frozenset[str]:
    """This machine's addresses, as far as its name tells (LAN, tailnet, switches)."""
    found = set()
    for name in {socket.gethostname(), socket.getfqdn(), "localhost"}:
        try:
            found.update(i[4][0].split("%")[0] for i in socket.getaddrinfo(name, None))
        except OSError:
            pass
    return frozenset(found)


@dataclass
class Proxy:
    peers: frozenset[str]                                    # who may use it: the VM's address
    resolver: Callable = addresses.resolve                   # (host, port) -> [address]
    own: Callable[[], frozenset[str]] = own_addresses
    refuse: tuple = ()                                       # this home's public addresses or networks
    open_connection: Callable = asyncio.open_connection
    refused: list = field(default_factory=list)              # the reasons, for tests (never a host)

    def __post_init__(self):
        self._gate = asyncio.Semaphore(LIMIT)
        self._refuse = tuple(ipaddress.ip_network(x, strict=False) for x in self.refuse)

    def vet(self, host: str, port: int) -> str:
        """The address to connect to; NotPublic (fixed words) otherwise."""
        if port not in PORTS:
            raise addresses.NotPublic("port not allowed")
        seen: list = []

        def resolver(name, at):
            found = self.resolver(name, at)
            seen.extend(found or ())
            return found

        address = addresses.public_address(host, port, resolver)
        if address in self.own():
            raise addresses.NotPublic("this machine")
        if any(self.is_home(text) for text in [address, *seen]):
            raise addresses.NotPublic("this home's own public address")
        return address

    def is_home(self, text: str) -> bool:
        """Whether an address is, or carries, one the settings refuse: the address itself and each
        IPv4 address inside it (v4-mapped, NAT64, 6to4, Teredo), so this home's address is refused in
        any spelling (Part J's second review, e; Part J2's review, 3)."""
        ip = addresses.parse(text)
        return ip is not None and any(each.version == net.version and each in net
                                      for each in addresses.embedded(ip) for net in self._refuse)

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = (writer.get_extra_info("peername") or ("",))[0]
        if peer.split("%")[0] not in self.peers:
            self._why("not the VM")
            writer.close()
            return
        if self._gate.locked():
            self._why("too many connections")
            writer.close()
            return
        async with self._gate:
            try:
                await self._serve(reader, writer)
            except (ConnectionError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
                pass
            finally:
                writer.close()

    async def _serve(self, reader, writer) -> None:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_S)
        lines = head.decode("latin-1").split("\r\n")
        parts = lines[0].split(" ")
        if len(parts) != 3 or not parts[2].startswith("HTTP/1."):
            return self._answer(writer, 400, "bad request")
        method, target, version = parts
        if method == "CONNECT":
            host, _, port = target.rpartition(":")
            path = None
        elif target.lower().startswith("http://"):
            hostport, slash, rest = target[7:].partition("/")
            if hostport.startswith("["):
                host, _, after = hostport.partition("]")
                port = after[1:] if after.startswith(":") else "80"
            elif ":" in hostport:
                host, _, port = hostport.rpartition(":")
            else:
                host, port = hostport, "80"
            path = "/" + rest if slash else "/"
        else:
            return self._answer(writer, 400, "an absolute http address or CONNECT expected")
        host = host.strip("[]")
        try:
            port_n = int(port)
        except ValueError:
            return self._answer(writer, 400, "bad port")
        try:
            address = await asyncio.to_thread(self.vet, host, port_n)
        except addresses.NotPublic as exc:
            return self._answer(writer, 403, str(exc))
        try:
            up_r, up_w = await asyncio.wait_for(self.open_connection(address, port_n), CONNECT_S)
        except (OSError, asyncio.TimeoutError):
            return self._answer(writer, 502, "could not connect")
        try:
            if path is None:
                writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                await writer.drain()
            else:
                kept = [h for h in lines[1:] if h and not h.lower().startswith(("proxy-", "connection:", "keep-alive:"))]
                up_w.write((f"{method} {path} {version}\r\n" + "\r\n".join(kept + ["Connection: close"])
                            + "\r\n\r\n").encode("latin-1"))
                await up_w.drain()
            await asyncio.gather(_pipe(reader, up_w), _pipe(up_r, writer))
        finally:
            up_w.close()

    def _answer(self, writer, code: int, why: str) -> None:
        self._why(why)
        body = f"the action agent's proxy: {why}\n".encode()
        writer.write(f"HTTP/1.1 {code} {why}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                     + body)

    def _why(self, why: str) -> None:
        self.refused.append(why)
        sys.stderr.write(f"proxy: refused ({why})\n")


async def _pipe(reader, writer) -> None:
    try:
        while data := await asyncio.wait_for(reader.read(65536), IDLE_S):
            writer.write(data)
            await writer.drain()
    except (asyncio.TimeoutError, ConnectionError, OSError):
        pass
    finally:
        try:
            writer.close()
        except Exception:  # noqa: BLE001 - already gone
            pass


async def start(proxy: Proxy, host: str, port: int) -> asyncio.base_events.Server:
    return await asyncio.start_server(proxy.handle, host, port, limit=HEAD_MAX)
