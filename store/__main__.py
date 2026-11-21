"""The data store's commands.

    python -m store migrate [--test]
        apply the schema files again to the running store's two databases (the user's and the
        demo's), inside the store's own container (`docker compose exec`): no port, no copy;
        then make each service's own role where it is missing and grant it what it needs
        (store/initdb/20_roles.sh, DR-32), with the passwords of the settings; and set the store's
        superuser's password to the settings' store.password (the image sets it at the first start
        alone, so a store made with the example's would keep it).

The schema files are idempotent (`create ... if not exists`, and an `alter table ... add column
if not exists` for each column added after stores were first made), so migrating is safe on a
store that holds your data: it adds what is missing and changes nothing that is there. A fresh
store gets the schemas from its first start; a store made by an earlier stage gets the newer
columns from this command, and its services' roles. Never delete the store's volume (`down -v`)
to bring it up to date. The roles' names and passwords are handed to the container by name
(`exec -e NAME`, the value from this command's environment), never on a command line.

A store that holds your own data is marked so in its own database (`pda.own_data`, DR-125) by the first
start or migrate whose settings say your own data (an existing live store: its next migrate from the
release copy); on a marked store the init script refuses, before any schema file or password, every
password that is one of the example's (handed as PDA_STORE_DEMO_PASSWORDS), whatever the settings say.
Without --test, migrate is refused in a development checkout while a release copy is in use (DR-118):
the live project's store is the copy's. Once applied, it names the calendar's window in use (DR-246).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
COMPOSE_FILE = REPO / "deploy" / "compose.yaml"
# Run inside the store's container, where the init script's variables are set.
APPLY = ('set -eu; PDA_STORE_CHECK_ONLY=1 sh /docker-entrypoint-initdb.d/20_roles.sh; '
         'for db in "$POSTGRES_DB" "$PDA_DEMO_DATABASE"; do '
         'for f in /pda/schema/*.sql; do psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d "$db" -f "$f"; done; '
         'echo "data store: schemas applied to $db"; done; sh /docker-entrypoint-initdb.d/20_roles.sh')
ROLE_VARIABLES = tuple(f"PDA_STORE_{name}_{key}" for name in ("SOURCES", "PAGE", "GATEWAY", "PAGE_DEV")
                       for key in ("USER", "PASSWORD"))
SUPERUSER_VARIABLE = "PDA_STORE_SUPERUSER_PASSWORD"   # store.password: the superuser's, set again on each migrate
DEMO_VARIABLE = "PDA_STORE_DEMO_PASSWORDS"            # the example's passwords, which a marked store refuses
OWN_VARIABLE = "PDA_STORE_OWN_DATA"                   # 1: the settings serve your own data (marks the store)


def migrate_command(project: str, own: bool = False) -> list[str]:
    names = (*ROLE_VARIABLES, SUPERUSER_VARIABLE, DEMO_VARIABLE, *((OWN_VARIABLE,) if own else ()))
    handed = [arg for name in names for arg in ("-e", name)]
    return ["docker", "compose", "-p", project, "-f", str(COMPOSE_FILE), "exec", "-T", *handed, "store",
            "sh", "-c", APPLY]


def migrate(args) -> int:
    from pda import release
    from pda import settings as settings_module

    # pda.release's one shared check (DR-130): --test, the tests' project, is the one exemption it names
    moved = release.gate("store", "migrate", args, what="store: migrate")
    if moved:
        print(moved, file=sys.stderr)
        return 2
    settings = settings_module.load()
    problem = settings_module.demo_password_problem(settings)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    project = settings.get("compose.test_project" if args.test else "compose.project")
    own = bool(settings_module.own_data(settings)) and not args.test
    env = {**os.environ, **settings.compose_env(test=args.test), SUPERUSER_VARIABLE: settings.get("store.password"),
           DEMO_VARIABLE: " ".join(sorted(settings_module.example_passwords()))}
    if own:
        env[OWN_VARIABLE] = "1"
    result = subprocess.run(migrate_command(project, own), env=env, cwd=REPO, text=True, capture_output=True,
                            timeout=300)
    sys.stdout.write(result.stdout)
    if result.returncode != 0:
        sys.stderr.write(result.stderr)
        print("store: migrate failed; is the store running (docker compose ... up -d store)?", file=sys.stderr)
        return 1
    # the calendar's window in use (DR-246): a settings file copied from before G1 keeps no narrower one unseen
    print(settings_module.calendar_window_line(settings))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m store", description="The Ark's data store.")
    sub = parser.add_subparsers(dest="command", required=True)
    m = sub.add_parser("migrate", help="apply the schema files again to the running store (safe on your data)")
    m.add_argument("--test", action="store_true", help="the tests' project instead of yours")
    args = parser.parse_args(argv)
    return migrate(args)


if __name__ == "__main__":
    sys.exit(main())
