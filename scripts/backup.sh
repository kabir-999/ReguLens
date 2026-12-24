#!/usr/bin/env bash
# Consistent backup of the authoritative stores (run from the repository root, stack running):
#   * Postgres: every record, the job queue and the audit log. The Apache AGE graph schema is
#     excluded, as is the ag_catalog extension schema: the graph is derived data, AGE catalogs do
#     not survive pg_dump/pg_restore, and the database init script recreates the extension and grants.
#     After a restore, rebuild it with `python -m app.cli rebuild-graph` (see scripts/restore.sh).
#   * The "storage" volume: original PDFs and task evidence.
# Qdrant is also derived (rebuilt with `python -m app.cli reindex-all`), so it is not backed up.
# Backups contain confidential data: store them encrypted, off-host, with restricted access.
set -euo pipefail
graph="${AGE_GRAPH_NAME:-regulens}"
out="${1:-./backups/$(date -u +%Y%m%dT%H%M%SZ)}"
mkdir -p "$out"
chmod 700 "$out"
docker compose exec -T db pg_dump -U postgres -d regulens --format=custom --exclude-schema="$graph" --exclude-schema=ag_catalog \
  > "$out/regulens.pgdump"
docker compose run --rm --no-deps -v "$(cd "$out" && pwd)":/backup --entrypoint tar api \
  czf /backup/storage.tgz -C /app storage
if command -v sha256sum >/dev/null; then sum="sha256sum"; else sum="shasum -a 256"; fi
( cd "$out" && $sum regulens.pgdump storage.tgz > SHA256SUMS )
echo "Backup written to $out"
