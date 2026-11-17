#!/bin/sh
# Each service's own role in the store (DR-32), made at the store's first start (the Postgres
# image's init hook, after 10_create.sh) and again by `python -m store migrate`, which runs this
# file inside the store's container for a store made before the roles: it makes a role that is
# missing, sets each role's password to the settings' and grants it what it needs and no more.
# It never drops a role, a table or a row. The superuser (POSTGRES_USER) makes and migrates the
# store; no service connects as it.
#
#   sources   writes the mail and calendar tables (bronze, silver, gold) and reads nothing else
#   page      writes errands.errands alone; nothing of the gateway's (cards, levels and the log
#             it reaches through the gateway's page listener)
#   gateway   reads the domain tables (mail, calendar, errands) and writes its own (gateway.*;
#             gateway.log by insert alone, and its full-level text wiped after the hour through
#             gateway.wipe_log_text, DR-77)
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
    gold.mail_patterns, gold.calendar_days to :"sources";

grant usage on schema errands to :"page";
grant select, insert, update, delete on errands.errands to :"page";
grant usage, select on all sequences in schema errands to :"page";

grant usage on schema bronze, silver, gold, errands, gateway to :"gateway";
grant select on bronze.mail_messages, bronze.calendar_events, silver.mail, gold.mail_patterns,
    gold.calendar_days, errands.errands to :"gateway";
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
