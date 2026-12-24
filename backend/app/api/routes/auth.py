from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth, get_optional_session, parse_uuid
from app.core.config import get_settings
from app.core.db import get_db
from app.core.metrics import metrics
from app.models import Organization, OrganizationMember
from app.models import Session as UserSession
from app.schemas.auth import (
    ChangePasswordIn,
    EmailIn,
    LoginIn,
    MeOut,
    OrgOut,
    ResetPasswordIn,
    SessionOut,
    SignupIn,
    SwitchOrgIn,
    TokenIn,
)
from app.security.middleware import client_ip
from app.security.ratelimit import limiter
from app.security.tokens import (
    hash_password,
    hash_token,
    sign_csrf,
    validate_password_strength,
    verify_password,
)
from app.services import auth_service as svc
from app.services.audit import audit
from app.services.email import password_reset_email, verification_email

router = APIRouter(prefix="/api/auth", tags=["auth"])

GENERIC_RESET_MSG = "If an account exists for that email, a password reset link has been sent."
GENERIC_VERIFY_MSG = "If that account exists and is unverified, a new verification link has been sent."


def _limit(key: str, limit: int, window: int = 60) -> None:
    allowed, retry = limiter.hit(key, limit, window)
    if not allowed:
        metrics.inc("rate_limit_violations_total", {"scope": key.split(":")[0]})
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Please wait and try again.",
                            headers={"Retry-After": str(int(retry) + 1)})


def _set_csrf_cookie(response: Response, binding: str) -> str:
    s = get_settings()
    token = sign_csrf(s.secret_key.get_secret_value(), binding)
    response.set_cookie(s.csrf_cookie_name, token, httponly=False, secure=s.cookie_secure, samesite="lax",
                        path="/", domain=s.cookie_domain, max_age=s.session_absolute_hours * 3600)
    return token


def _set_session_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(s.session_cookie_name, token, httponly=True, secure=s.cookie_secure, samesite="lax",
                        path="/", domain=s.cookie_domain, max_age=s.session_absolute_hours * 3600)


def _clear_cookies(response: Response) -> None:
    s = get_settings()
    response.delete_cookie(s.session_cookie_name, path="/", domain=s.cookie_domain)
    _set_csrf_cookie(response, "anon")


@router.get("/csrf")
def csrf(request: Request, response: Response, sess: UserSession | None = Depends(get_optional_session)) -> dict:
    """Issue a CSRF token bound to the current session (or anonymous)."""
    s = get_settings()
    token_cookie = request.cookies.get(s.session_cookie_name)
    binding = hash_token(token_cookie) if (sess is not None and token_cookie) else "anon"
    if sess is None and token_cookie:
        response.delete_cookie(s.session_cookie_name, path="/", domain=s.cookie_domain)
    return {"csrf_token": _set_csrf_cookie(response, binding)}


@router.post("/signup", status_code=201)
def signup(body: SignupIn, request: Request, db: Session = Depends(get_db)) -> dict:
    ip = client_ip(request)
    _limit(f"signup:{ip}", 5, 3600)
    problems = validate_password_strength(body.password, body.email)
    if problems:
        raise HTTPException(422, " ".join(problems))
    existing = svc.find_user_by_email(db, body.email)
    if existing is not None:
        # Avoid account enumeration: respond identically; record the attempt in the audit log.
        audit(db, "signup_existing_email", actor_id=existing.id, ip=ip, severity="warning")
        db.commit()
        if not get_settings().require_email_verification:
            return {"message": "Account created. You can now sign in.", "verification_required": False}
        return {"message": "Account created. Check your email to verify your address."}
    user, token = svc.create_user_with_org(db, body.full_name, body.email, body.password, body.organization_name)
    verify = get_settings().require_email_verification
    if not verify:
        user.email_verified_at = datetime.now(UTC)
    audit(db, "user_signup", actor_id=user.id, ip=ip, target_type="user", target_id=user.id)
    db.commit()
    if not verify:
        return {"message": "Account created. You can now sign in.", "verification_required": False}
    verification_email(user.email, user.full_name, token)
    return {"message": "Account created. Check your email to verify your address."}


