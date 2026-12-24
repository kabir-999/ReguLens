# Security audit

| | |
|---|---|
| Scope | Whole repository: backend, frontend, infrastructure and Compose stack |
| Date | 24 December 2026 |
| Method | Manual code and configuration review, automated scanners, and tests exercising security behaviour against a running stack |
| Reviewer | The AI build assistant that also wrote the code. This is **not** an independent assessment |

This audit records what was checked, what was found and what is still open. It does **not**
certify that ReguLens is secure. Some risks remain open, the reviewer is not independent, and
some planned checks (OWASP ZAP) were not run. Commission an independent penetration test before
handling real confidential data.

## Severity scale

| Rating | Meaning |
|---|---|
| Critical | Directly exploitable for cross-tenant data access, authentication bypass or remote code execution |
| High | Exploitable with modest preconditions; significant confidentiality or integrity impact |
| Medium | Needs specific conditions or has limited impact; should be fixed before production |
| Low | Defence-in-depth gap or minor information exposure |
| Informational | Observation, accepted design trade-off, or operator responsibility |

## Summary

| Severity | Open | Fixed during review |
|---|---|---|
| Critical | 0 known | 0 |
| High | 0 known | 0 |
| Medium | 4 | 2 |
| Low | 6 | 6 |
| Informational | 7 | — |

"0 known" means none were found by the methods below. It does not mean none exist.

## Open findings

### M-1: In-app rate limiter is per process and in memory (Medium)
`app/security/ratelimit.py` keeps counters in process memory. With `API_WORKERS=2`, or several
API containers, each process counts separately, so the effective limits on signup, login,
password reset, the assistant and other expensive endpoints are multiplied. Counters also reset
on restart. nginx's per-IP `limit_req` zones and the database-backed account lockout still
apply, which limits the impact.
**Recommendation:** move the counters to a shared store (Redis or PostgreSQL) before scaling out,
or tighten the nginx zones to match the intended limits.

### M-2: CSP allows inline scripts (Medium)
The Content-Security-Policy uses `script-src 'self' 'unsafe-inline'` because the Next.js App
Router emits inline bootstrap scripts. React escaping and the absence of
`dangerouslySetInnerHTML` are the current XSS defences; the CSP adds little against injected
inline script.
**Recommendation:** issue per-request nonces from middleware and switch to `'nonce-…'
'strict-dynamic'`.

### M-3: No multi-factor authentication (Medium)
Accounts are protected by password, email verification, lockout and session controls only.
Compliance data and approval rights warrant a second factor.
**Recommendation:** add TOTP or WebAuthn. Require it for organization admins, reviewers and
super admins.

### M-4: Residual prompt-injection risk (Medium)
Regulatory documents and uploads are untrusted input to the LLM. Mitigations:
* the text is wrapped and neutralised;
* injection patterns are scored and flagged;
* agents have no write or delete tools;
* the Impact agent needs human approval before creating tasks;
* every claim is checked against source text, so unverifiable statements are downgraded and
  labelled.

The model can still be steered to emphasise, omit or misframe verified content. No adversarial
test suite has been run against a real LLM: generation was in extractive mode during testing.
**Recommendation:** build an adversarial document test set, run it against each supported
provider, and keep human review in the loop for compliance decisions.

### L-1: Org admins can probe whether an email has a verified account (Low)
`POST /api/organization/members` returns a distinct 404, "No verified ReguLens account exists
for that email", which lets an organization admin test any address. Signup and password reset do
not leak this.
**Recommendation:** return a uniform "invitation sent" response and email an invitation instead.

### L-2: Pillow CVE-2026-137940 has no fixed release (Low)
`pip-audit` reports a SIGFPE in `ImageMath` integer divide and modulo on crafted mode-I TIFFs in
Pillow 13.0.0 (pulled in by reportlab and pytesseract). ReguLens never calls `ImageMath` (checked
by grep), and uploads are restricted to PDF, PNG, JPEG, TXT and CSV, so the vulnerable path is not
reachable.
**Recommendation:** upgrade as soon as a fixed release exists; CI's `pip-audit` will keep
flagging it until then.

