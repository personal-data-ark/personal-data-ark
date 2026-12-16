-- gateway: the gateway's own tables. DURABLE: never rebuilt. Stage B makes them; the gateway's
-- stages (E, F) give them their behaviour. Foreign keys stay inside this schema: durable tables
-- never reference rebuilt ones. Idempotent. Described in store/catalog/gateway.yaml.

create schema if not exists gateway;

-- One caller: an outside AI, a local client, or the assistant. Display names are not here
-- (the display names file); the id is the generic handle the log and the contract use.
create table if not exists gateway.callers (
    caller_id   text        primary key check (caller_id ~ '^[a-z][a-z0-9_-]{0,31}$'),
    kind        text        not null check (kind in ('outside', 'local', 'assistant')),
    is_on       boolean     not null default true,
    created_at  timestamptz not null default now()
);

-- One version of one caller's contract. A change makes a new version; past versions stay, so
-- every log entry can be read against the contract it was answered under (PDA-7).
create table if not exists gateway.contracts (
    caller_id         text        not null references gateway.callers,
    version           integer     not null check (version >= 1),
    in_force          boolean     not null default false,
    purpose_required  boolean     not null default true,
    budget_requests   integer     not null check (budget_requests >= 0),
    budget_period     interval    not null check (budget_period > interval '0'),
    created_at        timestamptz not null default now(),
    primary key (caller_id, version)
);
create unique index if not exists contracts_one_in_force
    on gateway.contracts (caller_id) where in_force;

-- A contract version's level and beyond setting for each domain.
create table if not exists gateway.levels (
    caller_id  text    not null,
    version    integer not null,
    domain     text    not null check (domain in ('mail', 'calendar', 'errands')),
    level      text    not null default 'none'
                       constraint levels_level_check check (level in ('none', 'summary', 'basics', 'full')),
    beyond     text    not null default 'ask' check (beyond in ('ask', 'never')),
    primary key (caller_id, version, domain),
    foreign key (caller_id, version) references gateway.contracts
);
-- `none` (DR-391) came after the first stores were made, whose check holds summary, basics and full
-- alone and whose default is summary: applying this file again puts the check and the default above
-- in place there. No row changes: a contract keeps the levels the user gave it. On a fresh store this
-- sets what is already set.
alter table gateway.levels drop constraint if exists levels_level_check;
alter table gateway.levels add constraint levels_level_check check (level in ('none', 'summary', 'basics', 'full'));
alter table gateway.levels alter column level set default 'none';

-- One crossing: an answer or a refusal to a caller. Written before the answer leaves
-- (PDA-40); append-only, which the trigger below holds (PDA-43).
create table if not exists gateway.log (
    log_id      bigint      generated always as identity primary key,
    at          timestamptz not null default now(),
    caller_id   text,
    contract    text,
    session_id  text,
    tool        text        not null,
    domain      text,
    purpose     text,
    question    text,
    status      text        not null,
    reason      text,
    rule        text,
    level       text,
    ticket_id   text,
    crossed     jsonb       not null default '{}'::jsonb
);
-- `rule` came after the first stores were made, and `create table if not exists` leaves an
-- existing table as it is: applying this file again adds the column there (at the end). On a
-- fresh store the column is already in place above, so this does nothing.
alter table gateway.log add column if not exists rule text;
create index if not exists log_caller_at on gateway.log (caller_id, at);