@router.post("/verify-email")
def verify_email(body: TokenIn, request: Request, db: Session = Depends(get_db)) -> dict:
    _limit(f"verify:{client_ip(request)}", 20)
    try:
        user = svc.consume_verification_token(db, body.token)
    except svc.AuthError as e:
        db.rollback()
        raise HTTPException(e.status_code, e.message) from None
    audit(db, "email_verified", actor_id=user.id, ip=client_ip(request))
    db.commit()
    return {"message": "Email verified. You can now sign in."}


@router.post("/resend-verification")
def resend_verification(body: EmailIn, request: Request, db: Session = Depends(get_db)) -> dict:
    ip = client_ip(request)
    _limit(f"resend:{ip}", 5, 900)
    _limit(f"resend-email:{body.email.lower()}", 3, 900)
    user = svc.find_user_by_email(db, body.email)
    if user is not None and user.email_verified_at is None and user.is_active:
        token = svc.issue_verification_token(db, user)
        db.commit()
        verification_email(user.email, user.full_name, token)
    return {"message": GENERIC_VERIFY_MSG}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    ip = client_ip(request)
    _limit(f"login-ip:{ip}", 20)
    _limit(f"login-email:{body.email.lower()}", 6)
    try:
        user = svc.authenticate(db, body.email, body.password)
    except svc.AuthError as e:
        target = svc.find_user_by_email(db, body.email)
        audit(db, "login_failed", actor_id=target.id if target else None, ip=ip, severity="warning",
              user_agent=request.headers.get("user-agent"), details={"reason": e.message[:80]})
        db.commit()
        metrics.inc("auth_attempts_total", {"result": "failure"})
        raise HTTPException(e.status_code, e.message) from None
    sess, token = svc.create_session(db, user, ip, request.headers.get("user-agent"))
    audit(db, "login_success", actor_id=user.id, org_id=sess.active_organization_id, ip=ip,
          user_agent=request.headers.get("user-agent"))
    db.commit()
    metrics.inc("auth_attempts_total", {"result": "success"})
    _set_session_cookie(response, token)
    csrf_token = _set_csrf_cookie(response, hash_token(token))
    return {"message": "Signed in", "csrf_token": csrf_token}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db),
           sess: UserSession | None = Depends(get_optional_session)) -> dict:
    if sess is not None:
        svc.revoke_session(db, sess.id, sess.user_id)
        audit(db, "logout", actor_id=sess.user_id, ip=client_ip(request))
        db.commit()
    _clear_cookies(response)
    return {"message": "Signed out"}


@router.post("/forgot-password")
def forgot_password(body: EmailIn, request: Request, db: Session = Depends(get_db)) -> dict:
    ip = client_ip(request)
    _limit(f"forgot-ip:{ip}", 5, 900)
    _limit(f"forgot-email:{body.email.lower()}", 3, 900)
    user = svc.find_user_by_email(db, body.email)
    if user is not None and user.is_active:
        token = svc.issue_password_reset(db, user)
        audit(db, "password_reset_requested", actor_id=user.id, ip=ip)
        db.commit()
        password_reset_email(user.email, user.full_name, token)
    else:
        # Equalise work to reduce timing-based enumeration.
        hash_password("enumeration-timing-equaliser")
    return {"message": GENERIC_RESET_MSG}


@router.post("/reset-password")
def reset_password(body: ResetPasswordIn, request: Request, db: Session = Depends(get_db)) -> dict:
    _limit(f"reset:{client_ip(request)}", 10, 900)
    problems = validate_password_strength(body.password)
    if problems:
        raise HTTPException(422, " ".join(problems))
    try:
        user = svc.reset_password(db, body.token, body.password)
    except svc.AuthError as e:
        db.rollback()
        raise HTTPException(e.status_code, e.message) from None
    audit(db, "password_reset_completed", actor_id=user.id, ip=client_ip(request), severity="warning")
    db.commit()
    return {"message": "Password updated. All sessions were signed out; please sign in again."}


