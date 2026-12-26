#!/usr/bin/env bash
# Restore a backup taken by backup.sh into a fresh stack (BE-0519).
# Usage: ./restore.sh [bajutsu-<stamp>.dump]   (default: the newest dump on the backup target)
# See docs/guides/self-hosting/backup.md.
set -euo pipefail

cd "$(dirname "$0")"

# A running control plane or web worker would write into the stores while they are being filled.
running=$(docker compose ps --services --status running)
if grep -qxE 'bajutsu|worker-web' <<<"$running"; then
  echo "stop the server first: docker compose stop bajutsu worker-web" >&2
  exit 1
fi

# Made here so that Compose does not create it owned by root, which would block backup.sh later.
mkdir -p backups
docker compose up -d postgres minio

# Over TCP, which the temporary server Postgres runs while initializing a new volume does not open.
attempts=60
until docker compose exec -T postgres pg_isready -q -h 127.0.0.1 -U bajutsu </dev/null; do
  attempts=$((attempts - 1))
  if ((attempts == 0)); then
    echo "postgres did not become ready" >&2
    exit 1
  fi
  sleep 1
done

tables=$(docker compose exec -T postgres psql -U bajutsu -d bajutsu -tAc \
  "select count(*) from information_schema.tables where table_schema = 'public'" </dev/null)
if [[ $tables != 0 ]]; then
  echo "the database already has tables; restore into a fresh pgdata volume" >&2
  exit 1
fi

docker compose run --rm -T minio-init </dev/null

name=${1:-$(docker compose --profile backup run --rm -T backup latest </dev/null)}
echo "restoring $name"
docker compose --profile backup run --rm -T backup cat "$name" </dev/null |
  docker compose exec -T postgres pg_restore -U bajutsu -d bajutsu \
    --no-owner --exit-on-error --single-transaction

docker compose --profile backup run --rm -T backup pull </dev/null

# A rehearsal restores from the live node's target, so writing there is left to the operator.
echo "restore complete. If this node now takes over the backups, first run:"
echo "  docker compose --profile backup run --rm backup forget"
echo "Review the queued jobs before you run: docker compose up -d"
