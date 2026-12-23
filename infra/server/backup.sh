#!/bin/sh
# Backs up the database to /backups and deletes backups older than a week.
# Runs in the `backup` container: `backup.sh daily` keeps going, `backup.sh now` makes one.
set -eu
umask 077
cd /backups

now() {
  name="tangent-$(date -u +%Y%m%d-%H%M%S).dump"
  # It gets the owner of backups/, not root. Listing its contents shows the file is whole. Old ones go only once there is a new one.
  pg_dump -Fc -Z zstd:3 --no-owner -f "$name.part" && pg_restore --list "$name.part" >/dev/null &&
    chown "$(stat -c %u:%g .)" "$name.part" && mv "$name.part" "$name" && echo "backup: $name, $(du -h "$name" | cut -f1)" &&
    find . -name 'tangent-[0-9]*.dump' -mtime +6 -delete
}

case "${1:-now}" in
now) now ;;
daily)
  while true; do
    if ! find . -name 'tangent-[0-9]*.dump' -mmin -1440 | grep -q .; then
      now || { rm -f ./*.part; echo "backup: FAILED, trying again in ten minutes"; }
    fi
    sleep 600
  done ;;
*) echo "use: backup.sh now|daily"; exit 2 ;;
esac