def _org_list(db: Session, user_id: uuid.UUID) -> list[OrgOut]:
    rows = db.execute(
        select(OrganizationMember, Organization)
        .join(Organization, Organization.id == OrganizationMember.organization_id)
        .where(OrganizationMember.user_id == user_id)
        .order_by(Organization.name)
    ).all()
    return [OrgOut(id=o.id, name=o.name, slug=o.slug, role=m.role.key) for m, o in rows]


@router.get("/me", response_model=MeOut)
def me(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> MeOut:
    orgs = _org_list(db, auth.user.id)
    active = next((o for o in orgs if o.id == auth.org_id), None)
    return MeOut(
        id=auth.user.id, email=auth.user.email, full_name=auth.user.full_name,
        email_verified=auth.user.email_verified_at is not None, is_superadmin=auth.user.is_superadmin,
        active_organization=active, organizations=orgs, permissions=sorted(auth.permissions),
    )


@router.post("/switch-organization")
def switch_org(body: SwitchOrgIn, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> dict:
    member = db.scalar(select(OrganizationMember).where(
        OrganizationMember.organization_id == body.organization_id, OrganizationMember.user_id == auth.user.id))
    if member is None:
        raise HTTPException(404, "Organization not found")
    auth.session.active_organization_id = body.organization_id
    audit(db, "organization_switched", actor_id=auth.user.id, org_id=body.organization_id, ip=auth.ip)
    db.commit()
    return {"message": "Organization switched"}


@router.post("/change-password")
def change_password(body: ChangePasswordIn, response: Response, auth: AuthContext = Depends(get_auth),
                    db: Session = Depends(get_db)) -> dict:
    _limit(f"chpw:{auth.user.id}", 5, 900)
    if not verify_password(auth.user.password_hash, body.current_password):
        audit(db, "password_change_failed", actor_id=auth.user.id, ip=auth.ip, severity="warning")
        db.commit()
        raise HTTPException(400, "Current password is incorrect.")
    problems = validate_password_strength(body.new_password, auth.user.email)
    if problems:
        raise HTTPException(422, " ".join(problems))
    user = auth.user
    user.password_hash = hash_password(body.new_password)
    user.password_changed_at = datetime.now(UTC)
    svc.revoke_all_sessions(db, user.id)
    db.flush()
    sess, token = svc.create_session(db, user, auth.ip, auth.user_agent)
    sess.active_organization_id = auth.org_id
    audit(db, "password_changed", actor_id=user.id, ip=auth.ip, severity="warning")
    db.commit()
    _set_session_cookie(response, token)
    return {"message": "Password changed. Other sessions were signed out.",
            "csrf_token": _set_csrf_cookie(response, hash_token(token))}


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> list[SessionOut]:
    now = datetime.now(UTC)
    rows = db.scalars(select(UserSession).where(
        UserSession.user_id == auth.user.id, UserSession.revoked_at.is_(None), UserSession.expires_at > now
    ).order_by(UserSession.last_seen_at.desc()).limit(50)).all()
    return [SessionOut(id=r.id, created_at=r.created_at, last_seen_at=r.last_seen_at, expires_at=r.expires_at,
                       ip_address=str(r.ip_address) if r.ip_address else None, user_agent=r.user_agent,
                       current=r.id == auth.session.id) for r in rows]


@router.delete("/sessions/{session_id}")
def revoke(session_id: str, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> dict:
    sid = parse_uuid(session_id, "session")
    if not svc.revoke_session(db, sid, auth.user.id):
        raise HTTPException(404, "Session not found")
    audit(db, "session_revoked", actor_id=auth.user.id, ip=auth.ip, target_type="session", target_id=sid)
    db.commit()
    return {"message": "Session revoked"}


@router.post("/sessions/revoke-others")
def revoke_others(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> dict:
    n = svc.revoke_all_sessions(db, auth.user.id, except_id=auth.session.id)
    audit(db, "sessions_revoked_all", actor_id=auth.user.id, ip=auth.ip, details={"count": n})
    db.commit()
    return {"message": f"Signed out {n} other session(s)"}
