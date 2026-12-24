"""Test configuration.

Integration tests run against a real PostgreSQL 16 + Apache AGE database (TEST_DATABASE_URL)
and an in-memory Qdrant. Models: deterministic hash embedder, no reranker, and a scripted
LLM injected per test (production code paths are unchanged).
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="regulens-test-"))
os.environ.update({
    "REQUIRE_EMAIL_VERIFICATION": "true",
    "ENVIRONMENT": "test",
    "SECRET_KEY": "test-secret-key-0123456789abcdefghijklmnop",
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL",
                                   "postgresql+psycopg://regulens:regulens_dev@127.0.0.1:55432/regulens_test"),
    "QDRANT_URL": ":memory:",
    "EMBEDDING_BACKEND": "hash",
    "RERANKER_BACKEND": "none",
    "LLM_PROVIDER": "none",
    "EMAIL_BACKEND": "file",
    "EMAIL_FILE_DIR": str(_TMP / "outbox"),
    "STORAGE_DIR": str(_TMP / "storage"),
    "LOG_JSON": "false",
    "LOG_LEVEL": "WARNING",
    "RATE_LIMIT_PER_MINUTE": "10000",
    "INGESTION_MIN_DELAY_SECONDS": "0",
    "OCR_ENABLED": "false",
})

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.db import get_engine, get_sessionmaker  # noqa: E402
from app.main import app  # noqa: E402
from app.security.ratelimit import limiter  # noqa: E402

KEEP = {"roles", "permissions", "role_permissions", "regulatory_authorities", "alembic_version"}


def _reset_db() -> None:
    eng = get_engine()
    with eng.begin() as conn:
        tables = [r[0] for r in conn.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname='public'")) if r[0] not in KEEP]
        conn.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER audit_logs_no_truncate"))
        conn.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " CASCADE"))
        conn.execute(text("ALTER TABLE audit_logs ENABLE TRIGGER audit_logs_no_truncate"))
        conn.execute(text("UPDATE regulatory_authorities SET last_synced_at = NULL"))
        conn.execute(text("SELECT * FROM ag_catalog.cypher('regulens', $$ MATCH (n) DETACH DELETE n $$) AS (r ag_catalog.agtype)"))


@pytest.fixture(autouse=True)
def clean_state():
    _reset_db()
    limiter.reset()
    from app.rag import bm25
    from app.rag.vector_store import get_vector_store

    bm25.invalidate()
    store = get_vector_store()
    if store.client.collection_exists(store.collection):
        store.client.delete_collection(store.collection)
    store._ready = False
    yield


@pytest.fixture
def db():
    s = get_sessionmaker()()
    try:
        yield s
    finally:
        s.close()


class Api:
    """TestClient wrapper that performs the CSRF handshake like the real frontend."""

    def __init__(self) -> None:
        self.client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
        self.refresh_csrf()

    def refresh_csrf(self) -> None:
        self.client.get("/api/auth/csrf")

    @property
    def csrf(self) -> str | None:
        return self.client.cookies.get("regulens_csrf")

    def _h(self, headers: dict | None) -> dict:
        return {"X-CSRF-Token": self.csrf or "", **(headers or {})}

    def get(self, url, **kw):
        return self.client.get(url, **kw)

    def post(self, url, headers=None, **kw):
        return self.client.post(url, headers=self._h(headers), **kw)

    def patch(self, url, headers=None, **kw):
        return self.client.patch(url, headers=self._h(headers), **kw)

    def put(self, url, headers=None, **kw):
        return self.client.put(url, headers=self._h(headers), **kw)

    def delete(self, url, headers=None, **kw):
        return self.client.delete(url, headers=self._h(headers), **kw)


def latest_email(to: str, kind: str) -> dict:
    outdir = Path(os.environ["EMAIL_FILE_DIR"])
    for f in sorted(outdir.glob("*.json"), reverse=True):
        data = json.loads(f.read_text())
        if data["to"] == to and data["kind"] == kind:
            return data
    raise AssertionError(f"No {kind} email for {to}")


def token_from_email(to: str, kind: str) -> str:
    m = re.search(r"token=([A-Za-z0-9_\-]+)", latest_email(to, kind)["text"])
    assert m
    return m.group(1)


PASSWORD = "Correct-Horse-Battery-9"


def signup_verified(api: Api, email: str, name: str = "Test User", org: str = "Acme Payments") -> None:
    r = api.post("/api/auth/signup", json={"full_name": name, "email": email, "password": PASSWORD,
                                           "organization_name": org})
    assert r.status_code == 201, r.text
    r = api.post("/api/auth/verify-email", json={"token": token_from_email(email, "verify_email")})
    assert r.status_code == 200, r.text


def login(api: Api, email: str, password: str = PASSWORD):
    r = api.post("/api/auth/login", json={"email": email, "password": password})
    return r


@pytest.fixture
def make_user():
    """Create a verified user (own org, admin) and return a logged-in Api."""

    def _make(email: str | None = None, org: str = "Acme Payments") -> tuple[Api, str]:
        email = email or f"user-{uuid.uuid4().hex[:8]}@example.com"
        api = Api()
        signup_verified(api, email, org=org)
        assert login(api, email).status_code == 200
        return api, email

    return _make


@pytest.fixture
def org_with_roles(make_user):
    """An organization with admin, analyst, reviewer and viewer members, each logged in."""
    admin, _admin_email = make_user(org="Acme Payments")
    members = {"org_admin": admin}
    for role in ("compliance_analyst", "reviewer", "viewer"):
        api, email = make_user(org=f"{role} personal org")
        r = admin.post("/api/organization/members", json={"email": email, "role": role})
        assert r.status_code == 201, r.text
        org_id = admin.get("/api/auth/me").json()["active_organization"]["id"]
        r = api.post("/api/auth/switch-organization", json={"organization_id": org_id})
        assert r.status_code == 200
        members[role] = api
    return members


def make_superadmin(email: str) -> None:
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE users SET is_superadmin = true WHERE lower(email) = lower(:e)"), {"e": email})


class ScriptedLLM:
    """Deterministic LLM double: returns queued responses (or a function of the prompt)."""

    name = "scripted"
    model = "scripted-test"

    def __init__(self, responses=None, fn=None, fail: Exception | None = None) -> None:
        self.responses = list(responses or [])
        self.fn = fn
        self.fail = fail
        self.calls: list[tuple[str, str]] = []

    def complete(self, system, user, *, json_mode=True, max_tokens=None, temperature=None):
        from app.agents.llm import LLMResponse

        self.calls.append((system, user))
        if self.fail:
            raise self.fail
        text_out = self.fn(system, user) if self.fn else self.responses.pop(0)
        if not isinstance(text_out, str):
            text_out = json.dumps(text_out)
        return LLMResponse(text_out, len(system + user) // 4, len(text_out) // 4, self.name, self.model, 5)


@pytest.fixture
def scripted_llm(monkeypatch):
    def _install(llm: ScriptedLLM) -> ScriptedLLM:
        import app.agents.runtime as runtime

        monkeypatch.setattr(runtime, "get_llm", lambda: llm)
        return llm

    return _install
