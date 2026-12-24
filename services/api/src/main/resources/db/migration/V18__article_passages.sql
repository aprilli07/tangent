-- Full articles in passages, for writing bridges (services/ml/tangent_ml/rag). Filled only for topics a bridge
-- was needed for. No index: a search only ever looks at one article's passages.
CREATE TABLE articles (
    concept_id BIGINT PRIMARY KEY REFERENCES concepts (id) ON DELETE CASCADE,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE article_passages (
    concept_id BIGINT   NOT NULL REFERENCES articles (concept_id) ON DELETE CASCADE,
    position   SMALLINT NOT NULL,
    heading    TEXT     NOT NULL,
    text       TEXT     NOT NULL,
    embedding  vector(384),  -- NULL where the service has no text encoder: then only names are searched
    PRIMARY KEY (concept_id, position)
);
