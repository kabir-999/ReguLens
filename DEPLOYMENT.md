# Deploying ReguLens

ReguLens runs as one Docker Compose stack: nginx, the web app, the API, a background worker,
PostgreSQL 16 with Apache AGE, Qdrant, a one-shot migration job and, for local use only, Mailpit.
For how the pieces fit together, see [ARCHITECTURE.md](ARCHITECTURE.md).

## Requirements

* Docker Engine 24+ with Compose v2.
* About 4 CPU cores and 8 GB RAM; the embedding and reranker models run on CPU.
* About 12 GB of disk: roughly 6 GB of images (api, worker, migrate and models share one image), 3.4 GB of models, plus your documents.
* Outbound HTTPS for two things: the first start downloads BAAI/bge-m3 (about 2.3 GB) and
  BAAI/bge-reranker-base (about 1.1 GB) from Hugging Face into the `models` volume, and
  ingestion reaches rbi.org.in and sebi.gov.in.
* A DNS name and TLS certificate for production.

## Quick start (single command)

```bash
cp .env.example .env            # then replace every placeholder (see "Configuration")
./scripts/dev-cert.sh localhost # local self-signed certificate; use a real one in production
docker compose up -d --build    # add --profile dev to include Mailpit for local email
```

Open `https://<PUBLIC_HOSTNAME>`. On first start:

1. `db` initialises the cluster. `infrastructure/docker/postgres-age/init/10-roles.sh` creates
   the `regulens` database, the AGE extension, and the roles `regulens_owner` (schema owner,
   migrations only) and `regulens_app` (runtime, data access only).
2. `migrate` runs `alembic upgrade head` as `regulens_owner`. This creates the tables, the
   append-only audit trigger, the roles and permissions seed, and the AGE graph and labels, then
   grants `regulens_app` least privilege. The job then exits.
3. `models` downloads and loads BGE-M3 and the reranker into the `models` volume, then exits.
   **The first start waits for this download** (about 3.4 GB; many minutes on a slow link; watch
   `docker compose logs -f models`). Later starts take about 15 s.
4. `api` and `worker` start with `HF_HUB_OFFLINE=1`: they load models only from the volume and
   never contact Hugging Face at runtime.
5. `web` and `nginx` start. Health checks gate the start-up order.

Check the stack:

```bash
docker compose ps -a                           # every service "healthy"; migrate and models "Exited (0)"
curl -k https://localhost/api/health           # {"status":"ok"}
curl -k https://localhost/api/health/ready     # database, graph and vector_store all "ok"
```

Create the first platform administrator. The password is prompted for; it is never passed as an
argument:

```bash
docker compose exec api python -m app.cli create-superadmin --email you@yourco.example --name "Your Name"
```

Anyone else signs up through the UI. Each signup creates an organisation that the new user
administers; members are added from **Settings → Organization**.

## Configuration

All configuration is in `.env`, which is read by `docker-compose.yml`. Never commit it.
Generate each secret separately:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

| Variable | Notes |
|---|---|
| `ENVIRONMENT` | `production` turns on strict start-up validation (below) |
| `PUBLIC_HOSTNAME`, `PUBLIC_BASE_URL` | e.g. `regulens.example.com` and `https://regulens.example.com`. nginx serves only this host name |
| `SECRET_KEY` | ≥ 32 random characters. Signs CSRF tokens. Changing it invalidates CSRF tokens; sessions survive |
| `POSTGRES_SUPERUSER_PASSWORD`, `POSTGRES_OWNER_PASSWORD`, `POSTGRES_APP_PASSWORD` | Three different values. Only the first two are needed after initialisation, for migrations and backups |
| `QDRANT_API_KEY` | Required by Qdrant and the API |
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY` | `ollama` (local), `openai_compatible` (vLLM, Groq, Together…), `gemini`, or `none` for extractive mode. With a hosted provider, retrieved document text is sent to that provider |
| `EMBEDDING_*`, `RERANKER_*` | Default: local BGE-M3 and BGE reranker. An `http` backend can point at a separate inference service |
| `EMAIL_BACKEND`, `SMTP_*` | Production requires `smtp`. Locally, `--profile dev` provides Mailpit at http://127.0.0.1:8025 |
| `HTTP_PORT`, `HTTPS_PORT`, `TLS_CERT_DIR` | `TLS_CERT_DIR` must contain `fullchain.pem` and `privkey.pem` |
| `API_WORKERS` | Uvicorn processes per API container |

When `ENVIRONMENT=production`, the API refuses to start, with a message naming the problem, if
any of these hold:

* `SECRET_KEY` is weak or a known default;
* cookies are not `Secure`;
* CORS allows `*` or plain HTTP origins;
* email is not SMTP;
* the test embedding backend is selected;
* the development database password is in use.

Using Ollama on the Docker host: set `LLM_BASE_URL=http://host.docker.internal:11434`. On Linux
you also need `extra_hosts: ["host.docker.internal:host-gateway"]` on `api` and `worker`. If no
LLM is reachable, the assistant reports this and answers in extractive mode: verbatim passages
with citations.

## Production checklist

- [ ] A real certificate in `TLS_CERT_DIR`, renewed automatically (for example with certbot
      plus a reload of the `nginx` container)
