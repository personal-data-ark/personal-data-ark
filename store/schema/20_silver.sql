-- silver: clean records, one per thing, parsed from bronze by code. Rebuilt (stage C).
-- Idempotent. Described in store/catalog/*.yaml.

create schema if not exists silver;

-- One message: who wrote it to whom, when, in which thread, and whether it was answered.
create table if not exists silver.mail (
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
    in_reply_to    text,
    answered       boolean     not null default false,
    sha256         text        not null check (sha256 ~ '^[0-9a-f]{64}$'),
    list_mail      boolean     not null default false
);
-- list_mail came with the second round of the whole-system review (DR-88): an older store's rows count
-- as list mail until the sources' next run rebuilds silver from bronze, which sets it.
alter table silver.mail add column if not exists list_mail boolean not null default true;
alter table silver.mail alter column list_mail set default false;
-- thread_proven (DR-101) went with the user's decision of 2026-11-18 (DR-104): below full nothing shows a
-- thread, so nothing reads it.
alter table silver.mail drop column if exists thread_proven;
-- answered_flag came with the same decision (DR-104): the server's \Answered flag alone, what basics and
-- summary read. An older store's rows read "no reply yet" below full until the sources' next run
-- rebuilds silver from bronze, which sets it.
alter table silver.mail add column if not exists answered_flag boolean not null default false;
-- body came with the demo's mail bodies (DR-390): the kept copy's plain-text body, null on an older store's
-- rows until the sources' next run rebuilds silver from bronze.
alter table silver.mail add column if not exists body text;
create index if not exists mail_thread on silver.mail (thread_key, sent_at);
