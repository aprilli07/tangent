-- Tangent core schema. Extensions (vector, pg_trgm) are created by infra/postgres/init.sql,
-- repeated here so Testcontainers and fresh databases also work.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- A concept is one Wikidata entity (usually one English Wikipedia article). It is the shared
-- spine every other source links to.
CREATE TABLE concepts (
    id             BIGSERIAL PRIMARY KEY,
    qid            TEXT UNIQUE,                 -- Wikidata ID, e.g. Q11397; null until resolved
    title          TEXT NOT NULL UNIQUE,        -- Wikipedia title with spaces, e.g. "Silk Road"
    summary        TEXT,
    thumbnail_url  TEXT,
    pageviews_30d  BIGINT NOT NULL DEFAULT 0,
    embedding      HALFVEC(384),                -- bge-small-en-v1.5, half precision to save memory
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX concepts_title_trgm ON concepts USING gin (title gin_trgm_ops);
CREATE INDEX concepts_embedding_hnsw ON concepts USING hnsw (embedding halfvec_cosine_ops);

-- Directed, weighted links between concepts from several evidence sources.
CREATE TABLE concept_edges (
    src_id   BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    dst_id   BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    source   TEXT   NOT NULL CHECK (source IN ('clickstream', 'wikidata', 'embedding')),
    weight   REAL   NOT NULL,                   -- clickstream: share of outgoing clicks from src
    PRIMARY KEY (src_id, dst_id, source)
);
CREATE INDEX concept_edges_src ON concept_edges (src_id, weight DESC);

-- Anything shown on a card that is not a Wikipedia article: videos, papers, museum objects.
CREATE TABLE content_items (
    id           BIGSERIAL PRIMARY KEY,
    source       TEXT NOT NULL,                 -- youtube | openalex | smithsonian | met | wikipedia
    external_id  TEXT NOT NULL,
    kind         TEXT NOT NULL CHECK (kind IN ('article', 'video', 'paper', 'object')),
    title        TEXT NOT NULL,
    summary      TEXT,
    url          TEXT NOT NULL,                 -- canonical link back to the source
    media_url    TEXT,                          -- image or embed URL
    license      TEXT,                          -- e.g. CC0, CC BY-SA 4.0, embed-only
    attribution  TEXT,
    raw          JSONB,
    ingested_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source, external_id)
);

-- Output of the entity linker: which concepts a content item is about.
CREATE TABLE content_concepts (
    content_id  BIGINT NOT NULL REFERENCES content_items(id) ON DELETE CASCADE,
    concept_id  BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    confidence  REAL   NOT NULL,
    method      TEXT   NOT NULL,                -- alias | embedding | llm
    PRIMARY KEY (content_id, concept_id)
);
CREATE INDEX content_concepts_concept ON content_concepts (concept_id, confidence DESC);

CREATE TABLE users (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    auth_subject  TEXT UNIQUE,                  -- subject claim from the auth provider
    display_name  TEXT,
    timezone      TEXT NOT NULL DEFAULT 'America/Toronto',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Knowledge model state: probability the user already knows a concept.
CREATE TABLE user_concept_knowledge (
    user_id     UUID   NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    concept_id  BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    p_known     REAL   NOT NULL CHECK (p_known BETWEEN 0 AND 1),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, concept_id)
);

-- "Why this connects" text, generated once per directed concept pair and reused by every user.
CREATE TABLE bridges (
    src_concept_id  BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    dst_concept_id  BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    text            TEXT   NOT NULL,
    citations       JSONB  NOT NULL DEFAULT '[]',
    model           TEXT   NOT NULL,
    faithfulness    REAL,                       -- filled in by the eval job
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (src_concept_id, dst_concept_id)
);

CREATE TABLE trails (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kind             TEXT NOT NULL CHECK (kind IN ('daily', 'prep', 'trending', 'user', 'generated')),
    title            TEXT,
    seed             TEXT,                      -- prep-mode prompt or seed concept
    owner_id         UUID REFERENCES users(id) ON DELETE SET NULL,
    parent_trail_id  UUID REFERENCES trails(id) ON DELETE SET NULL,  -- remixes
    score            REAL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE trail_steps (
    trail_id    UUID   NOT NULL REFERENCES trails(id) ON DELETE CASCADE,
    position    INT    NOT NULL,
    concept_id  BIGINT NOT NULL REFERENCES concepts(id),
    content_id  BIGINT REFERENCES content_items(id),   -- null means show the Wikipedia card
    PRIMARY KEY (trail_id, position)
);

-- Durable copy of user.events from Kafka (training data for the ranker).
CREATE TABLE interaction_events (
    id          BIGSERIAL PRIMARY KEY,
    event_id    UUID NOT NULL UNIQUE,           -- client-generated, makes the sink idempotent
    user_id     UUID,
    trail_id    UUID,
    concept_id  BIGINT,
    type        TEXT NOT NULL,                  -- card_view | know_it | go_deeper | branch | save | skip | share | trail_complete
    dwell_ms    INT,
    occurred_at TIMESTAMPTZ NOT NULL,
    props       JSONB NOT NULL DEFAULT '{}'
);
CREATE INDEX interaction_events_user_time ON interaction_events (user_id, occurred_at DESC);
