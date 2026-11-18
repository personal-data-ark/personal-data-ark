"""The action agent's VM, from this machine (stage J).

    python -m action_agent vm-config            the settings as the VM scripts read them (JSON), with the wall's rules
    python -m action_agent seed FOLDER [--key F]  write the seed's user-data and meta-data into FOLDER, with a
                                                new door-to-agent key (also written to F, never printed)
    python -m action_agent stage-seed           a rebuild's seed for the SYSTEM task, in your staging folder (DR-64):
                                                user-data with a new key, the ISO, seed.json with their SHA-256
    python -m action_agent register-prepare [--out FILE]
                                                as your daily account, never elevated (DR-64): what register.ps1
                                                registers (the settings, your account, the scripts' SHA-256), in
                                                your own folder, with the checkout's git state printed beside it
    python -m action_agent boot-iso SRC DST     a copy of the Ubuntu Server ISO that installs unattended
    python -m action_agent check-sums SUMS SIG KEY
        whether SHA256SUMS (SUMS) carries a valid signature (SIG, SHA256SUMS.gpg) by Ubuntu's CD image
        key (KEY, a key file whose fingerprint must be the pinned one; DR-56), and lists one ISO of the
        settings' release's newest point release it names (its name carries the release's version and
        ends with image.match): exit 0
        and a last line "ISO <sha256> <name>" from the verified bytes (the build uses that line alone), 1 not
    python -m action_agent host [--no-controller] [--no-act-link]
        the host side, kept running while the VM runs, as you (it refuses to run elevated): the proxy (the VM's one way out), the
        host-side door (127.0.0.1 alone, a token made at each start in secrets/door.token), the
        page's controller (start, stop, rebuild from the page) and the act link (stage K: the
        gateway's approved actions to the door, their reports back; action_agent/gate.py). Its
        start prints the page's approval key's fingerprint (pinned the first time in
        secrets/page-approval.pub; DR-68), to compare with the one an action card shows
    python -m action_agent netcheck             the VM's network check through the door: passes when only
                                                the proxy answers (exit 0 passed, 1 not passed, 2 could not ask)
    python -m action_agent secure-secrets [--check]
        once, as you (never elevated): lock the checkout's secrets/ folder and every file in it, and
        settings.yaml and deploy/.env (the store's passwords), to you, SYSTEM and the Administrators,
        inheriting nothing (POSIX: a container's secret 0640 to the group 10001, its readers', DR-90),
        and say what changed; --check only says what is
        not locked (exit 0 all locked, 1 not). The host side refuses to start, and refuses to trust a
        pinned key or a token, while another account could change them (Part K's second fix round, M2)

Once the live Ark runs from its release copy (deploy/README.md, "The live copy"), host, register-prepare,
stage-seed, netcheck, secure-secrets and seed run from the copy and its .venv: from a development checkout
they are refused, and in a copy without its secrets/ folder the host side is refused (DR-125).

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
HANDED_FILE = REPO / "secrets" / "door-handed.txt"


# What runs as the live Ark on this machine (DR-125): from the release copy alone, once one is in use.
LIVE_COMMANDS = frozenset({"host", "register-prepare", "stage-seed", "netcheck", "secure-secrets", "seed"})
# What reads or makes the host side's secrets: refused in a release copy without its secrets/ folder.
SECRET_COMMANDS = frozenset({"host", "netcheck", "stage-seed", "seed"})


def where_problem(command: str, repo: Path = REPO) -> str | None:
    """Why `command` may not run from `repo`, or None: a development checkout while the live Ark runs from
    its release copy (the host side would find no secrets there and make a new door token, pin the page's
    approval key afresh, and run the checkout's code), or a release copy whose secrets/ was not moved in."""
    from pda import release

    moved = release.refusal(command, repo)
    if moved:
        return moved
    if command in SECRET_COMMANDS and release.is_release(repo) and not (repo / "secrets").is_dir():
        return (f"{command}: refused: this release copy ({repo}) has no secrets/ folder. Move the live stack's "
                "secrets/ from the checkout into it (deploy/README.md, \"The live copy\", step 3): it is never made "
                "afresh here, which would make a new door token and pin the page's approval key anew")
    return None


def _host(args) -> int:
    from action_agent import approval, config, controller, door, gate, proxy, secret_files, tasks

    if tasks.is_elevated():
        # As register-prepare: the host side runs as the daily account (round 1 review, infrastructure L5).
        # Elevated, the checkout's code (writable by that account) would run with an administrator's token,
        # and the secrets it writes would be made as the Administrators'.
        print("host: not started: this runs as your daily account, not elevated: open an ordinary window and "
              "run it there")
        return 2
    c = config.load()
    checks = {"host": c.host_address, "proxy_port": c.proxy_port, "door_port": c.door_port}
    try:
        secret_files.locked_folder(TOKEN_FILE.parent)
        token = door.new_token(TOKEN_FILE)
    except secret_files.Unsafe as exc:
        print(f"host: not started: {exc}")
        return 2
    key_file = Path(config.agent_key_file(c))
    to_agent = door.DoorConfig(token, c.vm_address, c.agent_port, checks, key=lambda: door.read_key(key_file),
                               approval_key=approval.pinned_bytes, handed_file=HANDED_FILE)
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
        ctl = controller.Controller(c.vm_name, lambda m: None, rebuilt=lambda: controller.wait_rebuilt(health, wall),
                                    tasks=tasks.Tasks(c))
        threading.Thread(target=controller.link_forever, args=(c.project, ctl), kwargs={"stop": stop},
                         daemon=True).start()
        how = {"registered": "through its SYSTEM tasks", "stale": "through its SYSTEM tasks (older than the "
               "repository's scripts or settings: run register-prepare as you, then register.ps1 again as administrator)",
               "none": "through vm.ps1 as you (no tasks registered: run register-prepare as you, then register.ps1 once, "
               "as administrator)"}
        print(f"controller: the page's VM controls, for {c.vm_name} alone, {how[tasks.Tasks(c).status()]}", flush=True)

    # The page's approval key (DR-68): its fingerprint, to compare with the one an action card shows.
    print(approval.refresh(c.project), flush=True)
    if not args.no_act_link:
        threading.Thread(target=gate.link_forever, args=(c.project, gate.door_caller(c.door_port, lambda: token)),
                         kwargs={"stop": stop, "before": lambda: approval.refresh(c.project)}, daemon=True).start()
        print(f"act link: the gateway's approved actions (compose project {c.project}) to the door", flush=True)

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
    from action_agent import config, gate, secret_files

    c = config.load()
    try:
        token = (secret_files.read(TOKEN_FILE) or "").strip()
    except secret_files.Unsafe as exc:
        print(f"netcheck: the door token is not trusted: {exc}")
        return 2
    except (OSError, UnicodeError):
        token = ""
    if not token:
        print("netcheck: no door token: start the host side first (python -m action_agent host)")
        return 2
    request = urllib.request.Request(f"http://127.0.0.1:{c.door_port}/v1/door/netcheck", data=b"{}", method="POST",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with gate.local_opener().open(request, timeout=200) as response:
            found = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        print(f"netcheck: the door answered {exc.code} ({json.loads(exc.read() or b'{}').get('error', '?')})")
        return 2
    except OSError as exc:
        print(f"netcheck: the door did not answer ({type(exc).__name__}): is the host side running?")
        return 2
    print("\n".join(found["lines"]))
    return 0 if found["passed"] else 1


def _settings(args):
    """The settings: the prepared text an elevated run hands over (--config, J3's third review H1), else settings.yaml."""
    from action_agent import config

    if getattr(args, "config", None):
        return config.from_prepared(Path(args.config).read_text(encoding="utf-8"))
    return config.load()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m action_agent", description="The action agent's VM, from this machine.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("vm-config")
    seed_p = sub.add_parser("seed")
    seed_p.add_argument("folder")
    seed_p.add_argument("--key", help="where the door-to-agent key goes (default: agent.key in the VM's folder)")
    seed_p.add_argument("--config", help="the prepared settings an elevated run checked (build.ps1), instead of settings.yaml")
    sub.add_parser("stage-seed")
    prep_p = sub.add_parser("register-prepare")
    prep_p.add_argument("--out", help="where the prepared registration goes (default: your local application data)")
    iso_p = sub.add_parser("boot-iso")
    iso_p.add_argument("source")
    iso_p.add_argument("target")
    sums_p = sub.add_parser("check-sums")
    sums_p.add_argument("sums")
    sums_p.add_argument("signature")
    sums_p.add_argument("key")
    sums_p.add_argument("--config", help="the prepared settings an elevated run checked (build.ps1), instead of settings.yaml")
    host_p = sub.add_parser("host")
    host_p.add_argument("--no-controller", action="store_true")
    host_p.add_argument("--no-act-link", action="store_true")
    sub.add_parser("netcheck")
    secure_p = sub.add_parser("secure-secrets")
    secure_p.add_argument("--check", action="store_true", help="only say what is not locked")
    secure_p.add_argument("--folder", help=argparse.SUPPRESS)        # the tests' own folder, never the checkout's
    args = parser.parse_args(argv)

    # An elevated build's own commands (seed --config, from the administrator's copy) and the tests' folder
    # (secure-secrets --folder) are not the live Ark's.
    if args.command in LIVE_COMMANDS and not getattr(args, "config", None) and not getattr(args, "folder", None):
        problem = where_problem(args.command)
        if problem:
            print(problem)
            return 2
    if args.command == "vm-config":
        from action_agent import config

        print(config.as_json(config.load()))
        return 0
    if args.command == "seed":
        from action_agent import config, seed

        from action_agent import secret_files

        c = _settings(args)
        try:
            written = seed.write(c, Path(args.folder), Path(args.key or config.agent_key_file(c)))
        except secret_files.Unsafe as exc:
            print(f"seed: not written: {exc}")
            return 1
        for path in written:
            print(f"seed: wrote {path.name}")
        return 0
    if args.command == "stage-seed":
        from action_agent import config, secret_files, tasks
        c = config.load()
        staged = tasks.Tasks(c).staging
        try:
            found = tasks.prepare_seed(c, staged)
        except (tasks.SeedError, OSError, secret_files.Unsafe) as exc:
            print(f"stage-seed: {exc}; nothing staged")
            return 1
        print(f"stage-seed: staged in {staged} (seed.iso {found['iso_bytes']} bytes, sha256 {found['iso_sha256']})")
        return 0
    if args.command == "register-prepare":
        from action_agent import config, tasks

        try:
            _, _, lines = tasks.prepare_registration(config.load(), Path(args.out) if args.out else None)
        except (tasks.RegistrationError, tasks.SeedError, OSError) as exc:
            print(f"register-prepare: {exc}; nothing prepared")
            return 1
        for line in lines:
            print(f"register-prepare: {line}")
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

        c = _settings(args)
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
    if args.command == "secure-secrets":
        from action_agent import secret_files

        # The checkout's secrets/, settings.yaml and deploy/.env (crypto-auth L1); the tests' folder alone with --folder.
        if args.folder:
            return secret_files.main(Path(args.folder), args.check)
        return secret_files.main(secret_files.SECRETS, args.check, also=secret_files.ALSO)
    return _netcheck(args)


if __name__ == "__main__":
    sys.exit(main())
