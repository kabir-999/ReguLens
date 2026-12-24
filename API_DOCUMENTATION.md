# ReguLens API

The REST API served under `/api`. Every endpoint below exists in `backend/app/api/routes`. In
development (`ENVIRONMENT` ≠ `production`) the live OpenAPI schema is at `/api/openapi.json` and
Swagger UI at `/api/docs`; both are disabled in production.

## Conventions

**Base URL.** Same origin as the web app, `https://<PUBLIC_HOSTNAME>/api`. The browser never
calls the API on another origin.

**Authentication.** A session cookie, `regulens_session`, that is `HttpOnly`, `SameSite=Lax` and `Secure` in production.
It is issued by `POST /api/auth/login`. The cookie holds an opaque random token; the server
stores only its SHA-256. Sessions expire after `SESSION_IDLE_MINUTES` (default 120) of
inactivity or `SESSION_ABSOLUTE_HOURS` (default 24). There are no API keys or bearer tokens.

**CSRF.** Every `POST`, `PUT`, `PATCH` and `DELETE` under `/api` must include the header
`X-CSRF-Token` equal to the value of the `regulens_csrf` cookie. The token is HMAC-signed and
bound to the session; `GET /api/auth/csrf` issues one. Requests with an `Origin` header that is not
an allowed origin are refused. Exempt: `/api/health*`.

**Authorization.** Each endpoint needs a permission (below), evaluated against the caller's role in
their *active organization*. Organization data is always scoped to that organization; a resource
in another organization returns `404`, not `403`, so its existence is not disclosed.

**Errors.** JSON `{"detail": "<message>"}`. Validation errors are `422` with
`{"detail": "Validation failed", "errors": [{"field": "email", "message": "..."}]}`. Unexpected
errors are `500` with a generic message; details go to the server log only.

| Status | Meaning |
|---|---|
| 400 | Malformed request (e.g. invalid id) |
| 401 | No valid session |
| 403 | Missing permission, CSRF failure, segregation-of-duties rule |
| 404 | Not found *or* not visible to your organization |
| 409 | State conflict (e.g. invalid task transition, job already running, duplicate) |
| 413 | Body too large (2 MiB JSON, 25 MiB uploads) |
| 422 | Validation failed |
| 429 | Rate limited; see `Retry-After` |

**Pagination.** List endpoints accept `page` (1-based) and `page_size` (max 100) and return
`{"items": [...], "total": n, "page": p, "page_size": s}`.

**Rate limits** (per process, in memory; nginx applies its own per-IP limits in front):

| Scope | Limit |
|---|---|
| Any `/api` request, per IP | `RATE_LIMIT_PER_MINUTE` (default 300/min) |
| Signup, per IP | 5/hour |
| Login | 20/min per IP and 6/min per email; 8 consecutive failures lock the account for 15 min |
| Forgot password | 5 per 15 min per IP, 3 per 15 min per email |
| Resend verification | 5 per 15 min per IP, 3 per 15 min per email |
| Reset password | 10 per 15 min per IP |
| Change password | 5 per 15 min per user |
| Assistant `ask` | `ASSISTANT_RATE_LIMIT_PER_MINUTE` per user |
| Compare / explain changes | 10/min per user each |
| Run impact assessment | 5/min per user |
| Generate report | 10/min per user |

## Roles and permissions

| Permission | Viewer | Compliance Analyst | Reviewer | Org Admin | Super Admin |
|---|:-:|:-:|:-:|:-:|:-:|
| `documents.read`, `graph.read`, `changes.read`, `impact.read`, `tasks.read`, `reports.read`, `org.members.read` | ✓ | ✓ | ✓ | ✓ | ✓ |
| `assistant.use`, `tasks.update`, `reports.generate`, `reports.export` | | ✓ | ✓ | ✓ | ✓ |
| `documents.upload`, `changes.analyze`, `impact.run`, `tasks.create` | | ✓ | | ✓ | ✓ |
| `changes.review`, `impact.review`, `tasks.approve` | | | ✓ | ✓ | ✓ |
| `org.members.manage`, `audit.read`, `ingestion.view` | | | | ✓ | ✓ |
| `ingestion.run`, `documents.manage_global`, `admin.system` | | | | | ✓ |

