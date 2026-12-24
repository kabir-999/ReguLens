#!/usr/bin/env bash
# Creates least-privilege roles on first initialisation of the data directory.
#  - regulens_owner: owns the schema, used only by the one-off migration job.
#  - regulens_app:   runtime role for API and worker (DML only; grants applied by the migration).
set -euo pipefail
: "${POSTGRES_OWNER_PASSWORD:?POSTGRES_OWNER_PASSWORD is required}"
: "${POSTGRES_APP_PASSWORD:?POSTGRES_APP_PASSWORD is required}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v owner_pw="$POSTGRES_OWNER_PASSWORD" -v app_pw="$POSTGRES_APP_PASSWORD" <<'SQL'
CREATE ROLE regulens_owner LOGIN PASSWORD :'owner_pw';
CREATE ROLE regulens_app LOGIN PASSWORD :'app_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE DATABASE regulens OWNER regulens_owner;
\connect regulens
CREATE EXTENSION IF NOT EXISTS age;
GRANT USAGE ON SCHEMA ag_catalog TO regulens_owner, regulens_app;
-- The schema owner creates the graph and its labels during migration (AGE writes these catalogs).
GRANT SELECT, INSERT, UPDATE, DELETE ON ag_catalog.ag_graph, ag_catalog.ag_label TO regulens_owner;
-- The runtime role reads the catalogs to resolve graph and label names (the owner cannot grant this).
GRANT SELECT ON ag_catalog.ag_graph, ag_catalog.ag_label TO regulens_app;
ALTER DATABASE regulens SET search_path = public, ag_catalog;
REVOKE ALL ON DATABASE regulens FROM PUBLIC;
GRANT CONNECT ON DATABASE regulens TO regulens_owner, regulens_app;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO regulens_owner;
GRANT USAGE ON SCHEMA public TO regulens_app;
SQL
