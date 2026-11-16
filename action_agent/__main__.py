"""The action agent's VM, from this machine (stage J).

    python -m action_agent vm-config            the settings as the VM scripts read them (JSON), with the wall's rules
    python -m action_agent seed FOLDER [--key F]  write the seed's user-data and meta-data into FOLDER, with a
                                                new door-to-agent key (also written to F, never printed)
    python -m action_agent boot-iso SRC DST     a copy of the Ubuntu Server ISO that installs unattended
    python -m action_agent check-sums SUMS SIG KEY
        whether SHA256SUMS (SUMS) carries a valid signature (SIG, SHA256SUMS.gpg) by Ubuntu's CD image
        key (KEY, a key file whose fingerprint must be the pinned one; DR-56), and lists one ISO of the
        settings' release's newest point release it names (its name carries the release's version and
        ends with image.match): exit 0
        and a last line "ISO <sha256> <name>" from the verified bytes (the build uses that line alone), 1 not
    python -m action_agent host [--no-controller]
        the host side, kept running while the VM runs: the proxy (the VM's one way out), the
        host-side door (127.0.0.1 alone, a token made at each start in secrets/door.token) and the
        page's controller (start, stop, rebuild from the page)
    python -m action_agent netcheck             the VM's network check through the door: passes when only
                                                the proxy answers (exit 0 passed, 1 not passed, 2 could not ask)

The scripts that change Hyper-V are action_agent/vm/build.ps1 (as administrator, once) and
action_agent/vm/vm.ps1 (start, stop, rebuild, state: the controller runs it).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TOKEN_FILE = REPO / "secrets" / "door.token"


def _host(args) -> int:
    from action_agent import config, controller, door, proxy

    c = config.load()
    checks = {"host": c.host_address, "proxy_port": c.proxy_port, "door_port": c.door_port}
    token = door.new_token(TOKEN_FILE)
    key_file = Path(config.agent_key_file(c))
    to_agent = door.DoorConfig(token, c.vm_address, c.agent_port, checks, key=lambda: door.read_key(key_file))
    server = door.serve(to_agent, c.door_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"door: 127.0.0.1:{c.door_port} (token in secrets/door.token)", flush=True)

    def health() -> str:
        try:
            return "answers" if to_agent.asking({"kind": "hello"}, door.AGENT_S).get("kind") == "hello" else "silent"
        except (OSError, door.BadReport):
            return "silent"

    def wall() -> bool:
        module = door.netcheck_module()
        try:
            reply = to_agent.asking({"kind": "netcheck"}, door.CHECK_S)
            return module.judge(door.matched_outcomes(module.targets(checks), reply))["passed"]
        except (OSError, door.BadReport):
            return False

    stop = threading.Event()
    if not args.no_controller:
        ctl = controller.Controller(c.vm_name, lambda m: None, rebuilt=lambda: controller.wait_rebuilt(health, wall))
        threading.Thread(target=controller.link_forever, args=(c.project, ctl), kwargs={"stop": stop},
                         daemon=True).start()
        print(f"controller: the page's VM controls, for {c.vm_name} alone", flush=True)

    async def run_proxy() -> None:
        p = proxy.Proxy(peers=frozenset({c.vm_address}), refuse=c.refuse)
        while True:
            try:
                srv = await proxy.start(p, c.host_address, c.proxy_port)
                break
            except OSError:
                # The switch's address appears when the build has made it (or Hyper-V brings it back).
                print(f"proxy: waiting for {c.host_address} (the VM's switch) ...", flush=True)
                await asyncio.sleep(10)
        print(f"proxy: {c.host_address}:{c.proxy_port}, for {c.vm_address} alone", flush=True)
        async with srv:
            await srv.serve_forever()

    try:
        asyncio.run(run_proxy())
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.shutdown()
    return 0


def _netcheck(args) -> int:
    from action_agent import config

    c = config.load()
    try:
        token = TOKEN_FILE.read_text(encoding="ascii").strip()
    except OSError:
        print("netcheck: no door token: start the host side first (python -m action_agent host)")
        return 2
    request = urllib.request.Request(f"http://127.0.0.1:{c.door_port}/v1/door/netcheck", data=b"{}", method="POST",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=200) as response:
            found = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        print(f"netcheck: the door answered {exc.code} ({json.loads(exc.read() or b'{}').get('error', '?')})")
        return 2
    except OSError as exc:
        print(f"netcheck: the door did not answer ({type(exc).__name__}): is the host side running?")
        return 2
    print("\n".join(found["lines"]))
    return 0 if found["passed"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m action_agent", description="The action agent's VM, from this machine.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("vm-config")
    seed_p = sub.add_parser("seed")
    seed_p.add_argument("folder")
    seed_p.add_argument("--key", help="where the door-to-agent key goes (default: agent.key in the VM's folder)")
    iso_p = sub.add_parser("boot-iso")
    iso_p.add_argument("source")
    iso_p.add_argument("target")
    sums_p = sub.add_parser("check-sums")
    sums_p.add_argument("sums")
    sums_p.add_argument("signature")
    sums_p.add_argument("key")
    host_p = sub.add_parser("host")
    host_p.add_argument("--no-controller", action="store_true")
    sub.add_parser("netcheck")
    args = parser.parse_args(argv)

    if args.command == "vm-config":
        from action_agent import config

        print(config.as_json(config.load()))
        return 0
    if args.command == "seed":
        from action_agent import config, seed

        c = config.load()
        for path in seed.write(c, Path(args.folder), Path(args.key or config.agent_key_file(c))):
            print(f"seed: wrote {path.name}")
        return 0
    if args.command == "boot-iso":
        from action_agent import bootiso

        try:
            old, new = bootiso.make(Path(args.source), Path(args.target))
        except bootiso.IsoError as exc:
            print(f"boot-iso: {exc}; nothing written")
            return 1
        print(f"boot-iso: autoinstall added to the boot menu (md5 {old} -> {new}); md5sum.txt updated")
        return 0
    if args.command == "check-sums":
        from action_agent import config, pgp

        c = config.load()
        try:
            sums = Path(args.sums).read_bytes()             # read once: the line printed is from these bytes
            by = pgp.verify(sums, Path(args.signature).read_bytes(), Path(args.key).read_bytes(),
                            config.UBUNTU_SIGNER_FINGERPRINT)
        except (OSError, pgp.SignatureError) as exc:
            print(f"check-sums: NOT signed by Ubuntu's CD image key: {exc}")
            return 1
        try:
            digest, name = pgp.release_iso(sums, c.match, c.release_version)
        except pgp.SignatureError as exc:
            print(f"check-sums: signed by {by}, but {exc}")
            return 1
        print(f"check-sums: signed by {by}")
        print(f"ISO {digest} {name}")
        return 0
    if args.command == "host":
        return _host(args)
    return _netcheck(args)


if __name__ == "__main__":
    sys.exit(main())
