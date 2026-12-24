"""Authentication workflows: signup, verification, login, sessions, password reset."""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    EmailVerificationToken,
    Organization,
    OrganizationMember,
    PasswordResetToken,
    Role,
    User,
)
from app.models import Session as UserSession
from app.security.tokens import hash_password, hash_token, needs_rehash, new_token, verify_password


class AuthError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _now() -> datetime:
    return datetime.now(UTC)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def find_user_by_email(db: Session, email: str) -> User | None:
    from sqlalchemy import func

    return db.scalar(select(User).where(func.lower(User.email) == normalize_email(email)))


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "org"
    return f"{base}-{secrets.token_hex(3)}"


def role_by_key(db: Session, key: str) -> Role:
    role = db.scalar(select(Role).where(Role.key == key))
    if role is None:
        raise RuntimeError(f"Role {key} not seeded; run migrations")
    return role


def create_user_with_org(db: Session, full_name: str, email: str, password: str, org_name: str) -> tuple[User, str]:
    user = User(email=normalize_email(email), full_name=full_name, password_hash=hash_password(password))
    org = Organization(name=org_name, slug=_slugify(org_name))
    db.add_all([user, org])
    db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role_id=role_by_key(db, "org_admin").id))
    token = issue_verification_token(db, user)
    return user, token


def issue_verification_token(db: Session, user: User) -> str:
    db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user.id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=_now())
    )
    token = new_token()
    db.add(EmailVerificationToken(
        user_id=user.id, token_hash=hash_token(token),
        expires_at=_now() + timedelta(hours=get_settings().email_verification_ttl_hours),
    ))
    return token


def consume_verification_token(db: Session, token: str) -> User:
    row = db.scalar(
        select(EmailVerificationToken).where(EmailVerificationToken.token_hash == hash_token(token)).with_for_update()
    )
    if row is None or row.used_at is not None or row.expires_at <= _now():
        raise AuthError("This verification link is invalid or has expired.")
    row.used_at = _now()
    user = db.get(User, row.user_id)
    if user is None:
        raise AuthError("This verification link is invalid or has expired.")
    if user.email_verified_at is None:
        user.email_verified_at = _now()
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    settings = get_settings()
    user = find_user_by_email(db, email)
    if user is None:
        verify_password(None, password)  # equalise timing
        raise AuthError("Invalid email or password.", 401)
    if user.locked_until and user.locked_until > _now():
        raise AuthError("Too many failed attempts. Try again later or reset your password.", 429)
    if not verify_password(user.password_hash, password):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.login_max_failures:
            user.locked_until = _now() + timedelta(minutes=settings.login_lockout_minutes)
            user.failed_login_count = 0
        raise AuthError("Invalid email or password.", 401)
    if not user.is_active:
        raise AuthError("Invalid email or password.", 401)
    if settings.require_email_verification and user.email_verified_at is None:
        raise AuthError("Please verify your email address before signing in.", 403)
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = _now()
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return user


def create_session(db: Session, user: User, ip: str | None, user_agent: str | None) -> tuple[UserSession, str]:
    settings = get_settings()
    token = new_token()
    member = db.scalar(
        select(OrganizationMember).where(OrganizationMember.user_id == user.id).order_by(OrganizationMember.created_at)
    )
    sess = UserSession(
        user_id=user.id,
        token_hash=hash_token(token),
        active_organization_id=member.organization_id if member else None,
        expires_at=_now() + timedelta(hours=settings.session_absolute_hours),
        ip_address=ip if ip and ip not in ("unknown", "testclient") else None,
        user_agent=(user_agent or "")[:400] or None,
    )
    db.add(sess)
    db.flush()
    return sess, token


def revoke_session(db: Session, session_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    res = db.execute(
        update(UserSession)
        .where(UserSession.id == session_id, UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    return res.rowcount > 0


def revoke_all_sessions(db: Session, user_id: uuid.UUID, except_id: uuid.UUID | None = None) -> int:
    stmt = update(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
    if except_id:
        stmt = stmt.where(UserSession.id != except_id)
    return db.execute(stmt.values(revoked_at=_now())).rowcount


def issue_password_reset(db: Session, user: User) -> str:
    db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=_now())
    )
    token = new_token()
    db.add(PasswordResetToken(
        user_id=user.id, token_hash=hash_token(token),
        expires_at=_now() + timedelta(minutes=get_settings().password_reset_ttl_minutes),
    ))
    return token


def reset_password(db: Session, token: str, new_password: str) -> User:
    row = db.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_token(token)).with_for_update()
    )
    if row is None or row.used_at is not None or row.expires_at <= _now():
        raise AuthError("This reset link is invalid or has expired.")
    row.used_at = _now()
    user = db.get(User, row.user_id)
    if user is None:
        raise AuthError("This reset link is invalid or has expired.")
    user.password_hash = hash_password(new_password)
    user.password_changed_at = _now()
    user.failed_login_count = 0
    user.locked_until = None
    if user.email_verified_at is None:
        user.email_verified_at = _now()  # possession of the mailbox is proven by the reset link
    revoke_all_sessions(db, user.id)
    return user
