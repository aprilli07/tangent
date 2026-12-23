#!/bin/bash
# Runs on the AWS server, as tangent-server. It comes with each release; boot.sh sets up what calls it.
#   release         install /srv/tangent/next.tgz; if it doesn't start, go back to the last good one
#   upload          copy the newest backup to S3 (hourly)
#   backup          make a backup and copy it to S3
#   night           the same, then switch off, unless AUTO_STOP is false (3:00)
#   restore <key>   replace the database with a backup from S3
set -euo pipefail
umask 077
: "${BUCKET:?}" "${AWS_REGION:?}" "${IMAGE_REPO:?}"
export AWS_REGION
cd "${TANGENT_HOME:-/srv/tangent}"
mkdir -p backups
dc() { docker compose -f docker-compose.server.yml --env-file .env.server "$@"; }
one_at_a_time() { exec 9> lock; flock -w 1800 9; }

settings() {   # from Parameter Store, never printed
  {
    aws ssm get-parameters-by-path --path /tangent/ --with-decryption --query 'Parameters[].[Name,Value]' --output text |
      sed -E 's|^/tangent/([A-Z_]+)\t|\1=|'
    echo "IMAGE_REPO=$IMAGE_REPO"
    echo "IMAGE_TAG=$(cat RELEASE)"
  } > .env.server.part
  grep -q '^POSTGRES_PASSWORD=.' .env.server.part || { echo "Settings are missing: run make aws-settings"; exit 1; }
  mv .env.server.part .env.server
}

start() {   # start <release file>
  tar xzf "$1" && settings &&   # joined with &&: bash ignores set -e in a function used as a condition
    aws ecr get-login-password | docker login --username AWS --password-stdin "${IMAGE_REPO%%/*}" >/dev/null 2>&1 &&
    dc pull --quiet && dc up -d --no-build --remove-orphans --wait --wait-timeout 600
}

release() {
  if start next.tgz; then
    mv next.tgz good.tgz
    docker image prune -af >/dev/null
    echo "Running release $(cat RELEASE)"
  else
    echo "Release $(cat RELEASE) did not start"
    [ -e good.tgz ] && start good.tgz && echo "Went back to $(cat RELEASE)"
    exit 1
  fi
}

upload() {
  local newest
  newest=$(find backups -name 'tangent-[0-9]*.dump' | sort | tail -1)
  [ -n "$newest" ] || { echo "No backup yet"; return; }
  [ -n "$(aws s3api list-objects-v2 --bucket "$BUCKET" --prefix "$newest" --query 'Contents[].Key' --output text | grep -v None)" ] ||
    aws s3 cp --only-show-errors "$newest" "s3://$BUCKET/$newest"
  echo "Newest backup in S3: $newest"
}

backup() { dc exec -T backup sh /backup.sh now; upload; }

case "${1:-}" in
release) one_at_a_time; release ;;
upload) upload ;;
backup) one_at_a_time; backup ;;
night)
  one_at_a_time
  settings
  grep -q '^AUTO_STOP=false' .env.server && exit 0
  backup || echo "The backup failed; the data stays on the server's disk"
  systemctl poweroff ;;
restore)
  one_at_a_time
  aws s3 cp --only-show-errors "s3://$BUCKET/${2:?which backup?}" incoming.dump
  trap 'rm -f incoming.dump' EXIT
  infra/server/restore.sh incoming.dump ;;
*) echo "use: tangent-server release|upload|backup|night|restore <key>"; exit 2 ;;
esac
