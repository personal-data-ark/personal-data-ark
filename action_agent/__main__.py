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
    python -m action_agent host [--no-controller] [--no-act-link] [--anew]
        the host side, kept running while the VM runs, as you (it refuses to run elevated): the proxy (the VM's one way out), the
        host-side door (127.0.0.1 alone, a token made at each start in secrets/door.token), the
        page's controller (start, stop, rebuild from the page) and the act link (stage K: the
        gateway's approved actions to the door, their reports back; action_agent/gate.py). Its
        start prints the page's approval key's fingerprint (pinned the first time in
        secrets/page-approval.pub; DR-68), to compare with the one an action card shows. Once a VM is
        built (its agent.key) or its tasks registered, it refuses to start without the pinned key and the
        door's record of cards passed on (secrets/door-handed.txt), never pinning anew in silence (DR-132);
        --anew, said loudly, pins the key the page shows now where none is pinned and starts the record where
        none is, for when they are truly lost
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
they are refused (DR-125), as they are when whether a copy is in use cannot be told (DR-129); every command
asks pda.release's one shared check (DR-130). In a copy without its secrets/ folder, host, netcheck,
stage-seed and seed are refused (DR-125); in any folder, once a VM is built or registered, host,
stage-seed and seed need the keys themselves, not just a secrets/ folder (DR-132).

The scripts that change Hyper-V are action_agent/vm/build.ps1 (as administrator, once) and
action_agent/vm/vm.ps1 (start, stop, rebuild, state: the controller runs it).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TOKEN_FILE = REPO / "secrets" / "door.token"
HANDED_FILE = REPO / "secrets" / "door-handed.txt"


# What reads or makes the host side's secrets: refused in a release copy without its secrets/ folder (DR-125).
SECRET_COMMANDS = frozenset({"host", "netcheck", "stage-seed", "seed"})
# What reads or makes the host side's keys: refused, once a VM is built or registered, without the keys
# themselves, whatever folder is there (DR-132).
KEY_COMMANDS = frozenset({"host", "stage-seed", "seed"})
PAGE_KEY_NAME = "page-approval.pub"


def _there(path: Path) -> bool:
    """`path` is there; a path that cannot even be looked at counts as there (a VM's folder locked to its
    builder: can't tell is never "no VM")."""
    try:
        os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    return True


def vm_in_use() -> str | None:
    """What says a VM is set up for this machine's settings (its agent.key, or its registered tasks), or None."""
    from action_agent import config, tasks

    c = config.load()
    key = Path(config.agent_key_file(c))
    if _there(key):
        return f"the VM's key {key}"
    if tasks.Tasks(c).registered() is not None:
        return "its registered tasks"
    return None


def missing_keys(command: str, repo: Path) -> list[str]:
    """The keys `command` needs that are not in `repo`'s secrets/: the pinned page key, and for the host side
    the door's record of cards passed on (each a file of its own, never the folder alone)."""
    need = [PAGE_KEY_NAME, HANDED_FILE.name] if command == "host" else [PAGE_KEY_NAME]
    return [name for name in need if not _there(Path(repo) / "secrets" / name)]


def where_problem(command: str, repo: Path | None = None, args=None) -> str | None:
    """Why `command` may not run from `repo`, or None: pda.release's one shared check (DR-130: a development
    checkout while the live Ark runs from its release copy, or that cannot be told), then, once a VM is built
    or registered, the host side's keys missing (DR-132: the host side would pin the page's approval key anew
    and start the door's record of cards empty, in silence)."""
    from pda import release

    repo = Path(release.REPO if repo is None else repo)
    moved = release.gate("action_agent", command, args, repo=repo, what=command)
    if moved:
        return moved
    if getattr(args, "config", None):
        return None                     # seed --config: the elevated build's own (pda.release's list names it)
    try:
        copy = release.is_release(repo)
    except release.Unknown as exc:
        return f"{command}: refused: whether this folder is the live Ark's release copy cannot be told (DR-129): {exc}"
    if command in SECRET_COMMANDS and copy and not _there(repo / "secrets"):
        return (f"{command}: refused: this release copy ({repo}) has no secrets/ folder. Move the live stack's "
                "secrets/ from the checkout into it (deploy/README.md, \"The live copy\", step 3): it is never made "
                "afresh here, which would make a new door token and pin the page's approval key anew")
    if command not in KEY_COMMANDS or getattr(args, "anew", False):
        return None                     # host --anew: said loudly at its start
    missing = missing_keys(command, repo)
    if not missing:
        return None
    try:
        found = vm_in_use()
    except Exception as exc:  # noqa: BLE001 - settings that cannot be read: whether a VM is there cannot be told
        found = f"whether one is cannot be told: {type(exc).__name__}"
    if found is None:
        return None
    names = " and ".join(f"secrets/{name}" for name in missing)
    return (f"{command}: refused: {names} {'is' if len(missing) == 1 else 'are'} not in {repo}, and a VM is set up "
            f"for these settings ({found}). Without them the host side would pin whatever key the page shows anew "
            "and let a card passed on before through once more. If the live Ark moved, move them from where it "
            "ran before (the checkout's secrets/: deploy/README.md, \"The live copy\"). If they are truly lost (the "
            "page was not up at the host side's first start, or no action has passed yet), start the host side "
            "once with --anew: it pins the key the page shows now (compare its fingerprint with the page's) and "
            "starts the record empty")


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
    if getattr(args, "anew", False):
        print("host: --anew: WITHOUT THE PINNED KEY OR THE DOOR'S RECORD: where secrets/page-approval.pub is "
              "missing, the key the page shows now is pinned; where the record is missing, it starts empty. A key "
              "file still there is kept (delete it first to pin anew). Compare the fingerprint below with the one "
              "on the page before you approve anything; then rebuild the VM so its seed carries the same key",
              flush=True)
    try:
        secret_files.locked_folder(TOKEN_FILE.parent)
        token = door.new_token(TOKEN_FILE)
        if not _there(HANDED_FILE):
            # The record of cards passed on is there from the first start on (DR-132): a later start without
            # it is a lost record, refused above, never an empty one in silence.
            secret_files.write(HANDED_FILE, "")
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
    # A first key may be pinned while the host side runs (the page started after it); once one is pinned, a
    # file that vanishes is never pinned again in silence (DR-134): that takes a restart with --anew.
    def pinned_now() -> bool:
        try:
            return approval.read_pinned(approval.PAGE_KEY_FILE) is not None
        except secret_files.Unsafe:
            return True                 # not trusted either way; refresh says why, and never pins over it

    # Any key file there at the start counts, a broken or weak one too: deleting it during the run is never
    # a way to have the page's key pinned in silence (DR-136).
    had_key = [pinned_now() or approval.PAGE_KEY_FILE.exists() or approval.PAGE_KEY_FILE.is_symlink()]

    def before() -> str:
        line = approval.refresh(c.project, may_pin=not had_key[0])
        had_key[0] = had_key[0] or pinned_now()
        return line

    if not args.no_act_link:
        threading.Thread(target=gate.link_forever, args=(c.project, gate.door_caller(c.door_port, lambda: token)),
                         kwargs={"stop": stop, "before": before}, daemon=True).start()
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
    host_p.add_argument("--anew", action="store_true", help="start without the pinned approval key or the door's "
                        "record of cards passed on, said loudly: pins the key the page shows where none is pinned, "
                        "starts the record where none is (DR-132): only when they are truly lost")
    sub.add_parser("netcheck")
    secure_p = sub.add_parser("secure-secrets")
    secure_p.add_argument("--check", action="store_true", help="only say what is not locked")
    secure_p.add_argument("--folder", help=argparse.SUPPRESS)        # the tests' own folder, never the checkout's
    args = parser.parse_args(argv)

    # pda.release's one shared check, for every subcommand (DR-130): its list names the elevated build's own
    # (seed --config, from the administrator's copy) and the tests' folder (secure-secrets --folder) by
    # command, never by an argument some other command happens to have.
    problem = where_problem(args.command, args=args)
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
