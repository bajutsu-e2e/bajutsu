#!/bin/sh
# The object-store half of backup.sh and restore.sh, run inside the `backup` service's mc image.
# The image carries little besides `mc`, so this sticks to shell built-ins.
set -eu

: "${BACKUP_S3_ENDPOINT:?set BACKUP_S3_ENDPOINT in .env}"
: "${BACKUP_S3_ACCESS_KEY:?set BACKUP_S3_ACCESS_KEY in .env}"
: "${BACKUP_S3_SECRET_KEY:?set BACKUP_S3_SECRET_KEY in .env}"
: "${BACKUP_S3_PATH:?set BACKUP_S3_PATH in .env}"

case "${BAJUTSU_SERVER_STORE:-}" in
  s3://?*) ;;
  *)
    echo "backup needs an s3://bucket BAJUTSU_SERVER_STORE, got: ${BAJUTSU_SERVER_STORE:-}" >&2
    exit 1
    ;;
esac
# `minio-init` creates the bucket in the bundled MinIO even when the server writes elsewhere, so
# mirroring it then would report a backup that holds nothing.
if [ "${BAJUTSU_S3_ENDPOINT:-http://minio:9000}" != http://minio:9000 ]; then
  echo "backup covers the bundled MinIO alone, not BAJUTSU_S3_ENDPOINT=$BAJUTSU_S3_ENDPOINT" >&2
  exit 1
fi
bucket=${BAJUTSU_SERVER_STORE#s3://}
bucket=${bucket%%/*}

# Standard output carries the dump for `cat`, so the alias messages go nowhere.
mc alias set node http://minio:9000 "$AWS_ACCESS_KEY_ID" "$AWS_SECRET_ACCESS_KEY" >/dev/null
mc alias set target "$BACKUP_S3_ENDPOINT" "$BACKUP_S3_ACCESS_KEY" "$BACKUP_S3_SECRET_KEY" >/dev/null
root="target/$BACKUP_S3_PATH"

case "${1:-}" in
  push)
    # The bucket goes first and the dump last, so the newest dump on the target never names an
    # object the mirror has not copied. No --remove: a deletion on the node stays recoverable.
    mc mirror --overwrite "node/$bucket" "$root/bucket"
    mc cp "/backups/$2" "$root/postgres/$2"
    mc rm --recursive --force --older-than "${3}d" "$root/postgres/"
    ;;
  latest)
    # `mc ls` lists in name order and the names carry a UTC stamp, so the last line is the newest.
    listing=$(mc ls "$root/postgres/")
    newest=${listing##* }
    case "$newest" in
      bajutsu-*.dump) echo "$newest" ;;
      *)
        echo "no dump under $BACKUP_S3_PATH/postgres/" >&2
        exit 1
        ;;
    esac
    ;;
  cat) mc cat "$root/postgres/$2" ;;
  # No --overwrite: a bucket that survived the loss holds newer scenarios and baselines.
  pull) mc mirror "$root/bucket" "node/$bucket" ;;
  *)
    echo "usage: $0 push NAME DAYS | latest | cat NAME | pull" >&2
    exit 2
    ;;
esac
