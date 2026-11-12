-- gold: the shapes the gateway reads. Rebuilt from silver (and bronze for the calendar) by the
-- pipeline (stage C). Idempotent. Described in store/catalog/*.yaml.

create schema if not exists gold;

-- One correspondent per week: how many messages each way, and how many still wait on a reply.
create table if not exists gold.mail_patterns (
    account          text        not null,
    correspondent    text        not null,
    week_start       date        not null,
    messages_in      integer     not null default 0 check (messages_in >= 0),
    messages_out     integer     not null default 0 check (messages_out >= 0),
    awaiting_reply   integer     not null default 0 check (awaiting_reply >= 0),
    last_in_at       timestamptz,
    last_out_at      timestamptz,
    primary key (account, correspondent, week_start)
);

-- One day of the calendar: how many events, and how much of the day they take.
create table if not exists gold.calendar_days (
    day              date        primary key,
    events           integer     not null default 0 check (events >= 0),
    all_day_events   integer     not null default 0 check (all_day_events >= 0),
    first_start      timestamptz,
    last_end         timestamptz,
    busy_minutes     integer     not null default 0 check (busy_minutes >= 0)
);
