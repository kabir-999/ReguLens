from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Notification, OrganizationMember
from app.security.rbac import permissions_for


def notify(db: Session, user_id: uuid.UUID, org_id: uuid.UUID | None, kind: str, title: str, body: str = "",
           link: str | None = None) -> None:
    db.add(Notification(user_id=user_id, organization_id=org_id, kind=kind, title=title[:300], body=body[:2000],
                        link=link))


def notify_org_permission(db: Session, org_id: uuid.UUID, permission: str, kind: str, title: str, body: str,
                          link: str | None, exclude: uuid.UUID | None = None) -> None:
    members = db.scalars(select(OrganizationMember).where(OrganizationMember.organization_id == org_id)).all()
    for m in members:
        if m.user_id != exclude and permission in permissions_for(m.role.key):
            notify(db, m.user_id, org_id, kind, title, body, link)
