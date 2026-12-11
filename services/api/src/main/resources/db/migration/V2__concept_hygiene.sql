-- Task 1.4: where each concept's traffic comes from, and why (if at all) it is kept out of
-- search and trails. Exclusion is a flag, not a delete: graph_hygiene.py recomputes it on
-- every run, so loosening a rule brings concepts straight back.
ALTER TABLE concepts
    ADD COLUMN in_link_30d           BIGINT,  -- arrivals by clicking a link in another article
    ADD COLUMN in_direct_30d         BIGINT,  -- arrivals with no referrer (typed URL, apps, bots)
    ADD COLUMN out_link_30d          BIGINT,  -- clicks from this article onward to others
    ADD COLUMN excluded_reason       TEXT,    -- list | date | no_summary; NULL = usable
    -- Visits look automated (mostly no referrer, almost nobody clicks onward). The topic stays
    -- usable, but its visit count must not drive popularity (trending, rankings).
    ADD COLUMN suspected_bot_traffic BOOLEAN NOT NULL DEFAULT false;

COMMENT ON COLUMN concepts.excluded_reason IS 'Set by pipelines/offline/graph_hygiene.py';

CREATE INDEX concepts_usable_idx ON concepts (id) WHERE excluded_reason IS NULL;
