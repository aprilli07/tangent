-- Every list of trails made for a start screen, with what was known about each trail at that moment, so
-- the ranker learns from exactly what it will see later. Whether anyone looked is in interaction_events.
CREATE TABLE feed_lists (
    id        UUID PRIMARY KEY,
    user_id   UUID REFERENCES users(id) ON DELETE CASCADE,  -- null: the selection for everyone signed out
    ranker_id BIGINT,                                       -- null: the hand-written order
    items     JSONB NOT NULL,                               -- in the order shown: [{trailId, features}]
    made_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Trained rankers (LightGBM's text format). None is active until one beats the hand-written order.
CREATE TABLE ranker_models (
    id       BIGSERIAL PRIMARY KEY,
    model    TEXT NOT NULL,
    features TEXT[] NOT NULL,
    metrics  JSONB NOT NULL,
    active   BOOLEAN NOT NULL DEFAULT false,
    made_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ranker_models_one_active ON ranker_models (active) WHERE active;
