#!/bin/sh
# Each service's own role in the store (DR-32), made at the store's first start (the Postgres
# image's init hook, after 10_create.sh) and again by `python -m store migrate`, which runs this
# file inside the store's container for a store made before the roles: it makes a role that is
# missing, sets each role's password to the settings' and grants it what it needs and no more.
# It never drops a role, a table or a row. The superuser (POSTGRES_USER) makes and migrates the
# store; no service connects as it.
#
#   sources   writes the mail and calendar tables (bronze, silver, gold, and gold.source_runs) and
#             reads nothing else
#   page      writes errands.errands alone; nothing of the gateway's (cards, levels and the log
#             it reaches through the gateway's page listener)
#   gateway   reads gold alone (every table and view of it, gold.errands the page's errands) and writes
#             its own (gateway.*; gateway.log by insert alone, and its full-level text wiped after the
#             hour through gateway.wipe_log_text, DR-77). No privilege on bronze, silver or errands: the
#             wall between the layers is this grant (G1, GF4, DR-243), and store/tests/test_roles.py fails
#             if one comes back. store/catalog's `read_by` says the same, object by object (GF5).
#   page_dev  the development page's (deploy/compose.page-dev.yaml): errands.errands in the
#             made-up life's database alone; it cannot even connect to the user's own
#
# Connecting is a grant too: no one may connect to either database by default (PUBLIC), each role
# only to the databases it works in.
#
# Each database's revokes and grants run as one transaction: a failure part way leaves the grants
# as they were, never a role stripped of its rights and not given them back.
set -eu

demo="${PDA_DEMO_DATABASE:-store_demo}"
for name in "$PDA_STORE_SOURCES_USER" "$PDA_STORE_PAGE_USER" "$PDA_STORE_GATEWAY_USER" "$PDA_STORE_PAGE_DEV_USER"; do
    case "$name" in
        "" | [!a-z_]* | *[!a-z0-9_]*)
            echo "data store: a role's name '$name' is not a plain lower-case identifier" >&2
            exit 1 ;;
    esac
    if [ "$name" = "$POSTGRES_USER" ]; then
        echo "data store: a service's role must not be the store's superuser ($POSTGRES_USER)" >&2
        exit 1
    fi
done
: "${PDA_STORE_SOURCES_PASSWORD:?data store: no password for the sources role (store.roles in settings.yaml)}"
: "${PDA_STORE_PAGE_PASSWORD:?data store: no password for the page role (store.roles in settings.yaml)}"
: "${PDA_STORE_GATEWAY_PASSWORD:?data store: no password for the gateway role (store.roles in settings.yaml)}"
: "${PDA_STORE_PAGE_DEV_PASSWORD:?data store: no password for the development page role (store.roles in settings.yaml)}"

