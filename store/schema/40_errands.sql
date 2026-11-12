-- errands: the user's own to-do list. DURABLE: the user's own data, never rebuilt, kept
-- nowhere else. Durable tables never reference rebuilt ones by foreign key (a test holds this).
-- Idempotent. Described in store/catalog/errands.yaml. Stage D builds the page that keeps it.

create schema if not exists errands;

create table if not exists errands.errands (
    errand_id    bigint      generated always as identity primary key,
    title        text        not null check (length(title) between 1 and 200),
    notes        text,
    due_on       date,
    state        text        not null default 'open' check (state in ('open', 'done', 'dropped')),
    done_at      timestamptz,
    source       text        not null check (source in ('page', 'assistant', 'demo')),
    created_at   timestamptz not null default now(),
    updated_at   timestamptz not null default now(),
    check ((state = 'done') = (done_at is not null))
);
create index if not exists errands_open on errands.errands (due_on) where state = 'open';