Super Admin is a platform role granted only with the CLI (`python -m app.cli grant-superadmin`),
never through the API.

## Endpoints

### System

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/health` | public | Liveness |
| GET | `/api/health/ready` | public | Readiness: database (required), vector store and graph (reported `degraded` if down) |
| GET | `/api/metrics` | `admin.system` | Prometheus text metrics (also blocked at nginx) |
| GET | `/api/admin/system` | `admin.system` | Platform overview: corpus, jobs, model and provider status |

### Authentication and account

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/auth/csrf` | public | Issue a CSRF token cookie |
| POST | `/api/auth/signup` | public | `{full_name, email, password, organization_name}`. Creates the user and an organization they administer, and sends a verification email. The response is the same whether or not the email is already registered |
| POST | `/api/auth/verify-email` | public | `{token}` |
| POST | `/api/auth/resend-verification` | public | `{email}`; always returns the same message |
| POST | `/api/auth/login` | public | `{email, password}`. Sets the session cookie. Unverified accounts are refused |
| POST | `/api/auth/logout` | public | Revokes the current session and clears cookies |
| POST | `/api/auth/forgot-password` | public | `{email}`; always returns the same message |
| POST | `/api/auth/reset-password` | public | `{token, password}`; revokes all sessions |
| GET | `/api/auth/me` | session | Current user, active organization, role, permissions, memberships |
| POST | `/api/auth/switch-organization` | session | `{organization_id}` (must be a member) |
| POST | `/api/auth/change-password` | session | `{current_password, new_password}`; revokes other sessions |
| GET | `/api/auth/sessions` | session | Your active sessions |
| DELETE | `/api/auth/sessions/{session_id}` | session | Revoke one of your sessions |
| POST | `/api/auth/sessions/revoke-others` | session | Revoke all but the current session |

Passwords must be 12–256 characters, mix character classes, and not be common or contain the
email's local part. They are hashed with Argon2id.

### Documents (Explorer)

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/documents` | `documents.read` | Full-text search and filters: `q`, `authority` (repeatable), `document_type` (repeatable), `status` (repeatable), `topic`, `document_number`, pagination |
| GET | `/api/documents/facets` | `documents.read` | Counts per authority, type and year |
| POST | `/api/documents/semantic-search` | `documents.read` | `{query, authorities?, document_types?, limit? (1–30)}`, hybrid retrieval, chunk-level results with scores and stage timings |
| GET | `/api/documents/{doc_id}` | `documents.read` | Metadata, versions, relationships (with evidence) |
| GET | `/api/documents/{doc_id}/versions/{version_id}/chunks` | `documents.read` | Clause-aware chunks, paginated; `highlight` keeps a chunk's page |
| GET | `/api/documents/{doc_id}/chunks/{chunk_id}/locate` | `documents.read` | Version and page of a chunk (for citation links) |
| GET | `/api/documents/{doc_id}/versions/{version_id}/download` | `documents.read` | Original PDF (`Content-Disposition: attachment`) |
| POST | `/api/documents/upload` | `documents.upload` | Multipart: `file` (PDF ≤ 25 MiB), `authority`, optional `title`, `document_number`, `document_type`, `publication_date`, `source_url`, `visibility` (`private`; `public` needs `documents.manage_global`), `target_document_id` (adds a new version). Returns `202 {job_id}` |
| GET | `/api/documents/jobs/{job_id}` | `documents.read` | Status of your organization's ingestion job |

### Assistant

| Method | Path | Permission | Description |
|---|---|---|---|
| POST | `/api/assistant/ask` | `assistant.use` | `{question, investigation_id?, authorities?, document_types?}` → answer, `claims[]` (each with `kind`: quote / explanation / interpretation, `verified`, `citations`), `sources[]`, `confidence`, `warnings[]`, `mode` (`generative` or `extractive`) |
| GET | `/api/assistant/conversations` | `assistant.use` | Your conversations |
| GET | `/api/assistant/conversations/{id}` | `assistant.use` or `reports.read` | Messages of a conversation in your organization |
| PATCH | `/api/assistant/conversations/{id}` | `assistant.use` | `{title}`; owner only |
| DELETE | `/api/assistant/conversations/{id}` | `assistant.use` | Owner only |

### Change intelligence

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/changes` | `changes.read` | Detected changes; filters `category`, `authority` (repeatable), `review_status`, `min_confidence` |
| GET | `/api/changes/{change_id}` | `changes.read` | Clause before and after, evidence, AI explanation (labelled) |
| POST | `/api/changes/{change_id}/review` | `changes.review` | `{review_status: confirmed, dismissed or unreviewed}` |
| POST | `/api/changes/compare` | `changes.analyze` | `{previous_version_id, updated_version_id, explain?}` → classified clause-level diff |
| POST | `/api/changes/{change_id}/explain` | `changes.analyze` | Generate (or regenerate) a verified explanation |