### L-3: Account lockout can be used to lock out a known user (Low)
Eight failed logins lock an account for 15 minutes. That is an accepted trade-off against brute
force, with per-IP limits in front.
**Recommendation:** alert on bursts of `login_failed` audit events (lockouts themselves are not yet audited separately). Consider IP-scoped lockout or CAPTCHA
escalation.

### L-4: Qdrant traffic is unencrypted inside the internal network (Low)
The API key travels over plain HTTP on the `data` network, which is internal and has no published
ports.
**Recommendation:** enable Qdrant TLS if the network is shared or spans hosts.

### L-5: Backup files are not encrypted by the script (Low)
`scripts/backup.sh` writes plain dumps to a directory with mode 700. The dumps contain
confidential documents and personal data.
**Recommendation:** encrypt them (age, gpg or KMS) before copying them off the host.

### L-6: Session revocation on role change (Low)
Permissions are evaluated on every request, so a demoted or removed member loses access at their
next request. Their sessions stay valid for other organizations they belong to, which is
intended. No audit-visible session invalidation happens on demotion.
**Recommendation:** optionally revoke a member's sessions in an organization when they are
removed from it.

## Fixed during this review

| Id | Severity | Finding | Fix |
|---|---|---|---|
| F-1 | Medium | nginx HTTP→HTTPS redirect and upstream `Host` were taken from the client's `Host` header (host-header injection and open-redirect vector; Semgrep `request-host-used`) | Redirect and proxied `Host` pinned to `PUBLIC_HOSTNAME`; a default TLS server rejects unknown names during the handshake (`ssl_reject_handshake`). Verified: a request for another name fails the handshake |
| F-2 | Medium | Graph query helper composed column names into SQL without validation (Bandit B608) | Column names checked against `^[a-z][a-z0-9_]{0,30}$`; labels and properties already allowlisted; values passed as AGE parameters |
| F-3 | Low | `assert`-based checks in auth and change-detection paths would vanish under `python -O` (Bandit B101) | Replaced with explicit errors |
| F-4 | Low | XML escaping in PDF export used `xml.sax.saxutils` (Bandit B406) | Replaced with `html.escape` |
| F-5 | Low | nginx `location` blocks redefined `proxy_set_header` and `add_header`, silently dropping inherited `X-Forwarded-*` and `Host` for the web app and the security headers on static assets. Security headers were also sent twice | Header handling consolidated at server level; upstream duplicates hidden |
| F-6 | Low | `npm audit`: PostCSS advisory via Next.js | Fixed with an `overrides` pin; `npm audit` reports 0 |
| F-7 | Low | The Impact agent's checkpointer created its tables at runtime, which needs `CREATE` on `public`. Under the least-privilege runtime role, impact assessments failed in the Compose deployment (they worked locally only because the dev user owns the schema) | The tables are now created by a migration as the schema owner, and the runtime role gets DML on those four tables only. `CREATE` was **not** granted to the runtime role. Verified: `has_schema_privilege('regulens_app','public','CREATE') = false` |
| F-8 | Low | Database init granted no access to Apache AGE's catalogue, so migrations failed and the graph showed as unavailable on a fresh deployment | The init script grants the owner write and the runtime role read on `ag_catalog.ag_graph` and `ag_label` only. Verified on fresh volumes |

Two correctness issues found during review also touched the security posture:
* The worker crashed on URL ingestion results (a UUID JSON-serialisation bug), leaving jobs
  stuck as "running". Fixed, with a regression test.
* On NAT64 (DNS64) networks the SSRF guard rejected every regulator host. It now judges
  `64:ff9b::/96` addresses by their embedded IPv4 address, so private ranges remain blocked. Tests
  cover loopback, RFC 1918 and link-local metadata addresses behind NAT64.

## Informational

* **I-1: Regulator access controls are respected.** RBI's PDF host serves a JavaScript bot
  challenge to automated clients. ReguLens detects it and fails the job with an instruction to
  upload manually, instead of trying to bypass it. IRDAI is upload-only because its robots.txt
  disallows automation. Both behaviours are tested.
* **I-2: Hosted LLM data flow.** With `LLM_PROVIDER=openai_compatible` or `gemini`, retrieved
  document text and questions are sent to that provider. Organisations with confidentiality or
  data-residency obligations should use a local model (Ollama) or `none`.
