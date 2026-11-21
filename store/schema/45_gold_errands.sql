-- gold.errands: the page's errands as every reader reads them (G1, docs/designs/gold-first.md; DR-240). A view,
-- so the page's changes show at once: the page keeps writing errands.errands (DR-21), and the gateway reads this
-- view alone (its role has no privilege on the errands schema, DR-243). Idempotent (create or replace: a column
-- is only ever added at the end). Described in store/catalog/errands.yaml.

create or replace view gold.errands as
    select errand_id, title, notes, due_on, state, done_at
      from errands.errands;
