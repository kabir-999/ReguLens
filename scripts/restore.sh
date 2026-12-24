#!/usr/bin/env bash
# Restore a backup made by scripts/backup.sh into a FRESH stack (empty database volume).
#   ./scripts/restore.sh ./backups/20260101T000000Z
# Steps: verify checksums -> start db -> pg_restore -> restore files -> run migrations (no-op
# if current) -> rebuild the derived graph -> start everything -> queue vector re-indexing.
# It refuses to run if the database already contains ReguLens tables.
set -euo pipefail
src="${1:?usage: restore.sh <backup-dir>}"
cd "$(dirname "$0")/.."
if command -v sha256sum >/dev/null; then sum="sha256sum"; else sum="shasum -a 256"; fi
( cd "$src" && $sum -c SHA256SUMS )

docker compose up -d db
until docker compose exec -T db pg_isready -U postgres -d regulens >/dev/null 2>&1; do sleep 2; done
existing=$(docker compose exec -T db psql -U postgres -d regulens -Atc \
  "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_name='users'")
if [[ "$existing" != "0" ]]; then
  echo "Refusing to restore: the database already contains data. Restore into a fresh volume." >&2
  exit 1
fi

docker compose exec -T db pg_restore -U postgres -d regulens --exit-on-error < "$src/regulens.pgdump"
docker compose run --rm --no-deps -v "$(cd "$src" && pwd)":/backup --entrypoint tar api \
  xzf /backup/storage.tgz -C /app
docker compose run --rm migrate                                  # applies any newer migrations
# Creating the graph needs the schema-owner role; reuse the migrate service's owner URL inside the container.
docker compose run --rm --entrypoint sh migrate -c 'DATABASE_URL="$MIGRATION_DATABASE_URL" exec python -m app.cli rebuild-graph'
docker compose up -d
docker compose exec -T api python -m app.cli reindex-all
echo "Restore complete. Vector re-indexing has been queued; watch the Ingestion page for progress."