* **I-3: Local secret file.** Gitleaks flagged a real-looking provider key in the developer's
  untracked root `.env`. It is gitignored and there are no commits, so it is not in git history.
  Keep it out of version control, set its mode to `600`, and rotate it if it was ever shared.
* **I-4: Audit-log immutability is enforced in the database** by a trigger and by revoking
  `UPDATE` and `DELETE` from the runtime role. A PostgreSQL superuser can still change it; ship
  logs to an external append-only store for stronger guarantees.
* **I-5: Container images were not scanned** for OS-package CVEs (no Trivy or Grype run). They
  run as non-root, but base-image vulnerabilities are unassessed.
* **I-6: No independent penetration test.** The application tests below were written by the same
  author as the code.
* **I-7: Dynamic scanning (OWASP ZAP) was not run** (see below).

## Scanner results

| Tool | Scope | Result |
|---|---|---|
| Ruff (incl. flake8-bandit rules) | `backend/` | Clean after fixes |
| Bandit (`-ll`) | `backend/app` | No medium or high issues after fixes. Two documented `nosec B608` markers on the validated graph composition |
| pip-audit | Backend runtime environment | 1 finding: Pillow CVE-2026-137940, no fix available (L-2) |
| npm audit (`--omit=dev` in CI) | `frontend/` | 0 vulnerabilities |
| Gitleaks 8.30.1 | Working tree (excluding dependencies and build output) | 4 hits: 3 false positives (test fixtures and a common-password list) and 1 real key in the untracked local `.env` (I-3). Git history is empty (no commits), so the history scan has nothing to cover yet. CI runs it over full history |
| Semgrep 1.190.0 (`p/default`, `p/owasp-top-ten`) | Backend, frontend source, infrastructure | 4 results. `request-host-used` ×2 fixed (F-1). `missing-ssl-version`: false positive, because `ssl_protocols TLSv1.2 TLSv1.3` is set. `missing-user` on the Postgres image: false positive, because the official entrypoint drops to the `postgres` user. One parse error in a TSX file (that file was not analysed) |
| OWASP ZAP | — | **Not run.** The ZAP image was not pulled and the self-signed, host-pinned TLS setup needs a dedicated target configuration. To run it: `docker run --rm --network regulens_app -t zaproxy/zap-stable zap-baseline.py -t https://nginx/` with `PUBLIC_HOSTNAME=nginx` in a test deployment |

## End-to-end verification

The 13-step Playwright journey passed against two targets:
* the local development stack;
* the Docker Compose deployment, over HTTPS through nginx, with the least-privilege database
  roles, Mailpit email, and models loaded offline from the `models` volume.

The journey covers signup, verification, login, upload and ingestion, a cited answer, a version
comparison, an impact report, task creation, approval by a separate reviewer, rejection of
unauthorized access, and logout.

## Security behaviour covered by tests

All of these were run during this review and passed: backend pytest 117/117, frontend Vitest 22/22,
and the 13-step Playwright journey (see the end-to-end note below).

* Unauthenticated API access returns 401. The app redirects to sign-in.
* Another organization's private document returns 404, in both the UI and the API.
* A state-changing request without a CSRF token returns 403, even with a valid session.
* An analyst cannot approve, and an assignee cannot approve their own task (segregation of
  duties). A reviewer can approve.
* Login lockout, generic responses for signup and reset, and single-use, expiring tokens.
* Session revocation on password change and reset.
* SSRF: private, loopback, link-local, IPv4-mapped and NAT64-embedded addresses are rejected;
  non-allowlisted hosts, credentials in URLs and odd ports are rejected.
* Upload validation: wrong magic bytes, JavaScript-bearing PDFs and oversize files are rejected.
* Prompt-injection chunks are flagged. Fabricated quotes and figures fail verification.
* Log redaction of passwords, tokens, API keys and bearer strings.
* The production configuration validator refuses insecure settings.

## Recommended next steps (priority order)

1. Independent penetration test, including authenticated multi-tenant testing.
2. MFA (M-3) and nonce-based CSP (M-2).
3. Shared rate-limit store (M-1) before running more than one API process in production.
4. Adversarial prompt-injection evaluation against the LLM provider you intend to use (M-4).
5. Container image scanning in CI, and an OWASP ZAP baseline against a staging deployment.
