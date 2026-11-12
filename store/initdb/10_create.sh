#!/bin/sh
# Runs once, when the data store's volume is first made (the Postgres image's init hook):
# makes the demo database beside the main one, marks each as what it is, and applies the store's
# schemas to both. The schema files are idempotent, so a later stage can apply them again to an
# existing store. The mark (a comment on the demo database, and on no other) is what the made-up
# life's SQL checks before it replaces any row: demo/files.py holds the same words.
set -eu

demo="${PDA_DEMO_DATABASE:-store_demo}"
case "$demo" in
    "" | [!a-z_]* | *[!a-z0-9_]*)
        echo "data store: the demo database's name '$demo' is not a plain lower-case identifier" >&2
        exit 1 ;;
esac
if [ "$demo" = "$POSTGRES_DB" ]; then
    echo "data store: the demo database must not be the user's own database ($POSTGRES_DB)" >&2
    exit 1
fi

psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d postgres -c "create database \"$demo\""
psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d postgres \
    -c "comment on database \"$demo\" is 'personal-data-ark: the made-up life''s database'"
# The user's own database carries its own mark (store/__init__.py holds the same words): what
# writes the user's data writes only a database carrying it.
psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d postgres \
    -c "comment on database \"$POSTGRES_DB\" is 'personal-data-ark: the user''s own database'"

for db in "$POSTGRES_DB" "$demo"; do
    for f in /pda/schema/*.sql; do
        psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d "$db" -f "$f"
    done
    echo "data store: schemas applied to $db"
done
