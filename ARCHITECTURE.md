# ReguLens architecture

This document describes how ReguLens is put together: the services, the data they hold, how a
regulatory document moves from source to answer, and where the trust boundaries are. For the
threat model and controls see [SECURITY.md](SECURITY.md); for operations see
[DEPLOYMENT.md](DEPLOYMENT.md).

## 1. System overview

```
                 Internet
                    │  HTTPS (TLS 1.2/1.3, HSTS)
              ┌─────▼─────┐
              │   nginx   │  rate limits, body limits, overwrites X-Forwarded-For,
              └──┬─────┬──┘  blocks /api/metrics, rejects unknown Host names
        /api/*   │     │  everything else
           ┌─────▼──┐ ┌▼───────────┐
           │  api   │ │    web     │  Next.js (App Router), server components
           │FastAPI │ │  Next.js   │  call the API over the internal network
           └─┬──┬───┘ └────────────┘
             │  │  ┌──────────────┐
             │  └─►│   worker     │  Postgres-backed job queue (SKIP LOCKED):
             │     │ (same image) │  ingestion, discovery, reindex, graph rebuild
             │     └──┬────┬──────┘
   ┌─────────▼────────▼┐  ┌▼────────┐       ┌─────────────────────────┐
   │ PostgreSQL 16     │  │ Qdrant  │       │ LLM provider (optional) │
   │ + Apache AGE 1.5  │  │ vectors │       │ Ollama / OpenAI-compat. │
   └───────────────────┘  └─────────┘       │ / Gemini, via env vars  │
        "data" network (internal: no         └─────────────────────────┘
         route to the Internet, no published ports)
```

| Service | Image | Role |
|---|---|---|
| `nginx` | `infrastructure/nginx` | TLS termination, HTTP→HTTPS redirect, rate limiting, request size limits, routing |
| `web` | `frontend/Dockerfile` | Next.js standalone server (non-root). Renders the UI; reads the session server-side via `GET /api/auth/me` |
| `api` | `backend/Dockerfile` | FastAPI app (uvicorn, non-root). All business logic, RBAC, agents |
| `worker` | same as `api` | `python -m app.workers.worker`: background jobs |
| `migrate` | same as `api` | One-shot `alembic upgrade head` as the schema-owner role, then exits |
| `models` | same as `api` | One-shot download and load of BGE-M3 and the BGE reranker into the `models` volume. `api` and `worker` then run with `HF_HUB_OFFLINE=1` |
| `db` | `infrastructure/docker/postgres-age` | PostgreSQL 16 with Apache AGE preloaded. Holds relational data, the job queue, LangGraph checkpoints and the knowledge graph |
| `qdrant` | `qdrant/qdrant` | Dense vectors (BGE-M3, 1024-d) with tenant/authority/type payload filters; API-key protected |
| `mailpit` | dev profile only | Captures outgoing email locally |

Networks: `data` is `internal: true` (db, qdrant, api, worker, migrate); `app` joins nginx, web
and api; `egress` gives api/worker outbound access for regulator sources, model downloads and a
hosted LLM if configured. No database or vector-store port is published on the host.

## 2. Backend layout (`backend/app`)

| Package | Contents |
|---|---|
| `core` | Settings (pydantic-settings; validated at start-up, refuses insecure production config), DB engine/session with statement and idle-transaction timeouts, structured logging with secret redaction, in-process metrics |
| `models` | SQLAlchemy models: tenancy (organizations, memberships, roles), auth (users, sessions, tokens), regulatory corpus (authorities, documents, versions, chunks, relationships, changes), compliance (profiles, assessments, obligations, action plans, tasks, evidence, comments), reports, investigations, notifications, audit log, ingestion jobs |
| `api/routes` | HTTP endpoints, one module per area; dependencies in `api/deps.py` resolve the session and enforce permissions |
| `security` | RBAC (`rbac.py`), CSRF/headers/body-size/rate-limit middleware, token hashing and password policy, SSRF-safe fetcher with robots.txt and politeness delay, upload validation, prompt-injection guard |
| `ingestion` | PDF extraction (PyMuPDF, OCR fallback with Tesseract), metadata extraction, clause-aware chunking, source connectors, the ingestion pipeline |
| `rag` | Query preprocessing, BM25, embeddings (local BGE-M3 / HTTP / test hash), Qdrant store, cross-encoder reranker, hybrid retriever, model warm-up |
| `graph` | Apache AGE access (`age.py`: parameterised Cypher only), fixed query catalogue (`queries.py`), graph sync from relational data |
| `agents` | LangGraph agents, provider-independent LLM client, verification agent, runtime (budgets, deadlines, run records) |
| `services` | Auth flows, email, notifications, audit writer, PDF export |
| `workers` | Job queue and worker loop |
| `evaluation` | Retrieval benchmark (metrics + runner); see [EVALUATION.md](EVALUATION.md) |
| `cli.py` | Operator commands: `create-superadmin`, `grant-superadmin`, `revoke-superadmin`, `reindex-all` |