- [ ] Unique secrets, stored in a secret manager and kept out of shell history
- [ ] `ENVIRONMENT=production`, and SMTP pointing at your relay. Do not enable the `dev` profile
- [ ] Only ports 80 and 443 reachable from outside. Compose publishes no database ports; Mailpit
      binds to 127.0.0.1 and runs only under `--profile dev`
- [ ] Scheduled backups copied off the host, and a restore tested (below)
- [ ] Logs shipped somewhere central. They are JSON on stdout; secrets are redacted
- [ ] `/api/metrics` scraped from inside the network with a super-admin session, or left off.
      nginx blocks it from outside
- [ ] Images rebuilt regularly for OS and library security patches

## Operations

| Task | Command |
|---|---|
| Logs | `docker compose logs -f api worker` |
| Discover new RBI and SEBI documents | UI: **Ingestion → Discover** (super admin), or `POST /api/ingestion/discover` |
| Grant or revoke super admin | `docker compose exec api python -m app.cli grant-superadmin --email …` / `revoke-superadmin` |
| Re-embed everything (after changing the embedding model) | `docker compose exec api python -m app.cli reindex-all` |
| Rebuild the knowledge graph | UI: **Ingestion → Rebuild graph** (super admin), or the CLI `rebuild-graph` (see restore) |
| Apply new migrations after an upgrade | `docker compose up -d --build` (the `migrate` job runs first) |
| Scale workers | `docker compose up -d --scale worker=3`. Jobs are claimed with `SKIP LOCKED` |

### Source access notes

* **RBI:** discovery uses the official RSS feed. RBI's PDF host currently answers automated
  clients with a JavaScript bot challenge. ReguLens does not bypass it; those jobs fail with a
  message asking an administrator to download the PDF and upload it manually.
* **SEBI:** the RSS feed plus the first page of the public Circulars listing. robots.txt permits
  both.
* **IRDAI:** robots.txt disallows automated access, so IRDAI documents can only be uploaded.

## Backup and recovery

What to back up:

| Store | Authoritative? | How |
|---|---|---|
| PostgreSQL (`pgdata`) | Yes: every record and the audit log | `pg_dump` |
| File storage (`storage`) | Yes: original PDFs and evidence | tar |
| AGE graph | No: derived from PostgreSQL | rebuilt after restore |
| Qdrant (`qdrant`) | No: derived from PostgreSQL chunks | re-indexed after restore |
| Models (`models`) | No: downloadable | re-downloaded |

**Back up.** Run this from the repository root with the stack up:

```bash
./scripts/backup.sh                       # writes ./backups/<UTC timestamp>/{regulens.pgdump,storage.tgz,SHA256SUMS}
```

The dump excludes the graph schema and AGE's catalogue rows: AGE stores relation ids that do not
survive `pg_restore`. Schedule the script with cron or a systemd timer, encrypt the output, and
copy it off the host. Backups contain confidential documents and personal data, so restrict
access to them.

**Restore.** Restore into a stack whose database volume is empty:

```bash
docker compose down                     # stop the stack
docker volume rm regulens_pgdata regulens_qdrant regulens_storage   # DESTROYS current data
./scripts/restore.sh ./backups/<timestamp>
```

The script does the following, refusing to run if the database already holds data:

1. Verifies the checksums.
2. Restores the database and the files.
3. Applies any newer migrations.
4. Rebuilds the graph as the schema owner.
5. Starts the stack and queues vector re-indexing.

Search results fill in as the worker re-embeds the documents.

Test the restore regularly on a separate machine. A backup you have never restored is not a
backup.

## Upgrading

```bash
git pull
./scripts/backup.sh
docker compose up -d --build
```

Migrations are forward-only. To roll back, restore the pre-upgrade backup on the previous
release.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `api` and `worker` do not start on the first run | They wait for the `models` job. If its download stalls (no growth in `docker compose run --rm --entrypoint du models -sh /models` for several minutes), run `docker compose up -d` again; completed files are reused |
| `models` exits non-zero | No route to huggingface.co. Fix outbound HTTPS, or pre-populate the `models` volume from a machine that has access |
| Changing `EMBEDDING_MODEL` or `RERANKER_MODEL` | `docker compose up -d` re-runs `models` to fetch the new model. Then run `reindex-all` for embeddings |
| `migrate` exits with `permission denied for table ag_graph` | The database volume was initialised by an older init script. Run the two `GRANT … ON ag_catalog.ag_graph, ag_catalog.ag_label` statements from `infrastructure/docker/postgres-age/init/10-roles.sh` as `postgres`, or recreate the empty volume |
| `/api/health/ready` shows `graph: degraded` | The runtime role cannot read AGE's catalogue. Apply the same init-script grants |
| Browser shows a TLS error for any host name other than `PUBLIC_HOSTNAME` | Intended. nginx refuses unknown host names during the TLS handshake |
| RBI jobs fail with "browser verification page" | RBI's bot protection. Download the PDF in a browser and upload it |

## Uninstalling

`docker compose down` stops the stack and keeps the data. `docker compose down -v` also
**deletes all volumes**: database, documents, vectors and models.
