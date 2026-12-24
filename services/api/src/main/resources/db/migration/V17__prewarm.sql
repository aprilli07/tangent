-- Reads an index into memory, so the first vector search after a restart isn't slow. See GraphSnapshotLoader.
CREATE EXTENSION IF NOT EXISTS pg_prewarm;
