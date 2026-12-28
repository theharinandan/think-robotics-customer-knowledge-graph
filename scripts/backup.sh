#!/usr/bin/env bash
# Back up the SUTRA database into backups/.
# PostgreSQL uses pg_dump (custom format); SQLite uses the online backup API.
#   scripts/backup.sh              uses DATABASE_URL, or the local SQLite file
#   COMPOSE=1 scripts/backup.sh    dumps from the docker-compose "db" service
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
if [ "${COMPOSE:-0}" = "1" ]; then
  OUT="backups/sutra-$STAMP.dump"
  docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$OUT"
elif [ -n "${DATABASE_URL:-}" ]; then
  OUT="backups/sutra-$STAMP.dump"
  pg_dump --dbname="${DATABASE_URL/+psycopg/}" -Fc -f "$OUT"
else
  DB="${KG_DB_PATH:-data/knowledge_graph.db}"
  OUT="backups/sutra-$STAMP.db"
  python3 -c 'import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()' "$DB" "$OUT"
fi
chmod 600 "$OUT"
echo "Backup written to $OUT. It contains customer data: store it encrypted."
