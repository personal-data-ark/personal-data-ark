-- bronze: what a source gave, as given. Rebuilt from the source by the pipeline (stage C);
-- nothing here is the user's own writing kept nowhere else. Idempotent.
-- Every table and column is described in store/catalog/*.yaml.

create schema if not exists bronze;

-- One message's headers, as the mailbox gave them, and its plain-text body (DR-390).
create table if not exists bronze.mail_messages (
    account      text        not null,
    folder       text        not null,
    uidvalidity  bigint      not null,
    uid          bigint      not null,
    message_id   text,
    in_reply_to  text,
    refs         text,
    header_from  text,
    header_to    text,
    header_cc    text,
    header_date  text,
    subject      text,
    received_at  timestamptz not null,
    flags        text[]      not null default '{}',
    size_bytes   integer     not null check (size_bytes >= 0),
    sha256       text        not null check (sha256 ~ '^[0-9a-f]{64}$'),
    loaded_at    timestamptz not null,
    list_mail    boolean,
    body         text,
    primary key (account, folder, uidvalidity, uid)
);
-- list_mail came with the second round of the whole-system review (DR-88): applying this file again
-- adds it to an older store, null on the rows already read (the mail source reads those again once).
alter table bronze.mail_messages add column if not exists list_mail boolean;
-- body came with the demo's mail bodies (DR-390): applying this file again adds it to an older store, null on
-- the rows already read (the mail source reads those again once; a message without text keeps '').
alter table bronze.mail_messages add column if not exists body text;

-- One calendar event (a VEVENT) as the calendar file gave it; a recurring event is one row
-- with its rule, an overridden occurrence another row with its recurrence id.
create table if not exists bronze.calendar_events (
    calendar       text        not null,
    uid            text        not null,
    recurrence_id  text        not null default '',
    summary        text,
    location       text,
    description    text,
    organizer      text,
    attendees      text[]      not null default '{}',
    starts_at      timestamptz not null,
    ends_at        timestamptz,
    all_day        boolean     not null,
    rrule          text,
    status         text,
    sequence       integer     not null default 0,
    start_tzid     text,
    exdates        timestamptz[] not null default '{}',
    sha256         text        not null check (sha256 ~ '^[0-9a-f]{64}$'),
    loaded_at      timestamptz not null,
    primary key (calendar, uid, recurrence_id)
);
-- start_tzid and exdates came with the sources (stage C), after the first stores were made:
-- applying this file again adds them there (at the end); on a fresh store this does nothing.
alter table bronze.calendar_events add column if not exists start_tzid text;
alter table bronze.calendar_events add column if not exists exdates timestamptz[] not null default '{}';
