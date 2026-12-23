#!/bin/bash
# Replaces the server's database with a backup (`make server-restore FILE=...`). The backup is loaded next to
# the current database first, so a bad file changes nothing. The site is down for the last few minutes of it.
set -euo pipefail
cd "$(dirname "$0")/../.."
file=${1:?which backup? See backups/}
[ -s "$file" ] || { echo "no such file: $file"; exit 1; }
dc() { docker compose -f docker-compose.server.yml --env-file .env.server "$@"; }
sql() { dc exec -T postgres psql -qAt -v ON_ERROR_STOP=1 -U tangent "$@"; }

echo "Loading $file next to the current database"
dc up -d --wait postgres
sql -d postgres -c 'DROP DATABASE IF EXISTS tangent_new' -c 'CREATE DATABASE tangent_new'
dc exec -T postgres sh -c 'cat > /var/lib/postgresql/data/restore.dump' < "$file"
trap 'dc exec -T postgres rm -f /var/lib/postgresql/data/restore.dump' EXIT
dc exec -T postgres pg_restore -U tangent -d tangent_new --no-owner --exit-on-error -j 2 /var/lib/postgresql/data/restore.dump
sql -d tangent_new -c ANALYZE

echo "Stopping the site"
dc stop web api ml youtube-refresh backup
if [ "$(sql -d tangent -c "SELECT to_regclass('users') IS NOT NULL")" = t ]; then
  echo "Backing up the current database"
  dc run --rm --no-deps -T backup now
fi
# People who deleted their account since the backup was made stay deleted.
if [ "$(sql -d tangent -c "SELECT to_regclass('deleted_ids') IS NOT NULL")" = t ]; then
  {
    echo 'BEGIN; CREATE TEMP TABLE gone (id text, deleted_at timestamptz); COPY gone FROM stdin;'
    sql -d tangent -c 'COPY deleted_ids (id, deleted_at) TO stdout'
    printf '%s\n' '\.'
    cat <<'SQL'
CREATE TABLE IF NOT EXISTS deleted_ids (id TEXT PRIMARY KEY, deleted_at TIMESTAMPTZ NOT NULL DEFAULT now());
DELETE FROM interaction_events e USING gone g WHERE e.user_id::text = g.id AND e.occurred_at <= g.deleted_at;
DELETE FROM users u USING gone g WHERE g.id IN (u.id::text, u.auth_subject) AND u.created_at <= g.deleted_at;
INSERT INTO deleted_ids (id, deleted_at) SELECT id, deleted_at FROM gone
ON CONFLICT (id) DO UPDATE SET deleted_at = greatest(deleted_ids.deleted_at, excluded.deleted_at);
COMMIT;
SQL
  } | sql -d tangent_new
fi

echo "Switching over"
sql -d postgres -c 'DROP DATABASE tangent WITH (FORCE)' -c 'ALTER DATABASE tangent_new RENAME TO tangent'
# The event log still has the last month: reading it again adds what happened after the backup.
dc up -d --wait redpanda
for group in tangent-event-sink tangent-knowledge; do
  dc exec -T redpanda rpk group seek "$group" --to start >/dev/null 2>&1 || echo "Note: $group was not rewound"
done
dc up -d --wait
echo "Restored $file"