### Impact assessment

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/impact/entity-types` | `impact.read` | Supported entity types: `payment_aggregator`, `nbfc`, `bank`, `fintech_lender`, `investment_platform`, `insurance_intermediary` |
| GET, POST | `/api/impact/profiles` | read: `impact.read`; create: `impact.run` | Business profiles |
| PUT, DELETE | `/api/impact/profiles/{pid}` | `impact.run` | Update or delete a profile |
| POST | `/api/impact/profiles/{pid}/assess` | `impact.run` | Run the Impact agent. It stops at a proposed action plan awaiting approval |
| GET | `/api/impact/assessments` | `impact.read` | List |
| GET | `/api/impact/assessments/{aid}` | `impact.read` | Assessment with its action plan |
| GET | `/api/impact/assessments/{aid}/obligations` | `impact.read` | Extracted obligations with evidence |
| PATCH | `/api/impact/obligations/{oid}` | `review_status` needs `impact.review`; `owner_id` needs `impact.run` or `impact.review` | Review applicability, assign owner |
| POST | `/api/impact/action-plans/{plan_id}/decision` | `tasks.approve` | `{approve: bool, note?, items?}` (`items` lets the reviewer edit the proposed tasks). Approving resumes the agent, which creates the tasks |

### Action centre (tasks)

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/tasks` | `tasks.read` | Filters: `status` (repeatable), `assignee` (`me` or a user id), `priority`, `q`, `overdue`, `sort` (`due`, `updated`, `priority`, `created`), pagination |
| POST | `/api/tasks` | `tasks.create` | `{title, description?, priority, assignee_id?, due_date?, obligation_id?}` |
| GET | `/api/tasks/{task_id}` | `tasks.read` | Task, comments, evidence, activity |
| PATCH | `/api/tasks/{task_id}` | `tasks.update` | Edit fields |
| POST | `/api/tasks/{task_id}/transition` | `tasks.update`, plus `tasks.approve` for approver-only moves | `{status, comment?}`. A comment is required when rejecting |
| POST | `/api/tasks/{task_id}/comments` | `tasks.update` | `{body}` |
| POST | `/api/tasks/{task_id}/evidence` | `tasks.update` | Multipart `file` (PDF, PNG, JPEG, TXT, CSV; content-sniffed) |
| GET | `/api/tasks/{task_id}/evidence/{evidence_id}` | `tasks.read` | Download evidence |
| DELETE | `/api/tasks/{task_id}` | `tasks.update` | Delete. Org admins can delete any task; the creator can delete their own task only while it is `open` |

Task workflow:

