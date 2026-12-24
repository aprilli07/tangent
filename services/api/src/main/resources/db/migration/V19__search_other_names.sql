-- The search box also looks at other names for a concept (Wikidata's, from V9): "WW2", "heart attack".
CREATE INDEX concept_aliases_lower_prefix ON concept_aliases (lower(alias) text_pattern_ops);
CREATE INDEX concept_aliases_trgm ON concept_aliases USING gin (alias gin_trgm_ops);
