-- Typed facts between concepts from Wikidata: src --property--> dst, e.g. Plato --P1066 (student of)--> Socrates.
-- The raw facts; pipelines/offline/load_relations.py derives concept_edges (source 'wikidata') from them.
CREATE TABLE concept_relations (
    src_id   BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    dst_id   BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    property TEXT   NOT NULL,                   -- Wikidata property id
    PRIMARY KEY (src_id, dst_id, property)
);
CREATE INDEX concept_relations_dst ON concept_relations (dst_id);

-- Which concepts were asked about, so a stopped load resumes. Not a column on concepts: updating a
-- row there also touches its embedding index.
CREATE TABLE concept_relations_fetched (
    concept_id BIGINT PRIMARY KEY REFERENCES concepts(id) ON DELETE CASCADE,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