```
open ──► in_progress ◄──► under_review
  │          │                 │
  │          └──► awaiting_approval ◄──┘
  │                 │   │   └──► in_progress (approver sends back)
  │                 │   └──► rejected ──► open (approver reopens)
  │                 └──► completed ──► open (approver reopens)
  └──► rejected (approver)
```

Moves into `completed` or `rejected`, out of `awaiting_approval` back to `in_progress`, and any
reopen need `tasks.approve`. The assignee can never approve their own task (segregation of
duties). Every transition is written to the audit log.

### Reports

| Method | Path | Permission | Description |
|---|---|---|---|
| POST | `/api/reports` | `reports.generate` | `{report_type, title?, assessment_id?, investigation_id?, document_id?, change_ids?, since? (YYYY-MM-DD)}`; `report_type` is one of `regulatory_change`, `compliance_impact`, `regulatory_comparison`, `research`, `investigation_summary` |
| GET | `/api/reports` | `reports.read` | List |
| GET | `/api/reports/{rid}` | `reports.read` | Sections, sources, confidence, disclaimer, generation timestamp |
| GET | `/api/reports/{rid}/pdf` | `reports.export` | PDF export |
| DELETE | `/api/reports/{rid}` | `reports.generate` | Delete |

### Knowledge graph

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/graph/status` | `graph.read` | Whether AGE is available, and node and edge counts |
| GET | `/api/graph/documents/{doc_id}` | `graph.read` | Neighbourhood of a document |
| GET | `/api/graph/node` | `graph.read` | One node and its edges |
| GET | `/api/graph/documents/{doc_id}/amendment-chain` | `graph.read` | Amends and supersedes chain, with evidence |

No endpoint accepts Cypher or any other query language.

### Ingestion

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/ingestion/overview` | `ingestion.view` | Corpus counts and job statistics |
| GET | `/api/ingestion/jobs` | `ingestion.view` | Jobs (your organization's; super admins also see public ones) |
| POST | `/api/ingestion/discover` | `ingestion.run` | `{authority: RBI or SEBI, limit}`. IRDAI returns `409` because its robots.txt disallows automation |
| POST | `/api/ingestion/jobs/{job_id}/retry` | `ingestion.view`; public jobs also need `ingestion.run` | Re-queue a failed job |
| POST | `/api/ingestion/graph/rebuild` | `admin.system` | Rebuild the graph from relational data |

### Workspace

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/dashboard` | `documents.read` | Dashboard aggregates (real data only) |
| GET | `/api/organization` | `org.members.read` | Organization and members |
| POST | `/api/organization/members` | `org.members.manage` | `{email, role}`; the person must already have a verified account |
| PATCH | `/api/organization/members/{user_id}` | `org.members.manage` | `{role}`; the last org admin cannot be demoted |
| DELETE | `/api/organization/members/{user_id}` | `org.members.manage` | Remove a member (not the last admin) |
| GET | `/api/notifications` | session | Your notifications |
| POST | `/api/notifications/read-all` | session | Mark all read |
| POST | `/api/notifications/{nid}/read` | session | Mark one read |
| GET | `/api/audit-logs` | `audit.read` | Organization audit log; filter `action`, pagination |

## Example: sign in and ask a question

```bash
B=https://localhost
curl -sk -c jar -b jar "$B/api/auth/csrf" > /dev/null
CSRF=$(awk '$6=="regulens_csrf"{print $7}' jar)
curl -sk -c jar -b jar -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' \
     -d '{"email":"you@example.com","password":"<your password>"}' "$B/api/auth/login"
CSRF=$(awk '$6=="regulens_csrf"{print $7}' jar)   # rotated at login
curl -sk -b jar -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' \
     -d '{"question":"What net worth must a payment aggregator maintain?","authorities":["RBI"]}' \
     "$B/api/assistant/ask"
```

`-k` is only for the local self-signed certificate. Don't use it against a real deployment.
