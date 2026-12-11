-- Task 1.5: remember which model produced each embedding and when, so the embedding job can
-- redo exactly the stale ones: never embedded, summary changed since (updated_at), or new model.
ALTER TABLE concepts
    ADD COLUMN embedding_model TEXT,
    ADD COLUMN embedded_at     TIMESTAMPTZ;
