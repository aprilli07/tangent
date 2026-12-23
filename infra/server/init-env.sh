#!/bin/bash
# Makes .env.server the first time: a random database password, plus the keys the server needs from .env.
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p backups   # or Docker makes it, owned by root
[ -e .env.server ] && exit 0
umask 077
{
  echo "# Settings of the server (docker-compose.server.yml). Never commit this file."
  echo "# The site's name, such as tangent.example.com. It must point at this server, or HTTPS can't be set up."
  echo "SITE_ADDRESS=localhost"
  echo "HTTP_PORT=80"
  echo "HTTPS_PORT=443"
  echo "# Used when the database is first created; changing it here later doesn't change the database."
  echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)"
  for name in SUPABASE_URL SUPABASE_PUBLISHABLE_KEY OPENROUTER_API_KEY LLM_DAILY_BUDGET_USD YOUTUBE_API_KEY; do
    grep -m1 "^$name=" .env 2>/dev/null || echo "$name="
  done
} > .env.server.part
mv .env.server.part .env.server
echo "Made .env.server. Set SITE_ADDRESS in it to put the site on its own address."