-- Append-only for everyone (PDA-43), with one change alone (round 1, DR-77): the wipe below, run as
-- its owner (the store's superuser, which applies this file) through gateway.wipe_log_text, replacing a
-- full-level entry's text with a fixed mark, every other column and key as it was.
create or replace function gateway.log_is_append_only() returns trigger
language plpgsql as $$
begin
    if tg_op = 'UPDATE'
       and current_setting('gateway.wiping_log_text', true) = 'on'
       and current_user = (select pg_get_userbyid(p.proowner) from pg_proc p
                            where p.oid = 'gateway.wipe_log_text(timestamptz)'::regprocedure)
       and old.level = 'full' and old.crossed ? 'text'
       and new.crossed = jsonb_set(old.crossed, '{text}',
                                   '"[full-level text wiped an hour after it crossed (DR-77)]"'::jsonb)
       and (new.log_id, new.at, new.caller_id, new.contract, new.session_id, new.tool, new.domain, new.purpose,
            new.question, new.status, new.reason, new.rule, new.level, new.ticket_id)
           is not distinct from
           (old.log_id, old.at, old.caller_id, old.contract, old.session_id, old.tool, old.domain, old.purpose,
            old.question, old.status, old.reason, old.rule, old.level, old.ticket_id) then
        return new;
    end if;
    raise exception 'gateway.log is append-only';
end
$$;

drop trigger if exists log_append_only on gateway.log;
create trigger log_append_only before update or delete on gateway.log
    for each row execute function gateway.log_is_append_only();
drop trigger if exists log_no_truncate on gateway.log;
create trigger log_no_truncate before truncate on gateway.log
    for each statement execute function gateway.log_is_append_only();

-- What the log keeps of a crossing at full (round 1, DR-77): its text no longer than a ticket's detail is
-- kept (PDA-33, PDA-36: the hour), then a fixed mark; who, when, the level, the counts and the
-- placeholder map stay. The gateway runs this at each sweep, with its clock (never later than the
-- store's own: it cannot wipe early); it may execute it and nothing else changes the log.
create index if not exists log_full_text on gateway.log (at)
    where level = 'full' and crossed ? 'text'
      and crossed->>'text' <> '[full-level text wiped an hour after it crossed (DR-77)]';
create or replace function gateway.wipe_log_text(asked timestamptz) returns integer
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare
    wiped integer;
begin
    perform set_config('gateway.wiping_log_text', 'on', true);
    update gateway.log
       set crossed = jsonb_set(crossed, '{text}', '"[full-level text wiped an hour after it crossed (DR-77)]"'::jsonb)
     where level = 'full' and crossed ? 'text'
       and crossed->>'text' <> '[full-level text wiped an hour after it crossed (DR-77)]'
       and at < least(asked, now()) - interval '1 hour';
    get diagnostics wiped = row_count;
    perform set_config('gateway.wiping_log_text', 'off', true);
    return wiped;
end
$$;
revoke all on function gateway.wipe_log_text(timestamptz) from public;

-- One ticket: a detail beyond a caller's level, held until its card is answered. The detail
-- is wiped once collected, declined or lapsed (PDA-36).
create table if not exists gateway.tickets (
    ticket_id     text        primary key,
    caller_id     text        not null references gateway.callers,
    session_id    text        not null,
    domain        text        not null check (domain in ('mail', 'calendar', 'errands')),
    detail        text,
    state         text        not null default 'waiting'
        check (state in ('waiting', 'released', 'collected', 'declined', 'lapsed')),
    created_at    timestamptz not null default now(),
    lapses_at     timestamptz not null,
    released_at   timestamptz,
    collected_at  timestamptz
);

-- One approval card: what the user sees and answers (Send once / Not this time).
create table if not exists gateway.cards (
    card_id      text        primary key,
    kind         text        not null check (kind in ('release', 'consent', 'enrolment', 'action', 'spike')),
    ticket_id    text        references gateway.tickets,
    caller_id    text        references gateway.callers,
    purpose      text,
    shown        jsonb       not null default '{}'::jsonb,
    state        text        not null default 'waiting'
        check (state in ('waiting', 'approved', 'declined', 'lapsed')),
    created_at   timestamptz not null default now(),
    lapses_at    timestamptz,
    answered_at  timestamptz
);
create index if not exists cards_waiting on gateway.cards (created_at) where state = 'waiting';
-- `notified_at` came with stage F: when the page's server took the card to send its notification
-- (fixed words and the card's id alone). Added at the end of an existing table, as `rule` above.
alter table gateway.cards add column if not exists notified_at timestamptz;
-- `signed_in` and `signed_in_at` came with the security review (DR-43): an allowed consent card's
-- sign-in, as the connector registered it when it issued the code (the sign-in's session, once per
-- card, while the card is fresh). The gateway serves a connector call only for a session registered
-- here after the user's last sign-out, so a taken-over connector cannot make a sign-in of its own.
alter table gateway.cards add column if not exists signed_in text;
alter table gateway.cards add column if not exists signed_in_at timestamptz;
create unique index if not exists cards_signed_in on gateway.cards (signed_in) where signed_in is not null;

-- One action the assistant proposed (stage K, DR-65): its action card's own row. `action` is the
-- action written down whole, as canonical JSON text (the page, each field and its value, the button,
-- the card, its lapse), `hash` its SHA-256; the card shows them as stored. `run`: null until the
-- approved action is handed out (once), then what came of it, worded by the gateway into `report`.
create table if not exists gateway.actions (
    card_id      text        primary key references gateway.cards,
    action       text        not null,
    hash         text        not null check (hash ~ '^[0-9a-f]{64}$'),
    lapses_at    timestamptz not null,
    run          text        check (run in ('handed', 'done', 'refused', 'failed', 'unknown', 'lapsed')),
    handed_at    timestamptz,
    reported_at  timestamptz,
    report       jsonb
);
-- Stage K's fix round (DR-68): the page's signature of the user's approval (the door and the VM
-- check it; the gateway carries it and cannot make one), the field names (kept once the values
-- are wiped), where the proposal came from (shown on the card), and when the values were wiped
-- (the text and provenance go; the card, hash, field names and outcome stay).
alter table gateway.actions add column if not exists approval text check (approval ~ '^[0-9a-f]{128}$');
alter table gateway.actions add column if not exists fields text[];
alter table gateway.actions add column if not exists provenance jsonb;
alter table gateway.actions add column if not exists wiped_at timestamptz;
alter table gateway.actions alter column action drop not null;
-- Part K's second fix round (L2): the wipe drops the hash and the signature too (either would let a
-- guessed value be confirmed); the claim and the report, which compare them, are done by then.
alter table gateway.actions alter column hash drop not null;

-- The connector's switch (stage H, DR-44): one row, held in the gateway so it closes the door even
-- if the connector were taken over (PDA-55). `closed_at`: the connector closed itself on a burst of
-- refused sign-ins (PDA-50) until the user reopens it; `signed_out_at`: every token issued before it
-- is refused. No row: on, never closed (the gateway writes it on the first change). The enrolment
-- window lives in the gateway's memory alone.
create table if not exists gateway.connector (
    one            boolean     primary key default true check (one),
    is_on          boolean     not null default true,
    closed_at      timestamptz,
    refused        integer     not null default 0,
    signed_out_at  timestamptz,
    changed_at     timestamptz not null default now()
);
