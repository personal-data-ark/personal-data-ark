-- gold: the curated records every reader reads (G1, docs/designs/gold-first.md; DR-240). Rebuilt from silver
-- and bronze by the sources (sources/gold.py), with the rules of the user's own side decided there once
-- (sources/people.py); the gateway's role may read this schema and no other layer (DR-243). Idempotent.
-- Described in store/catalog/*.yaml. gold.errands, a view of the page's table, is in 45_gold_errands.sql
-- (after the errands schema exists).

create schema if not exists gold;

-- The two aggregate tables built before G1 were read by nothing (GF3): gold is derived, so they are dropped
-- here (DR-242 amends "never drop a table" for derived gold alone; before any tag, DR-126).
drop table if exists gold.mail_patterns;
drop table if exists gold.calendar_days;

-- One message (silver's rows), with what the levels read and the user's own side decided at build.
create table if not exists gold.mail_messages (
    message_key    text        primary key,
    account        text        not null,
    folder         text        not null,
    direction      text        not null check (direction in ('in', 'out')),
    from_address   text,
    from_name      text,
    to_addresses   text[]      not null default '{}',
    cc_addresses   text[]      not null default '{}',
    subject        text,
    sent_at        timestamptz not null,
    thread_key     text        not null,
    thread_size    integer     not null check (thread_size >= 1),
    in_reply_to    text,
    answered       boolean     not null default false,
    answered_flag  boolean     not null default false,
    list_mail      boolean     not null default true,
    sha256         text        not null check (sha256 ~ '^[0-9a-f]{64}$'),
    own_side       boolean     not null default false,
    body           text
);
-- body came with the demo's mail bodies (DR-390), read at full alone: applying this file again adds it to an
-- older store, null until the sources' next run rebuilds gold.
alter table gold.mail_messages add column if not exists body text;
create index if not exists mail_messages_sent_at on gold.mail_messages (sent_at);

-- One occurrence of a calendar event in the window around the run (GF12).
create table if not exists gold.calendar_occurrences (
    calendar       text        not null,
    uid            text        not null,
    recurrence_id  text        not null default '',
    event_sha256   text        not null check (event_sha256 ~ '^[0-9a-f]{64}$'),
    starts_at      timestamptz not null,
    ends_at        timestamptz,
    all_day        boolean     not null,
    moved          boolean     not null default false,
    recurring      boolean     not null default false,
    status         text,
    summary        text,
    location       text,
    description    text,
    organizer      text,
    attendees      text[]      not null default '{}',
    own_event      boolean     not null default false
);
create index if not exists calendar_occurrences_starts_at on gold.calendar_occurrences (starts_at);

-- The window the occurrences were worked out for: one row, written with them.
create table if not exists gold.calendar_window (
    one        boolean     primary key default true check (one),
    first_day  date        not null,
    last_day   date        not null check (last_day >= first_day),
    timezone   text        not null,
    events     integer     not null check (events >= 0)
);

-- One address the records give: the gateway's people directory, built by the sources (DR-75, DR-88).
create table if not exists gold.people (
    address         text        primary key,
    ordinal         integer     not null check (ordinal >= 0),
    names           text[]      not null default '{}',
    is_self         boolean     not null default false,
    is_org          boolean     not null default false,
    in_directory    boolean     not null default false,
    correspondent   boolean     not null default false,
    outsider_names  text[]      not null default '{}'
);

-- One configured source (a mailbox or a calendar): its last try and last good run, written by the runner,
-- failures included (DR-20; GF8, which G2 reads).
create table if not exists gold.source_runs (
    kind         text        not null check (kind in ('mail', 'calendar')),
    source       text        not null,
    last_try     timestamptz not null,
    last_good    timestamptz,
    failed       boolean     not null default false,
    primary key (kind, source)
);
