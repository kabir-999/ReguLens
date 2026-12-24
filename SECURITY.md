# Security

This document describes ReguLens's threat model and the controls in the code. For the findings
of the security review and the scanner results, see [SECURITY_AUDIT.md](SECURITY_AUDIT.md). No
system is completely secure, and this document does not claim ReguLens is.

## Reporting a vulnerability

Do not open a public issue. Email the maintainers privately with the steps to reproduce, the
affected version and your assessment of the impact. Please give us reasonable time to fix the
problem before you disclose it.

## What we protect

| Asset | Why it matters |
|---|---|
| Organization-private documents, uploads and evidence | Confidential compliance material |
| Compliance records: tasks, approvals, obligations, reports | Integrity matters; approvals must be attributable |
| Credentials and sessions | Account takeover exposes everything above |
| Audit log | Needed to reconstruct who did what |
| Provider credentials (LLM key, SMTP, database, Qdrant) | Cost and data exposure |
| The public regulatory corpus | Users rely on it being genuine and unaltered |

## Threats considered

* **Cross-tenant access:** one organization reading or changing another's data.
* **Privilege escalation:** an analyst approving their own work, or a member granting themselves a role.
* **Credential attacks:** stuffing, brute force, enumeration, session theft, CSRF.
* **Prompt injection:** malicious text inside regulatory documents or uploads steering the agents.
* **Misinformation:** generated text that invents regulations, clauses, deadlines or supersession.
* **SSRF:** abuse of the ingestion fetcher to reach internal services.
* **Malicious files:** PDFs with JavaScript or launch actions, oversized or decompression-bomb files, mislabelled content types.
* **Injection:** SQL and Cypher, and XSS through document content.
* **Secret leakage:** through logs, error messages, the frontend bundle or git history.
* **Abuse of expensive endpoints:** denial of service and cost.

## Controls

### Identity and sessions
* Passwords are hashed with Argon2id. Policy: 12–256 characters, at least three character
  classes, not a common password, and not containing the email's local part. The same rules are
  enforced in the UI and the API.
* Email verification is required before sign-in. Verification and reset tokens are random, stored
  only as SHA-256 hashes, single-use, and expire after 24 hours and 30 minutes respectively.
* Sessions are opaque random tokens; only their SHA-256 is stored. Cookies are `HttpOnly`,
  `SameSite=Lax`, and `Secure` in production (start-up fails otherwise). Sessions end after 120
  minutes idle or 24 hours absolute. A password reset revokes all sessions and a password change
  revokes the others; users can list and revoke their own sessions.
* Login is limited per IP and per email. After 8 consecutive failures an account is locked for 15
  minutes. Signup, forgot-password and resend-verification give the same answer whether or not
  the email exists.
* CSRF: double-submit token, HMAC-signed and bound to the session, required on every state-changing
  `/api` request, plus an `Origin` check.

### Authorization and tenancy
* Role-based access control with a single permission catalogue (`app/security/rbac.py`), enforced
  by API dependencies on every route. The UI hides actions a user cannot take, but the API is the
  authority.
* Every tenant query is scoped to the caller's active organization. Other organizations'
  resources return `404`. Vector and BM25 searches filter on the tenant too.
* Segregation of duties: approving, rejecting and reopening tasks needs `tasks.approve`, and an
  assignee can never approve their own task. An organization must keep at least one admin. The
  Super Admin role can be granted only from the server CLI.
* Denied privileged actions are audited.

### Agents and generated content
* Agents use read-only tools. The only agent that creates anything, the Impact agent, stops at a
  human-approval interrupt; tasks are created only after an authorized reviewer approves the
  action plan. No agent deletes or modifies records.
* Retrieved text is wrapped in `<untrusted_document>` blocks, with tag-like sequences neutralized,
  under a system rule that it is data. Chunks are scanned for injection patterns and flagged.
