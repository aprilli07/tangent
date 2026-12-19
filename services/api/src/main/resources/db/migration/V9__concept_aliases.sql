-- Other names a concept goes by, from its Wikidata item (English label and aliases): "JFK" for John
-- F. Kennedy, "LSTM" for Long short-term memory. The entity linker (task 2.5) matches content
-- against these as well as titles.
CREATE TABLE concept_aliases (
    concept_id BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    alias      TEXT   NOT NULL,
    PRIMARY KEY (concept_id, alias)
);

-- When pipelines/offline/load_aliases.py last asked Wikidata, so a stopped run resumes.
ALTER TABLE concepts ADD COLUMN aliases_fetched_at TIMESTAMPTZ;
