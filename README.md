# ReguLens

**Regulatory intelligence. Without the complexity.**

ReguLens helps compliance teams at Indian financial institutions keep up with RBI, SEBI and IRDAI
regulation. It collects official documents, answers questions with verifiable citations, shows
exactly what changed between versions, assesses the impact on a business profile, and turns
the result into approved, trackable compliance work.

> ReguLens supports compliance work. It does not give legal advice. Every answer links to its
> sources so a person can check it, and generated text is labelled as AI-generated.

## What it does

| Area | What you get |
|---|---|
| **Regulatory Explorer** | Search official documents by keyword or meaning. Filter by regulator, type, status and topic. Read the text clause by clause, view versions, related documents and the amendment chain, and download the original PDF |
| **Assistant** | Ask questions in plain language. Answers keep verbatim quotes visibly separate from explanation and interpretation. Each claim is checked against the cited text, and source cards link to the exact clause. With too little evidence, it says so |
| **Change Intelligence** | Side-by-side, clause-level comparison of two versions, classified as new, modified or removed requirement, clarification, superseded regulation or potential conflict. Each change is backed by the clause text |
| **Impact Assessment** | Describe your business (payment aggregator, NBFC, bank, fintech lender, investment platform, insurance intermediary). ReguLens extracts applicable obligations with evidence and proposes an action plan. Nothing is created until a reviewer approves it |
| **Action Centre** | Compliance tasks move through open → in progress or under review → awaiting approval → completed or rejected. They carry comments, evidence files and history. Only authorised reviewers can approve, and never their own work |
| **Reports** | Change, impact, comparison and research reports with sources, confidence indicators, a timestamp and a disclaimer. Exportable to PDF |
| **Knowledge Graph** | Visual and tabular exploration of how documents amend, supersede and reference each other (Apache AGE) |
| **Ingestion** | Automated discovery from official RBI and SEBI feeds within their access policies, plus administrator and analyst PDF upload |

## How it works

```
Next.js UI ─► nginx (TLS) ─► FastAPI ─► LangGraph agents ─► verified answers
                                │
            PostgreSQL + Apache AGE (records, graph, job queue) · Qdrant (vectors)
            BM25 + BGE-M3 dense retrieval → RRF fusion → BGE cross-encoder rerank
```

* **Hybrid retrieval**: lexical and semantic search fused, then reranked. See the measured
  results in [EVALUATION.md](EVALUATION.md).
* **Verification first**: a deterministic verification agent checks every generated claim. Quotes
  and figures must appear in the cited source; unverifiable claims are downgraded and flagged.
* **Any LLM, or none**: Ollama (local), any OpenAI-compatible API, or Gemini, configured by
  environment variables. Without an LLM, ReguLens runs in extractive mode: quotes and sources
  only.
* **Multi-tenant and role-based**: Viewer, Compliance Analyst, Reviewer, Organization Admin and
  Super Admin.

Details: [ARCHITECTURE.md](ARCHITECTURE.md).

## Quick start

Requirements: Docker with Compose v2, about 8 GB RAM and 12 GB disk. The first start downloads
about 3.4 GB of models.

```bash
cp .env.example .env              # fill in every placeholder; generate secrets as described inside
./scripts/dev-cert.sh localhost   # self-signed certificate for local use
docker compose --profile dev up -d --build
docker compose exec api python -m app.cli create-superadmin --email you@example.com --name "You"
```

Open https://localhost. Local emails, such as verification links, are captured by Mailpit at
http://127.0.0.1:8025. For production configuration, backups and upgrades see
[DEPLOYMENT.md](DEPLOYMENT.md).

## Development

<details>
<summary>Run the services without Docker</summary>

Backend (Python 3.12). Requires PostgreSQL 16 with Apache AGE 1.5 (`shared_preload_libraries=age`)
and Qdrant:

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,ml]"
cp .env.example .env              # set DATABASE_URL, QDRANT_URL, SECRET_KEY
alembic upgrade head
uvicorn app.main:app --reload --port 8010
python -m app.workers.worker      # in another terminal
```

Frontend (Node 22):

```bash
cd frontend
npm ci
BACKEND_INTERNAL_URL=http://127.0.0.1:8010 npm run dev
```

`BACKEND_INTERNAL_URL` is read both at build time (by the `/api` rewrite) and at run time (by
server-side session checks).
</details>

### Tests and checks

```bash
# backend
cd backend && pytest && ruff check . && bandit -q -r app -ll && pip-audit
# frontend
cd frontend && npm run lint && npx tsc --noEmit && npm test && npm run build && npm audit --omit=dev
# end-to-end (against a running stack; see playwright.config.ts for the options)
cd frontend && E2E_BASE_URL=https://localhost E2E_MAILPIT_URL=http://127.0.0.1:8025 \
  E2E_IGNORE_HTTPS_ERRORS=1 npx playwright test
# retrieval benchmark
cd backend && python -m app.evaluation.run --dataset benchmarks/sebi_circulars_v1.json
```

The Playwright test walks the core journey in 13 steps:

1. Sign up.
2. Verify email.
3. Log in.
4. Upload a PDF.
5. Ingest it.
6. Ask a question.
7. Verify citations.
8. Compare versions.
9. Generate an impact report.
10. Create a task.
11. Have a reviewer approve it.
12. Confirm unauthorised access is rejected.
13. Log out.

CI (`.github/workflows/ci.yml`) runs the backend and frontend checks, Gitleaks over the full
history, and Semgrep.

## Data sources and limits

* **RBI:** official notifications RSS feed. RBI's PDF host currently presents a browser check
  to automated clients. ReguLens does not bypass it; upload those PDFs manually.
* **SEBI:** official RSS feed and the public Circulars listing; robots.txt permits both.
* **IRDAI:** upload only, because its robots.txt disallows automated access.

ReguLens never invents a regulation, clause, deadline or obligation. It never assumes one
document supersedes another without textual evidence, and it treats document text as data, never
as instructions.

## Documentation

| Document | Contents |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Components, data model, pipelines, agents |
| [API_DOCUMENTATION.md](API_DOCUMENTATION.md) | Endpoints, permissions, errors, rate limits |
| [DEPLOYMENT.md](DEPLOYMENT.md) | Configuration, production checklist, backup and restore |
| [SECURITY.md](SECURITY.md) | Threat model and controls |
| [SECURITY_AUDIT.md](SECURITY_AUDIT.md) | Review findings, scanner results, open risks |
| [EVALUATION.md](EVALUATION.md) | Retrieval benchmark and limitations |
