#!/bin/sh
# Create consistent operator-triggered database and private-media backups.
set -eu
ENV_FILE="${1:-.env.production}"
BACKUP_DIR="${2:-./backups}"
if [ ! -f "$ENV_FILE" ]; then
  echo "Missing $ENV_FILE." >&2
  exit 1
fi
umask 077
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DB_TMP="$BACKUP_DIR/postgres-$STAMP.dump.partial"
MEDIA_TMP="$BACKUP_DIR/media-$STAMP.tar.gz.partial"
cleanup() {
  rm -f "$DB_TMP" "$MEDIA_TMP"
}
trap cleanup EXIT HUP INT TERM

compose() {
  docker compose --env-file "$ENV_FILE" "$@"
}
compose ps --status running --services | grep -qx db
compose ps --status running --services | grep -qx api

echo "Backing up PostgreSQL..."
compose exec -T db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$DB_TMP"
test -s "$DB_TMP"

echo "Backing up private media volume..."
compose exec -T api tar -C /var/lib/youtube-autopilot -czf - media > "$MEDIA_TMP"
test -s "$MEDIA_TMP"

mv "$DB_TMP" "$BACKUP_DIR/postgres-$STAMP.dump"
mv "$MEDIA_TMP" "$BACKUP_DIR/media-$STAMP.tar.gz"
(
  cd "$BACKUP_DIR"
  sha256sum "postgres-$STAMP.dump" "media-$STAMP.tar.gz" > "SHA256SUMS-$STAMP"
)
trap - EXIT HUP INT TERM
echo "Backup completed: $BACKUP_DIR (copy off-host and encrypt at rest)."