# The store holds your own data (DR-125): its database `$POSTGRES_DB` is marked (`pda.own_data = on`, a
# setting of that database that its owner, the superuser, alone may set or reset; no service's role can) by
# this script alone, when the first start or `python -m store migrate` says the settings serve your own data
# (PDA_STORE_OWN_DATA=1), and never unmarked. On a marked store, or when the settings say your own data, no
# role's password nor the superuser's may be one of the example's demo passwords (PDA_STORE_DEMO_PASSWORDS,
# handed by migrate), whatever the settings in use say: a migrate run with the example's settings (a checkout
# after the live stack moved) is refused here before any password changes. A marked store whose migrate hands
# no such list is refused too.
unset PGOPTIONS
marked=$(psql -v ON_ERROR_STOP=1 -qtA -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select exists (select from pg_db_role_setting s
    join pg_database d on d.oid = s.setdatabase where d.datname = current_database() and s.setrole = 0
    and 'pda.own_data=on' = any(s.setconfig))")
own="${PDA_STORE_OWN_DATA:-0}"
if [ "$marked" = t ] || [ "$own" = 1 ]; then
    demo_passwords="${PDA_STORE_DEMO_PASSWORDS:-}"
    if [ -z "$demo_passwords" ] && [ "$marked" = t ]; then
        echo "data store: refused: this store holds your own data, and this migrate handed no list of the example's" >&2
        echo "data store: passwords to refuse: run \`python -m store migrate\` from the Ark's own release copy" >&2
        exit 1
    fi
    for pair in "store.password:${PDA_STORE_SUPERUSER_PASSWORD:-}" "sources:$PDA_STORE_SOURCES_PASSWORD"                 "page:$PDA_STORE_PAGE_PASSWORD" "gateway:$PDA_STORE_GATEWAY_PASSWORD" "page_dev:$PDA_STORE_PAGE_DEV_PASSWORD"; do
        given="${pair#*:}"
        for demo_password in $demo_passwords; do
            if [ -n "$given" ] && [ "$given" = "$demo_password" ]; then
                echo "data store: refused: this store holds your own data, and the ${pair%%:*} password handed is one of the" >&2
                echo "data store: example's demo passwords, which every clone shares; no password was changed. Run migrate from the" >&2
                echo "data store: Ark's own release copy, with its settings.yaml (deploy/README.md, \"The live copy\")" >&2
                exit 1
            fi
        done
    done
fi
# `python -m store migrate` runs this check alone first (PDA_STORE_CHECK_ONLY=1), before any schema file.
if [ "${PDA_STORE_CHECK_ONLY:-0}" = 1 ]; then
    exit 0
fi

# A password never goes on psql's command line, where another process could read it: psql reads it
# from its own environment (\getenv), set for that one command alone.
role() {  # name password: made when missing, its password the settings', never a superuser
    PDA_ROLE_PASSWORD="$2" psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d postgres -v name="$1" <<'SQL'
\getenv pass PDA_ROLE_PASSWORD
select format('create role %I login', :'name') where not exists (select from pg_roles where rolname = :'name') \gexec
select format('alter role %I login password %L nosuperuser nocreatedb nocreaterole noinherit noreplication nobypassrls',
              :'name', :'pass') \gexec
SQL
}
role "$PDA_STORE_SOURCES_USER" "$PDA_STORE_SOURCES_PASSWORD"
role "$PDA_STORE_PAGE_USER" "$PDA_STORE_PAGE_PASSWORD"
role "$PDA_STORE_GATEWAY_USER" "$PDA_STORE_GATEWAY_PASSWORD"
role "$PDA_STORE_PAGE_DEV_USER" "$PDA_STORE_PAGE_DEV_PASSWORD"

for db in "$POSTGRES_DB" "$demo"; do
    if [ "$db" = "$demo" ]; then dev_errands=on; else dev_errands=off; fi
    psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d "$db" -v sources="$PDA_STORE_SOURCES_USER" \
        -v page="$PDA_STORE_PAGE_USER" -v gateway="$PDA_STORE_GATEWAY_USER" -v database="$db" \
        -v page_dev="$PDA_STORE_PAGE_DEV_USER" -v dev_errands="$dev_errands" <<'SQL'
begin;
-- Who may connect at all: the roles that work in this database, never anyone by default.
revoke connect on database :"database" from public;
grant connect on database :"database" to :"sources", :"page", :"gateway";
revoke connect on database :"database" from :"page_dev";
-- What each role was granted before is taken back first, so a grant removed here is removed in the store.
revoke all on all tables in schema bronze, silver, gold, errands, gateway
    from :"sources", :"page", :"gateway", :"page_dev";
revoke all on all sequences in schema bronze, silver, gold, errands, gateway
    from :"sources", :"page", :"gateway", :"page_dev";
revoke all on schema bronze, silver, gold, errands, gateway from :"sources", :"page", :"gateway", :"page_dev";

grant usage on schema bronze, silver, gold to :"sources";
grant select, insert, update, delete, truncate on bronze.mail_messages, bronze.calendar_events, silver.mail,
    gold.mail_messages, gold.calendar_occurrences, gold.calendar_window, gold.people, gold.source_runs
    to :"sources";

grant usage on schema errands to :"page";
grant select, insert, update, delete on errands.errands to :"page";
grant usage, select on all sequences in schema errands to :"page";

-- Gold alone (G1, GF4, DR-243): no usage on bronze, silver or errands, so nothing there can be selected,
-- however a grant on one of their objects came about.
grant usage on schema gold, gateway to :"gateway";
grant select on all tables in schema gold to :"gateway";
grant select, insert, update, delete on all tables in schema gateway to :"gateway";
revoke update, delete on gateway.log from :"gateway";
-- The one change to the log it may ask for: full-level text wiped after the hour (DR-77).
grant execute on function gateway.wipe_log_text(timestamptz) to :"gateway";
grant usage, select on all sequences in schema gateway to :"gateway";

\if :dev_errands
grant connect on database :"database" to :"page_dev";
grant usage on schema errands to :"page_dev";
grant select, insert, update, delete on errands.errands to :"page_dev";
grant usage, select on all sequences in schema errands to :"page_dev";
\endif
commit;
SQL
    echo "data store: roles granted in $db"
done

# The superuser's own password, set again from the settings when `python -m store migrate` hands it
# (PDA_STORE_SUPERUSER_PASSWORD): the image sets it only at the store's first start, so a store made
# with the example's password would keep it after the settings were given one of their own.
if [ -n "${PDA_STORE_SUPERUSER_PASSWORD:-}" ]; then
    psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d postgres -v name="$POSTGRES_USER" <<'SQL'
\getenv pass PDA_STORE_SUPERUSER_PASSWORD
select format('alter role %I password %L', :'name', :'pass') \gexec
SQL
    echo "data store: the superuser's password set from the settings"
fi

# Marked once the settings say your own data (the first start, or the next migrate of a store made before
# the mark): kept for good.
if [ "$own" = 1 ] && [ "$marked" != t ]; then
    psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d postgres -v database="$POSTGRES_DB" <<'SQL'
alter database :"database" set pda.own_data = 'on';
SQL
    echo "data store: $POSTGRES_DB marked as holding your own data"
fi
