#!/usr/bin/env bash
# Restore a backup made by scripts/backup.sh. Stop the app first. This REPLACES the current database.
#   scripts/restore.sh backups/sutra-XXXX.dump             into DATABASE_URL
#   COMPOSE=1 scripts/restore.sh backups/sutra-XXXX.dump   into the docker-compose "db" service
#   scripts/restore.sh backups/sutra-XXXX.db               SQLite
set -euo pipefail
cd "$(dirname "$0")/.."
FILE="${1:?usage: scripts/restore.sh <backup file>}"
read -r -p "This replaces the current database with $FILE. Type RESTORE to continue: " ok
[ "$ok" = "RESTORE" ] || { echo "Aborted."; exit 1; }
case "$FILE" in
  *.dump)
    if [ "${COMPOSE:-0}" = "1" ]; then
      docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < "$FILE"
    else
      : "${DATABASE_URL:?set DATABASE_URL}"
      pg_restore --dbname="${DATABASE_URL/+psycopg/}" --clean --if-exists --no-owner "$FILE"
    fi ;;
  *.db)
    cp "$FILE" "${KG_DB_PATH:-data/knowledge_graph.db}" ;;
  *) echo "Unknown backup type: $FILE"; exit 1 ;;
esac
echo "Restored. Start the app (migrations run automatically), then check the audit chain on the Audit Log screen."
