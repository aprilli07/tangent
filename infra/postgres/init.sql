-- Runs once when the Postgres volume is first created.
-- Tables are owned by Flyway migrations in services/api; this only enables extensions.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
