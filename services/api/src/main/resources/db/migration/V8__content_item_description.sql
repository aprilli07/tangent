-- One line on what an item is ("Article (1997) by Sepp Hochreiter and Jürgen Schmidhuber in Neural
-- Computation, cited 138,273 times"), shown on cards like a concept's short description. The rest of
-- a source's facts (year, authors, citations, Wikidata hints) stay in raw.
ALTER TABLE content_items ADD COLUMN description TEXT;
ALTER TABLE content_items ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
CREATE INDEX content_items_source_kind ON content_items (source, kind);