## 3. Data model essentials

* **Tenancy.** Every organisation-owned row carries `organization_id`. Public regulator documents
  have `organization_id = NULL`; uploads marked private belong to the uploading organisation.
  Every query that reads tenant data filters on the caller's active organisation; vector search
  filters on an `org` payload (`public` or the organisation id); BM25 filters the same way.
* **Documents are versioned.** `regulatory_documents` → `document_versions` (immutable, with
  SHA-256 of the file) → `document_chunks` (clause-aware, with page and clause reference).
  A new version never overwrites an old one; `is_current` marks the latest chunks.
* **Relationships need evidence.** `document_relationships` (amends, supersedes, references, …)
  are created only from text found in the documents (e.g. "In partial modification of circular
  X dated …") and store that evidence span. ReguLens never infers supersession without it.
* **Changes** (`regulatory_changes`) are produced deterministically by clause-level comparison of
  two versions and classified into six categories: new requirement, modified requirement, removed
  requirement, clarification, superseded regulation and potential conflict. Supersession is only
  recorded when the text says so.
* **Audit log** is append-only; a database trigger rejects `UPDATE`/`DELETE` on it.
* **Ingestion jobs** live in Postgres and are claimed with `FOR UPDATE SKIP LOCKED`; stale locks
  are reclaimed after `WORKER_STALE_LOCK_MINUTES`.

## 4. Ingestion pipeline

```
discover (RSS feed / SEBI listing) ─► ingest_url job ─► SafeFetcher ─► PDF bytes
admin / analyst upload ──────────────► ingest_upload job ─────────────┘
        │
        ▼
 validate (magic bytes, size, page count, no JavaScript/launch actions)
 → SHA-256 dedup (per organisation) → extract text (PyMuPDF; OCR if a page has no text layer)
 → metadata (number, dates, authority, type) → clause-aware chunking (keeps numbered clauses
   intact, splits long clauses at sentence boundaries) → prompt-injection scan (flags chunks)
 → embed (BGE-M3) — done before any write so no transaction stays open during inference
 → persist version + chunks → upsert vectors to Qdrant → extract references and resolve
   relationships → diff against the previous version (if any) → sync the graph → notify
```

Sources: RBI and SEBI are discovered from their official RSS feeds; SEBI additionally from the
first page of its public Circulars listing (the feed only holds ~30 mixed items). Every request
goes through `SafeFetcher`: host allowlist, HTTPS only, DNS resolution checked against private
ranges (including NAT64-embedded addresses), redirects followed manually with every hop re-validated
(max 5), robots.txt
honoured, per-host politeness delay, response size cap. IRDAI's robots.txt disallows all
automated access, so IRDAI is upload-only. RBI's PDF host currently serves a JavaScript bot
challenge to automated clients; ReguLens does not attempt to bypass it and marks such jobs failed
with instructions to upload the PDF manually.

## 5. Retrieval

`rag/retriever.py` implements: query preprocessing (normalisation, authority/year detection,
abbreviation expansion) → metadata filters (tenant, authority, type, dates) → BM25 (k=40 by
default) and dense search in Qdrant (k=40) → Reciprocal Rank Fusion (k=60) → cross-encoder rerank
of the top 24 (BGE reranker base) → graph expansion through AGE (related and amending documents)
→ context assembly under a token budget. Each stage degrades gracefully: if dense search or the
reranker is unavailable the answer says so in its warnings and continues with what is available.

## 6. Agents

All agents are LangGraph graphs. They have read-only tools unless stated otherwise, run under a
deadline and token budget, and record a run (inputs, timings, outcome) for audit.

| Agent | Flow | Notes |
|---|---|---|
| Research | classify → retrieve → (insufficient) → generate → verify (one bounded retry) → finalize | Answers only from retrieved evidence; refuses when evidence is insufficient |
| Change | load versions → trace amendments → diff clauses → explain (optional LLM) → finalize | Classification is deterministic; LLM text is optional, verified and labelled |
| Impact | load profile → plan queries → retrieve → extract obligations → verify → persist → propose action plan → **interrupt** → create tasks | Checkpointed in Postgres. Pauses for human approval; tasks are created only after an authorised reviewer approves |
| Report | gather verified records → summarise (optional LLM, verified) → assemble | Evidence, interpretation and recommendations kept in separate sections |
| Verification | deterministic checks | Citation ids must exist; quotes must appear in the cited source; numbers/dates in a claim must appear in a cited source; unverifiable regulatory claims are downgraded and flagged |

Retrieved text is always passed to the LLM inside `<untrusted_document>` blocks (with tag-like
sequences neutralised) and a system rule that their content is data, never instructions. Chunks
whose prompt-injection score is ≥ 0.5 carry an `injection_warning` attribute and are flagged in the
UI. Independently of what the model writes, the Verification Agent only lets through claims whose
quotes and figures appear in the cited sources, and agents have no write tools, so a successful
injection can at worst produce an unverified (and labelled) sentence.

When no LLM is configured (`LLM_PROVIDER=none`) or the provider is unreachable (circuit breaker
open), the assistant runs in **extractive mode**: it returns the most relevant verbatim passages
with citations and says that no generated explanation is available.

## 7. Knowledge graph (Apache AGE)

Graph `regulens` (setting `AGE_GRAPH_NAME`) uses a closed set of vertex labels
(`RegulatoryAuthority`, `Regulation`, `Circular`, `MasterDirection`, `Section`, `Clause`,
`Obligation`, `RegulatedEntity`, `BusinessFunction`, `Deadline`, `Amendment`, `RegulatoryTopic`) and
edge types (`ISSUED_BY`, `CONTAINS`, `HAS_CLAUSE`, `DEFINES`, `APPLIES_TO`, `AMENDS`, `SUPERSEDES`,
`REFERENCES`, `RELATED_TO`, `HAS_DEADLINE`, `AFFECTS`, `REQUIRES_ACTION`), defined in `graph/age.py`.
It is derived data: `graph_rebuild` regenerates it from relational tables. Users never submit
Cypher. The API exposes a fixed catalogue of parameterised queries (`graph/queries.py`); graph
labels and returned column names are validated against strict patterns before composition, and
all values are passed as AGE parameters.

## 8. Frontend (`frontend/`)

Next.js App Router with TypeScript, Tailwind v4 and shadcn/ui. Route groups: `/` (marketing),
`(auth)` (login, signup, verify, reset), `/app/*` (authenticated). `middleware.ts` is an
optimistic redirect for requests without a session cookie; the real check is server-side in
`app/app/layout.tsx` (`getMe()` → `/api/auth/me`) and, authoritatively, in the API. The browser
talks only to same-origin `/api/*` (rewritten to the API), so the session cookie is `HttpOnly`,
`SameSite=Lax` and `Secure` in production, and no API secret ever reaches the bundle. Mutations
send the `X-CSRF-Token` header (double-submit, HMAC-signed). Client data fetching uses SWR; forms
use React Hook Form + Zod; charts use Recharts with screen-reader tables.

## 9. Observability

* Structured JSON logs (structlog) with request ids; a redaction processor strips passwords,
  tokens, API keys, cookies and bearer strings, and document bodies are never logged.
* `/api/health` (liveness) and `/api/health/ready` (database required; Qdrant and graph reported as
  `degraded` if unavailable) are public; `/api/metrics`
  (Prometheus text) requires the `admin.system` permission and is blocked at nginx.
* Containers declare health checks; compose waits on them for start-up ordering.