* The Verification Agent checks every claim deterministically:
  * cited sources must exist;
  * quotes must appear in the cited text;
  * numbers and dates must appear in a cited source.

  Unverifiable regulatory claims are downgraded or removed, and interpretations are labelled.
  Without evidence the assistant says it cannot answer. Supersession and amendment links are
  recorded only from explicit text.
* With no LLM configured or reachable, the assistant runs in extractive mode: quotes and sources
  only, no generated prose.

### Input handling
* Request bodies are validated by Pydantic with `extra="forbid"` on authentication schemas. JSON
  bodies are capped at 2 MiB and uploads at 25 MiB (also enforced in nginx).
* Uploads:
  * the type comes from magic bytes, not the file name or header;
  * PDFs are opened, page-limited, and rejected if they contain JavaScript, launch actions,
    embedded files or rich media;
  * files are stored under random names outside any web root and served only as attachments.
* SQL: SQLAlchemy with bound parameters throughout. Graph: no user-supplied Cypher. Labels,
  property names and column names are checked against allowlists or strict patterns, and values
  travel as AGE parameters.
* XSS: React escapes output and no document content goes through `dangerouslySetInnerHTML`. A
  CSP is set (see the audit for its `unsafe-inline` caveat), along with `X-Frame-Options: DENY`,
  `nosniff`, `Referrer-Policy` and HSTS.
* SSRF: the ingestion fetcher allows only allowlisted regulator hosts over HTTPS. Every resolved
  address, including NAT64-embedded IPv4, must be public. Redirects are re-validated hop by hop,
  responses are size-capped, and robots.txt and per-host delays are honoured. Access controls
  such as bot challenges are respected, not bypassed.

### Secrets
* All credentials come from environment variables. `.env` files are gitignored, and `.env.example`
  files contain placeholders only.
* Settings are validated at start-up. In production the API refuses to start with a weak or
  default `SECRET_KEY`, insecure cookies, wildcard or non-HTTPS CORS origins, the test embedding
  backend, non-SMTP email, or the development database password.
* Secrets are `SecretStr` and never logged. A log processor redacts passwords, tokens, keys,
  cookies and bearer strings. Document bodies are not logged.
* The frontend only ever calls same-origin `/api`. No provider key or backend secret is exposed
  to it: Next.js inlines only `NEXT_PUBLIC_*` variables, and none of those are secret.
* CI runs Gitleaks over the full git history.

### Infrastructure
* Containers run as non-root users. Databases and Qdrant publish no host ports and sit on an
  internal network; Qdrant requires an API key.
* PostgreSQL uses least-privilege roles:
  * `regulens_owner` runs migrations;
  * `regulens_app` has only DML at runtime, and cannot `UPDATE` or `DELETE` the audit log or
    change role definitions.
  * A trigger also blocks audit-log mutation.
* nginx terminates TLS (1.2/1.3 only) and sends HSTS. It also:
  * overwrites `X-Forwarded-For` (the API trusts proxy headers only from nginx's fixed address);
  * rejects unknown `Host` names during the TLS handshake;
  * rate-limits per IP;
  * hides `/api/metrics`.
* OpenAPI docs are disabled in production and error responses never include stack traces.

## Operator responsibilities

* Use a CA-issued certificate. `scripts/dev-cert.sh` is for local use only.
* Generate unique secrets, as shown in `.env.example`, and store them in a secret manager in
  production.
* If a credential is ever exposed (committed, pasted or logged), revoke it at the provider and
  issue a new one; deleting the copy is not enough. Rewriting git history does not un-leak a
  pushed secret.
* Keep base images and dependencies patched. CI runs `pip-audit` and `npm audit`.
* Back up the database and file storage, and test restores ([DEPLOYMENT.md](DEPLOYMENT.md)).
* Run more than one API process behind a shared rate-limit store, or rely on nginx's limits. The
  in-app limiter is per process (see SECURITY_AUDIT.md).
