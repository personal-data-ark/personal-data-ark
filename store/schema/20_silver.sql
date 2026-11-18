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
-- thread_proven came with the third round of the whole-system review (DR-101): an older store's rows count
-- in no thread below full until the sources' next run rebuilds silver from bronze, which sets it.
alter table silver.mail add column if not exists thread_proven boolean not null default false;
create index if not exists mail_thread on silver.mail (thread_key, sent_at);
