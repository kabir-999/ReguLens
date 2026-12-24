"""Request-scoped authentication and authorization dependencies.

Authorization is enforced here, server side, for every endpoint. Organization scoping
comes exclusively from the authenticated session — never from client-supplied ids.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.metrics import metrics
from app.models import OrganizationMember, User
from app.models import Session as UserSession
from app.security.middleware import client_ip
from app.security.ratelimit import limiter
from app.security.rbac import permissions_for
from app.security.tokens import hash_token
from app.services.audit import audit


@dataclass
class AuthContext:
    user: User
    session: UserSession
    org_id: uuid.UUID | None
    role_key: str | None
    permissions: frozenset[str]
    ip: str
    user_agent: str

    def can(self, perm: str) -> bool:
        return perm in self.permissions

    @property
    def require_org(self) -> uuid.UUID:
        if self.org_id is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "No active organization")
        return self.org_id


def _load_session(request: Request, db: Session) -> UserSession | None:
    settings = get_settings()
    token = request.cookies.get(settings.session_cookie_name)
    if not token or len(token) > 200:
        return None
    sess = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(token)))
    if sess is None or sess.revoked_at is not None:
        return None
    now = datetime.now(UTC)
    if sess.expires_at <= now or sess.last_seen_at + timedelta(minutes=settings.session_idle_minutes) <= now:
        return None
    if not sess.user.is_active:
        return None
    if sess.user.password_changed_at and sess.user.password_changed_at > sess.created_at:
        return None
    if now - sess.last_seen_at > timedelta(minutes=1):
        sess.last_seen_at = now
        db.commit()
    return sess


def get_auth(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    sess = _load_session(request, db)
    if sess is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    user = sess.user
    org_id = sess.active_organization_id
    role_key = None
    if org_id is not None:
        member = db.scalar(
            select(OrganizationMember).where(
                OrganizationMember.organization_id == org_id, OrganizationMember.user_id == user.id
            )
        )
        if member is None:
            org_id = None
        else:
            role_key = member.role.key
    if org_id is None:
        member = db.scalar(
            select(OrganizationMember).where(OrganizationMember.user_id == user.id).order_by(
                OrganizationMember.created_at
            )
        )
        if member is not None:
            org_id, role_key = member.organization_id, member.role.key
            sess.active_organization_id = org_id
            db.commit()
    perms = permissions_for(role_key or "", user.is_superadmin) if (role_key or user.is_superadmin) else frozenset()
    return AuthContext(user, sess, org_id, role_key, perms, client_ip(request),
                       request.headers.get("user-agent", "")[:400])


def get_optional_session(request: Request, db: Session = Depends(get_db)) -> UserSession | None:
    return _load_session(request, db)


def require(permission: str):
    """Dependency factory enforcing a permission, with audit on denial."""

    def _dep(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> AuthContext:
        if not auth.can(permission):
            audit(db, "permission_denied", actor_id=auth.user.id, org_id=auth.org_id, severity="warning",
                  ip=auth.ip, details={"permission": permission})
            db.commit()
            metrics.inc("permission_denials_total", {"permission": permission})
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to perform this action")
        if permission != "admin.system" and not permission.startswith(("ingestion.", "documents.manage")):
            auth.require_org  # noqa: B018 - raises if user has no organization
        return auth

    return _dep


def user_rate_limit(scope: str, per_minute: int):
    def _dep(auth: AuthContext = Depends(get_auth)) -> AuthContext:
        allowed, retry = limiter.hit(f"{scope}:{auth.user.id}", per_minute, 60)
        if not allowed:
            metrics.inc("rate_limit_violations_total", {"scope": scope})
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Rate limit exceeded. Try again shortly.",
                                headers={"Retry-After": str(int(retry) + 1)})
        return auth

    return _dep


def parse_uuid(value: str, what: str = "resource") -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except (ValueError, TypeError):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{what.capitalize()} not found") from None
