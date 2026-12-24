from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.core.db import get_engine
from tests.conftest import PASSWORD, Api, latest_email, login, signup_verified, token_from_email


def test_signup_verify_login_logout_flow():
    api = Api()
    r = api.post("/api/auth/signup", json={"full_name": "Asha Rao", "email": "asha@example.com",
                                           "password": PASSWORD, "organization_name": "Acme Payments"})
    assert r.status_code == 201
    # unverified users cannot sign in
    r = login(api, "asha@example.com")
    assert r.status_code == 403 and "verify" in r.json()["detail"].lower()
    r = api.post("/api/auth/verify-email", json={"token": token_from_email("asha@example.com", "verify_email")})
    assert r.status_code == 200
    r = login(api, "asha@example.com")
    assert r.status_code == 200
    cookie_header = r.headers.get("set-cookie", "")
    assert "regulens_session=" in cookie_header and "HttpOnly" in cookie_header and "SameSite=lax" in cookie_header
    me = api.get("/api/auth/me").json()
    assert me["email"] == "asha@example.com"
    assert me["active_organization"]["role"] == "org_admin"
    assert "tasks.approve" in me["permissions"] and "admin.system" not in me["permissions"]
    assert api.post("/api/auth/logout").status_code == 200
    assert api.get("/api/auth/me").status_code == 401


def test_password_hash_is_argon2id(db):
    api = Api()
    signup_verified(api, "hash@example.com")
    h = db.execute(text("SELECT password_hash FROM users WHERE email='hash@example.com'")).scalar()
    assert h.startswith("$argon2id$") and PASSWORD not in h


def test_weak_password_rejected():
    api = Api()
    r = api.post("/api/auth/signup", json={"full_name": "W", "email": "w@example.com", "password": "short",
                                           "organization_name": "Org"})
    assert r.status_code == 422
    r = api.post("/api/auth/signup", json={"full_name": "W", "email": "w@example.com", "password": "alllowercaseletters",
                                           "organization_name": "Org"})
    assert r.status_code == 422


def test_login_errors_do_not_enumerate_accounts():
    api = Api()
    signup_verified(api, "real@example.com")
    a = login(api, "real@example.com", "Wrong-Password-123!")
    b = login(api, "ghost@example.com", "Wrong-Password-123!")
    assert a.status_code == b.status_code == 401
    assert a.json()["detail"] == b.json()["detail"]


def test_signup_existing_email_is_indistinguishable():
    api = Api()
    signup_verified(api, "dup@example.com")
    r = api.post("/api/auth/signup", json={"full_name": "X", "email": "DUP@example.com", "password": PASSWORD,
                                           "organization_name": "Other"})
    assert r.status_code == 201
    assert "Check your email" in r.json()["message"]


def test_forgot_password_no_enumeration_and_single_use_reset():
    api = Api()
    signup_verified(api, "reset@example.com")
    r1 = api.post("/api/auth/forgot-password", json={"email": "reset@example.com"})
    r2 = api.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert r1.status_code == r2.status_code == 200 and r1.json() == r2.json()
    token = token_from_email("reset@example.com", "password_reset")
    new_pw = "Brand-New-Password-42"
    assert api.post("/api/auth/reset-password", json={"token": token, "password": new_pw}).status_code == 200
    # single-use
    assert api.post("/api/auth/reset-password", json={"token": token, "password": new_pw + "x"}).status_code == 400
    assert login(api, "reset@example.com").status_code == 401
    assert login(api, "reset@example.com", new_pw).status_code == 200


def test_reset_token_expires():
    api = Api()
    signup_verified(api, "exp@example.com")
    api.post("/api/auth/forgot-password", json={"email": "exp@example.com"})
    token = token_from_email("exp@example.com", "password_reset")
    with get_engine().begin() as c:
        c.execute(text("UPDATE password_reset_tokens SET expires_at = :t"), {"t": datetime.now(UTC) - timedelta(minutes=1)})
    r = api.post("/api/auth/reset-password", json={"token": token, "password": "Another-Strong-Pass-1"})
    assert r.status_code == 400


def test_password_reset_revokes_existing_sessions():
    api = Api()
    signup_verified(api, "rev@example.com")
    assert login(api, "rev@example.com").status_code == 200
    other = Api()
    other.post("/api/auth/forgot-password", json={"email": "rev@example.com"})
    tok = token_from_email("rev@example.com", "password_reset")
    other.post("/api/auth/reset-password", json={"token": tok, "password": "Rotated-Password-77"})
    assert api.get("/api/auth/me").status_code == 401


def test_session_revocation_and_listing():
    a = Api()
    signup_verified(a, "multi@example.com")
    login(a, "multi@example.com")
    b = Api()
    login(b, "multi@example.com")
    sessions = a.get("/api/auth/sessions").json()
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1
    r = a.post("/api/auth/sessions/revoke-others")
    assert r.status_code == 200
    assert b.get("/api/auth/me").status_code == 401
    assert a.get("/api/auth/me").status_code == 200


def test_session_expiry_enforced():
    api = Api()
    signup_verified(api, "idle@example.com")
    login(api, "idle@example.com")
    with get_engine().begin() as c:
        c.execute(text("UPDATE sessions SET expires_at = now() - interval '1 minute'"))
    assert api.get("/api/auth/me").status_code == 401


def test_idle_timeout_enforced():
    api = Api()
    signup_verified(api, "idle2@example.com")
    login(api, "idle2@example.com")
    with get_engine().begin() as c:
        c.execute(text("UPDATE sessions SET last_seen_at = now() - interval '1 day'"))
    assert api.get("/api/auth/me").status_code == 401


def test_session_token_stored_hashed(db):
    api = Api()
    signup_verified(api, "tok@example.com")
    login(api, "tok@example.com")
    raw = api.client.cookies.get("regulens_session")
    stored = db.execute(text("SELECT token_hash FROM sessions")).scalar()
    assert raw and stored and raw != stored and len(stored) == 64


def test_change_password_rotates_session():
    api = Api()
    signup_verified(api, "chpw@example.com")
    login(api, "chpw@example.com")
    other = Api()
    login(other, "chpw@example.com")
    old_cookie = api.client.cookies.get("regulens_session")
    r = api.post("/api/auth/change-password", json={"current_password": PASSWORD, "new_password": "Next-Password-2099"})
    assert r.status_code == 200
    assert api.client.cookies.get("regulens_session") != old_cookie
    assert api.get("/api/auth/me").status_code == 200
    assert other.get("/api/auth/me").status_code == 401


def test_account_lockout_after_repeated_failures():
    api = Api()
    signup_verified(api, "lock@example.com")
    from app.security.ratelimit import limiter

    for _ in range(8):
        login(api, "lock@example.com", "Wrong-Password-000")
        limiter.reset()  # isolate lockout from rate limiting
    r = login(api, "lock@example.com")  # correct password, but locked
    assert r.status_code == 429


def test_login_rate_limited():
    api = Api()
    codes = [login(api, "spray@example.com", "Wrong-Password-111").status_code for _ in range(8)]
    assert 429 in codes


def test_verification_email_link_targets_frontend():
    api = Api()
    api.post("/api/auth/signup", json={"full_name": "L", "email": "link@example.com", "password": PASSWORD,
                                       "organization_name": "Org"})
    assert "/verify-email?token=" in latest_email("link@example.com", "verify_email")["text"]
