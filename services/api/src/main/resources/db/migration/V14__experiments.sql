-- A test of the start screen's order: the hand-written one (a) against a ranker's (b).
CREATE TABLE experiments (
    id         BIGSERIAL PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE,                                  -- decides who is in which group
    kind       TEXT NOT NULL CHECK (kind IN ('split', 'interleave')), -- two groups, or both orders in one list
    ranker_id  BIGINT REFERENCES ranker_models(id),                   -- null: a and b are the same, to test the test
    readers    INT NOT NULL CHECK (readers > 0),                      -- fixed at the start, with the days
    days       INT NOT NULL CHECK (days > 0),                         -- how long each reader is followed
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    stopped_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX experiments_one_running ON experiments ((true)) WHERE stopped_at IS NULL;

-- The group as assigned, even if the ranker couldn't be asked (then ranker_id is null). In an interleaved
-- list there are no groups; each item says which order picked it.
ALTER TABLE feed_lists ADD COLUMN experiment_id BIGINT REFERENCES experiments(id);
ALTER TABLE feed_lists ADD COLUMN arm TEXT CHECK (arm IN ('a', 'b'));
CREATE INDEX feed_lists_experiment ON feed_lists (experiment_id) WHERE experiment_id IS NOT NULL;
