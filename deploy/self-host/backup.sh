#!/usr/bin/env bash
# Back up the database and the artifact bucket to the off-node target named in .env (BE-0519).
# Schedule it from the host's cron; see docs/guides/self-hosting/backup.md.
set -euo pipefail

cd "$(dirname "$0")"

retention=$(sed -n 's/^BACKUP_RETENTION_DAYS=//p' .env | tail -n 1)
retention=${retention:-14}
# 0 would prune the dump this run has just uploaded.
if ! [[ $retention =~ ^[1-9][0-9]*$ ]]; then
  echo "BACKUP_RETENTION_DAYS must be a whole number of days from 1, got: $retention" >&2
  exit 1
fi

# The dumps hold session ids and encrypted secrets.
umask 077
mkdir -p backups
name="bajutsu-$(date -u +%Y%m%dT%H%M%SZ).dump"
trap 'rm -f "backups/$name.part"' EXIT

docker compose exec -T postgres pg_dump -U bajutsu -d bajutsu --format=custom \
  </dev/null >"backups/$name.part"
mv "backups/$name.part" "backups/$name"

docker compose --profile backup run --rm -T backup push "$name" "$retention" </dev/null

find backups -name 'bajutsu-*.dump' -mtime +"$retention" -delete
echo "backup complete: $name"
