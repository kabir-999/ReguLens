"""Dashboard, organization members, notifications and audit log."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth, parse_uuid, require
from app.core.db import get_db
from app.models import (
    AuditLog,
    ComplianceObligation,
    ComplianceTask,
    GeneratedReport,
    Investigation,
    Notification,
    Organization,
    OrganizationMember,
    RegulatoryAuthority,
    RegulatoryChange,
    RegulatoryDocument,
    User,
)
from app.security.rbac import ASSIGNABLE_ORG_ROLES, ROLES
from app.services.audit import audit
from app.services.auth_service import find_user_by_email, role_by_key
from app.services.notify import notify

router = APIRouter(prefix="/api", tags=["workspace"])


@router.get("/dashboard")
def dashboard(auth: AuthContext = Depends(require("documents.read")), db: Session = Depends(get_db)) -> dict:
    org = auth.org_id
    vis_docs = or_(RegulatoryDocument.organization_id.is_(None), RegulatoryDocument.organization_id == org)
    vis_changes = or_(RegulatoryChange.organization_id.is_(None), RegulatoryChange.organization_id == org)
    week = datetime.now(UTC) - timedelta(days=7)
    month = datetime.now(UTC) - timedelta(days=30)
    today = date.today()
    total_docs = db.scalar(select(func.count()).select_from(RegulatoryDocument).where(vis_docs))
    new_updates = db.scalar(select(func.count()).select_from(RegulatoryDocument).where(
        vis_docs, RegulatoryDocument.created_at >= week))
    changes_30d = db.scalar(select(func.count()).select_from(RegulatoryChange).where(
        vis_changes, RegulatoryChange.created_at >= month))
    pending_reviews = db.scalar(select(func.count()).select_from(ComplianceTask).where(
        ComplianceTask.organization_id == org, ComplianceTask.status.in_(["under_review", "awaiting_approval"])))
    open_tasks = db.scalar(select(func.count()).select_from(ComplianceTask).where(
        ComplianceTask.organization_id == org, ComplianceTask.status.notin_(["completed", "rejected"])))
    unreviewed_obl = db.scalar(select(func.count()).select_from(ComplianceObligation).where(
        ComplianceObligation.organization_id == org, ComplianceObligation.review_status == "unreviewed"))
    dist = db.execute(select(RegulatoryAuthority.code, func.count(RegulatoryDocument.id))
                      .outerjoin(RegulatoryDocument, (RegulatoryDocument.authority_id == RegulatoryAuthority.id) & vis_docs)
                      .group_by(RegulatoryAuthority.code).order_by(RegulatoryAuthority.code)).all()
    trend_rows = db.execute(select(func.date_trunc("week", RegulatoryChange.created_at).label("w"), func.count())
                            .where(vis_changes, RegulatoryChange.created_at >= datetime.now(UTC) - timedelta(weeks=12))
                            .group_by("w").order_by("w")).all()
    task_deadlines = db.scalars(select(ComplianceTask).where(
        ComplianceTask.organization_id == org, ComplianceTask.due_date.is_not(None),
        ComplianceTask.status.notin_(["completed", "rejected"])).order_by(ComplianceTask.due_date).limit(6)).all()
    reg_deadlines = db.scalars(select(RegulatoryDocument).where(
        vis_docs, RegulatoryDocument.effective_date >= today).order_by(RegulatoryDocument.effective_date).limit(6)).all()
    investigations = db.scalars(select(Investigation).where(Investigation.organization_id == org)
                                .order_by(Investigation.updated_at.desc()).limit(5)).all()
    reports = db.scalars(select(GeneratedReport).where(GeneratedReport.organization_id == org)
                         .order_by(GeneratedReport.created_at.desc()).limit(5)).all()
    recent_changes = db.scalars(select(RegulatoryChange).where(vis_changes)
                                .order_by(RegulatoryChange.created_at.desc()).limit(5)).all()
    activity = db.scalars(select(AuditLog).where(AuditLog.organization_id == org, AuditLog.action.in_([
        "task_created", "task_status_changed", "report_generated", "document_uploaded", "impact_assessment_started",
        "action_plan_approved", "action_plan_rejected", "assistant_query", "member_added", "comparison_run",
    ])).order_by(AuditLog.created_at.desc()).limit(10)).all()
    actor_names = {u.id: u.full_name for u in db.scalars(select(User).where(
        User.id.in_({a.actor_user_id for a in activity if a.actor_user_id}))).all()} if activity else {}
    return {
        "metrics": {"indexed_regulations": total_docs, "new_updates_7d": new_updates, "changes_30d": changes_30d,
                    "pending_reviews": pending_reviews, "open_tasks": open_tasks,
                    "unreviewed_obligations": unreviewed_obl},
        "authority_distribution": [{"authority": c, "count": n} for c, n in dist],
        "change_trend": [{"week": w.date().isoformat(), "count": n} for w, n in trend_rows],
        "deadlines": sorted(
            [{"kind": "task", "id": str(t.id), "title": t.title, "date": t.due_date.isoformat(), "status": t.status,
              "overdue": t.due_date < today} for t in task_deadlines]
            + [{"kind": "regulation", "id": str(d.id), "title": d.title, "date": d.effective_date.isoformat(),
                "authority": d.authority.code, "evidence": d.effective_date_evidence} for d in reg_deadlines],
            key=lambda x: x["date"])[:8],
        "recent_investigations": [{"id": str(i.id), "title": i.title, "updated_at": i.updated_at.isoformat()}
                                  for i in investigations],
        "recent_reports": [{"id": str(r.id), "title": r.title, "report_type": r.report_type,
                            "created_at": r.created_at.isoformat()} for r in reports],
        "recent_changes": [{"id": str(c.id), "title": c.title, "category": c.category, "authority": c.authority.code,
                            "confidence": c.confidence, "created_at": c.created_at.isoformat()} for c in recent_changes],
        "activity": [{"id": a.id, "action": a.action, "actor": actor_names.get(a.actor_user_id),
                      "target_type": a.target_type, "target_id": a.target_id, "details": a.details,
                      "created_at": a.created_at.isoformat()} for a in activity],
    }


# ---------------------------------------------------------------- members
@router.get("/organization")
def organization(auth: AuthContext = Depends(require("org.members.read")), db: Session = Depends(get_db)) -> dict:
    org = db.get(Organization, auth.org_id)
    rows = db.execute(select(OrganizationMember, User).join(User, User.id == OrganizationMember.user_id)
                      .where(OrganizationMember.organization_id == auth.org_id).order_by(User.full_name)).all()
    return {"id": str(org.id), "name": org.name, "slug": org.slug,
            "members": [{"user_id": str(u.id), "full_name": u.full_name, "email": u.email, "role": m.role.key,
                         "role_name": m.role.name, "joined_at": m.created_at.isoformat(),
                         "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None} for m, u in rows],
            "roles": [{"key": k, "name": ROLES[k]["name"], "description": ROLES[k]["description"]}
                      for k in ASSIGNABLE_ORG_ROLES]}


class AddMemberIn(BaseModel):
    email: EmailStr
    role: str


@router.post("/organization/members", status_code=201)
def add_member(body: AddMemberIn, auth: AuthContext = Depends(require("org.members.manage")),
               db: Session = Depends(get_db)) -> dict:
    if body.role not in ASSIGNABLE_ORG_ROLES:
        raise HTTPException(422, "Invalid role")
    user = find_user_by_email(db, body.email)
    if user is None or user.email_verified_at is None:
        raise HTTPException(404, "No verified ReguLens account exists for that email. Ask them to sign up first.")
    exists = db.scalar(select(OrganizationMember).where(OrganizationMember.organization_id == auth.org_id,
                                                        OrganizationMember.user_id == user.id))
    if exists:
        raise HTTPException(409, "That user is already a member")
    db.add(OrganizationMember(organization_id=auth.org_id, user_id=user.id, role_id=role_by_key(db, body.role).id))
    org = db.get(Organization, auth.org_id)
    notify(db, user.id, auth.org_id, "membership", f"You were added to {org.name}", f"Role: {ROLES[body.role]['name']}",
           "/app")
    audit(db, "member_added", actor_id=auth.user.id, org_id=auth.org_id, target_type="user", target_id=user.id,
          severity="warning", details={"role": body.role})
    db.commit()
    return {"message": "Member added"}


class RoleIn(BaseModel):
    role: str


def _admin_count(db: Session, org_id) -> int:
    return db.scalar(select(func.count()).select_from(OrganizationMember).where(
        OrganizationMember.organization_id == org_id, OrganizationMember.role_id == role_by_key(db, "org_admin").id))


@router.patch("/organization/members/{user_id}")
def change_role(user_id: str, body: RoleIn, auth: AuthContext = Depends(require("org.members.manage")),
                db: Session = Depends(get_db)) -> dict:
    if body.role not in ASSIGNABLE_ORG_ROLES:
        raise HTTPException(422, "Invalid role")
    m = db.scalar(select(OrganizationMember).where(OrganizationMember.organization_id == auth.org_id,
                                                   OrganizationMember.user_id == parse_uuid(user_id, "member")))
    if m is None:
        raise HTTPException(404, "Member not found")
    if m.role.key == "org_admin" and body.role != "org_admin" and _admin_count(db, auth.org_id) <= 1:
        raise HTTPException(409, "An organization must keep at least one administrator")
    old = m.role.key
    m.role_id = role_by_key(db, body.role).id
    audit(db, "member_role_changed", actor_id=auth.user.id, org_id=auth.org_id, target_type="user", target_id=m.user_id,
          severity="warning", details={"from": old, "to": body.role})
    db.commit()
    return {"message": "Role updated"}


@router.delete("/organization/members/{user_id}")
def remove_member(user_id: str, auth: AuthContext = Depends(require("org.members.manage")),
                  db: Session = Depends(get_db)) -> dict:
    m = db.scalar(select(OrganizationMember).where(OrganizationMember.organization_id == auth.org_id,
                                                   OrganizationMember.user_id == parse_uuid(user_id, "member")))
    if m is None:
        raise HTTPException(404, "Member not found")
    if m.role.key == "org_admin" and _admin_count(db, auth.org_id) <= 1:
        raise HTTPException(409, "An organization must keep at least one administrator")
    audit(db, "member_removed", actor_id=auth.user.id, org_id=auth.org_id, target_type="user", target_id=m.user_id,
          severity="warning")
    db.delete(m)
    db.commit()
    return {"message": "Member removed"}


# ---------------------------------------------------------- notifications
@router.get("/notifications")
def notifications(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db),
                  unread_only: bool = False, limit: int = Query(30, ge=1, le=100)) -> dict:
    stmt = select(Notification).where(Notification.user_id == auth.user.id)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    rows = db.scalars(stmt.order_by(Notification.created_at.desc()).limit(limit)).all()
    unread = db.scalar(select(func.count()).select_from(Notification).where(
        Notification.user_id == auth.user.id, Notification.read_at.is_(None)))
    return {"items": [{"id": str(n.id), "kind": n.kind, "title": n.title, "body": n.body, "link": n.link,
                       "read": n.read_at is not None, "created_at": n.created_at.isoformat()} for n in rows],
            "unread": unread}


@router.post("/notifications/read-all")
def read_all(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> dict:
    for n in db.scalars(select(Notification).where(Notification.user_id == auth.user.id,
                                                   Notification.read_at.is_(None))).all():
        n.read_at = datetime.now(UTC)
    db.commit()
    return {"message": "All notifications marked as read"}


@router.post("/notifications/{nid}/read")
def read_one(nid: str, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> dict:
    n = db.get(Notification, parse_uuid(nid, "notification"))
    if n is None or n.user_id != auth.user.id:
        raise HTTPException(404, "Notification not found")
    n.read_at = n.read_at or datetime.now(UTC)
    db.commit()
    return {"message": "Marked as read"}


# ------------------------------------------------------------------ audit
@router.get("/audit-logs")
def audit_logs(auth: AuthContext = Depends(require("audit.read")), db: Session = Depends(get_db),
               action: str | None = Query(None, max_length=80), severity: str | None = None,
               page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200)) -> dict:
    stmt = select(AuditLog).where(AuditLog.organization_id == auth.org_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if severity:
        stmt = stmt.where(AuditLog.severity == severity)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    names = {u.id: u.full_name for u in db.scalars(select(User).where(
        User.id.in_({r.actor_user_id for r in rows if r.actor_user_id}))).all()} if rows else {}
    return {"items": [{"id": r.id, "action": r.action, "severity": r.severity, "actor": names.get(r.actor_user_id),
                       "target_type": r.target_type, "target_id": r.target_id,
                       "ip_address": str(r.ip_address) if r.ip_address else None, "details": r.details,
                       "created_at": r.created_at.isoformat()} for r in rows], "total": total}
