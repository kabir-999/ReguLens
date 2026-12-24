"""Compliance Action Centre: tasks, workflow transitions, comments, evidence, activity."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, parse_uuid, require
from app.core.config import get_settings
from app.core.db import get_db
from app.models import (
    ComplianceEvidence,
    ComplianceObligation,
    ComplianceTask,
    OrganizationMember,
    RegulatoryChange,
    TaskActivity,
    TaskComment,
    User,
)
from app.security.uploads import (
    EXTENSION_FOR,
    UploadRejectedError,
    resolve_storage_path,
    store_file,
    validate_evidence_upload,
)
from app.services.audit import audit
from app.services.notify import notify, notify_org_permission

router = APIRouter(prefix="/api/tasks", tags=["tasks"])

Status = Literal["open", "under_review", "in_progress", "awaiting_approval", "completed", "rejected"]
TRANSITIONS: dict[str, set[str]] = {
    "open": {"in_progress", "under_review", "rejected"},
    "in_progress": {"under_review", "awaiting_approval", "open"},
    "under_review": {"in_progress", "awaiting_approval", "open"},
    "awaiting_approval": {"completed", "rejected", "in_progress"},
    "completed": {"open"},
    "rejected": {"open"},
}
APPROVER_ONLY = {("awaiting_approval", "completed"), ("awaiting_approval", "rejected"), ("open", "rejected"),
                 ("awaiting_approval", "in_progress"), ("completed", "open"), ("rejected", "open")}


def _user_brief(u: User | None) -> dict | None:
    return {"id": str(u.id), "full_name": u.full_name, "email": u.email} if u else None


def _view(db: Session, t: ComplianceTask, full: bool = False) -> dict:
    out = {"id": str(t.id), "title": t.title, "description": t.description, "status": t.status,
           "priority": t.priority, "due_date": t.due_date.isoformat() if t.due_date else None,
           "assignee": _user_brief(t.assignee), "source": t.source,
           "created_by": _user_brief(db.get(User, t.created_by) if t.created_by else None),
           "approved_by": _user_brief(db.get(User, t.approved_by) if t.approved_by else None),
           "approved_at": t.approved_at.isoformat() if t.approved_at else None,
           "created_at": t.created_at.isoformat(), "updated_at": t.updated_at.isoformat(),
           "obligation_id": str(t.obligation_id) if t.obligation_id else None,
           "change_id": str(t.change_id) if t.change_id else None,
           "overdue": bool(t.due_date and t.due_date < date.today() and t.status not in ("completed", "rejected"))}
    if full:
        out["comments"] = [{"id": str(c.id), "body": c.body, "author": _user_brief(c.author),
                            "created_at": c.created_at.isoformat()} for c in db.scalars(
            select(TaskComment).where(TaskComment.task_id == t.id).order_by(TaskComment.created_at)).all()]
        out["activity"] = [{"id": str(a.id), "action": a.action, "details": a.details, "actor": _user_brief(a.actor),
                            "created_at": a.created_at.isoformat()} for a in db.scalars(
            select(TaskActivity).where(TaskActivity.task_id == t.id).order_by(TaskActivity.created_at)).all()]
        out["evidence"] = [{"id": str(e.id), "filename": e.filename, "mime_type": e.mime_type, "file_size": e.file_size,
                            "sha256": e.sha256, "note": e.note, "created_at": e.created_at.isoformat(),
                            "uploaded_by": _user_brief(db.get(User, e.uploaded_by) if e.uploaded_by else None)}
                           for e in db.scalars(select(ComplianceEvidence).where(ComplianceEvidence.task_id == t.id)
                                               .order_by(ComplianceEvidence.created_at)).all()]
        if t.obligation_id:
            o = db.get(ComplianceObligation, t.obligation_id)
            out["obligation"] = {"id": str(o.id), "description": o.description, "source_quote": o.source_quote,
                                 "clause_ref": o.clause_ref, "document_id": str(o.document_id)} if o else None
        if t.change_id:
            c = db.get(RegulatoryChange, t.change_id)
            out["change"] = {"id": str(c.id), "title": c.title, "category": c.category} if c else None
    return out


def _get_task(db: Session, task_id: str, auth: AuthContext) -> ComplianceTask:
    t = db.get(ComplianceTask, parse_uuid(task_id, "task"))
    if t is None or t.organization_id != auth.org_id:
        raise HTTPException(404, "Task not found")
    return t


def _member_or_422(db: Session, org_id: uuid.UUID, user_id: str | None) -> uuid.UUID | None:
    if not user_id:
        return None
    uid = parse_uuid(user_id, "user")
    if db.scalar(select(OrganizationMember).where(OrganizationMember.organization_id == org_id,
                                                  OrganizationMember.user_id == uid)) is None:
        raise HTTPException(422, "Assignee must be a member of your organization")
    return uid


def _activity(db: Session, t: ComplianceTask, auth: AuthContext, action: str, details: dict | None = None) -> None:
    db.add(TaskActivity(organization_id=t.organization_id, task_id=t.id, actor_id=auth.user.id, action=action,
                        details=details or {}))


@router.get("")
def list_tasks(auth: AuthContext = Depends(require("tasks.read")), db: Session = Depends(get_db),
               status: list[str] = Query(default=[]), assignee: str | None = None,
               priority: str | None = Query(None, pattern="^(low|medium|high|critical)$"),
               q: str | None = Query(None, max_length=200), overdue: bool = False,
               sort: Literal["due", "updated", "priority", "created"] = "updated",
               page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)) -> dict:
    stmt = select(ComplianceTask).where(ComplianceTask.organization_id == auth.org_id)
    if status:
        stmt = stmt.where(ComplianceTask.status.in_(status))
    if assignee == "me":
        stmt = stmt.where(ComplianceTask.assignee_id == auth.user.id)
    elif assignee == "unassigned":
        stmt = stmt.where(ComplianceTask.assignee_id.is_(None))
    elif assignee:
        stmt = stmt.where(ComplianceTask.assignee_id == parse_uuid(assignee, "user"))
    if priority:
        stmt = stmt.where(ComplianceTask.priority == priority)
    if q:
        like = f"%{q.replace('%', '')}%"
        stmt = stmt.where(or_(ComplianceTask.title.ilike(like), ComplianceTask.description.ilike(like)))
    if overdue:
        stmt = stmt.where(ComplianceTask.due_date < date.today(),
                          ComplianceTask.status.notin_(["completed", "rejected"]))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    order = {"due": ComplianceTask.due_date.asc().nullslast(), "created": ComplianceTask.created_at.desc(),
             "priority": func.array_position(["critical", "high", "medium", "low"], ComplianceTask.priority)}.get(
        sort, ComplianceTask.updated_at.desc())
    rows = db.scalars(stmt.order_by(order).offset((page - 1) * page_size).limit(page_size)).all()
    counts = dict(db.execute(select(ComplianceTask.status, func.count()).where(
        ComplianceTask.organization_id == auth.org_id).group_by(ComplianceTask.status)).all())
    return {"items": [_view(db, t) for t in rows], "total": total, "page": page, "page_size": page_size,
            "status_counts": counts}


class TaskIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    description: str = Field("", max_length=10000)
    priority: Literal["low", "medium", "high", "critical"] = "medium"
    assignee_id: str | None = None
    due_date: date | None = None
    obligation_id: str | None = None
    change_id: str | None = None


@router.post("", status_code=201)
def create_task(body: TaskIn, auth: AuthContext = Depends(require("tasks.create")), db: Session = Depends(get_db)) -> dict:
    org = auth.require_org
    t = ComplianceTask(organization_id=org, title=body.title.strip(), description=body.description,
                       priority=body.priority, assignee_id=_member_or_422(db, org, body.assignee_id),
                       due_date=body.due_date, created_by=auth.user.id, source="manual")
    if body.obligation_id:
        o = db.get(ComplianceObligation, parse_uuid(body.obligation_id, "obligation"))
        if o is None or o.organization_id != org:
            raise HTTPException(404, "Obligation not found")
        t.obligation_id, t.source = o.id, "obligation"
    if body.change_id:
        c = db.get(RegulatoryChange, parse_uuid(body.change_id, "change"))
        if c is None or c.organization_id not in (None, org):
            raise HTTPException(404, "Change not found")
        t.change_id, t.source = c.id, "change"
    db.add(t)
    db.flush()
    _activity(db, t, auth, "created", {"title": t.title})
    if t.assignee_id and t.assignee_id != auth.user.id:
        notify(db, t.assignee_id, org, "task_assigned", f"Task assigned: {t.title}", "", f"/app/tasks/{t.id}")
    audit(db, "task_created", actor_id=auth.user.id, org_id=org, target_type="task", target_id=t.id)
    db.commit()
    return _view(db, t, full=True)


@router.get("/{task_id}")
def get_task(task_id: str, auth: AuthContext = Depends(require("tasks.read")), db: Session = Depends(get_db)) -> dict:
    return _view(db, _get_task(db, task_id, auth), full=True)


class TaskPatch(BaseModel):
    title: str | None = Field(None, min_length=3, max_length=300)
    description: str | None = Field(None, max_length=10000)
    priority: Literal["low", "medium", "high", "critical"] | None = None
    assignee_id: str | None = None
    due_date: date | None = None
    clear_due_date: bool = False


@router.patch("/{task_id}")
def update_task(task_id: str, body: TaskPatch, auth: AuthContext = Depends(require("tasks.update")),
                db: Session = Depends(get_db)) -> dict:
    t = _get_task(db, task_id, auth)
    if t.status in ("completed", "rejected"):
        raise HTTPException(409, "Closed tasks cannot be edited; reopen first")
    changes = {}
    for field in ("title", "description", "priority"):
        val = getattr(body, field)
        if val is not None and val != getattr(t, field):
            changes[field] = val if field != "description" else "updated"
            setattr(t, field, val)
    if body.assignee_id is not None:
        new = _member_or_422(db, t.organization_id, body.assignee_id) if body.assignee_id else None
        if new != t.assignee_id:
            t.assignee_id = new
            changes["assignee_id"] = str(new) if new else None
            if new and new != auth.user.id:
                notify(db, new, t.organization_id, "task_assigned", f"Task assigned: {t.title}", "", f"/app/tasks/{t.id}")
    if body.clear_due_date:
        t.due_date, changes["due_date"] = None, None
    elif body.due_date is not None and body.due_date != t.due_date:
        t.due_date, changes["due_date"] = body.due_date, body.due_date.isoformat()
    if changes:
        _activity(db, t, auth, "updated", changes)
        audit(db, "task_updated", actor_id=auth.user.id, org_id=t.organization_id, target_type="task", target_id=t.id,
              details={"fields": list(changes)})
    db.commit()
    return _view(db, t, full=True)


class TransitionIn(BaseModel):
    status: Status
    comment: str | None = Field(None, max_length=4000)


@router.post("/{task_id}/transition")
def transition(task_id: str, body: TransitionIn, auth: AuthContext = Depends(require("tasks.update")),
               db: Session = Depends(get_db)) -> dict:
    t = _get_task(db, task_id, auth)
    src, dst = t.status, body.status
    if dst not in TRANSITIONS.get(src, set()):
        raise HTTPException(409, f"Cannot move a task from {src.replace('_', ' ')} to {dst.replace('_', ' ')}")
    if (src, dst) in APPROVER_ONLY:
        if not auth.can("tasks.approve"):
            audit(db, "permission_denied", actor_id=auth.user.id, org_id=auth.org_id, severity="warning",
                  target_type="task", target_id=t.id, details={"transition": f"{src}->{dst}"})
            db.commit()
            raise HTTPException(403, "Only reviewers or administrators can approve, reject or reopen tasks")
        if dst == "completed" and t.assignee_id == auth.user.id:
            raise HTTPException(403, "Segregation of duties: the assignee cannot approve their own task")
    if dst == "rejected" and not (body.comment and body.comment.strip()):
        raise HTTPException(422, "A reason is required when rejecting a task")
    t.status = dst
    if dst == "completed":
        t.approved_by, t.approved_at, t.closed_at = auth.user.id, datetime.now(UTC), datetime.now(UTC)
    elif dst == "rejected":
        t.closed_at = datetime.now(UTC)
    elif src in ("completed", "rejected"):
        t.closed_at = t.approved_at = t.approved_by = None
    _activity(db, t, auth, "status_changed", {"from": src, "to": dst, "comment": (body.comment or "")[:500] or None})
    if body.comment and body.comment.strip():
        db.add(TaskComment(organization_id=t.organization_id, task_id=t.id, author_id=auth.user.id, body=body.comment.strip()))
    if dst == "awaiting_approval":
        notify_org_permission(db, t.organization_id, "tasks.approve", "task_approval", f"Approval requested: {t.title}",
                              "", f"/app/tasks/{t.id}", exclude=auth.user.id)
    if dst in ("completed", "rejected") and t.assignee_id and t.assignee_id != auth.user.id:
        notify(db, t.assignee_id, t.organization_id, "task_decision", f"Task {dst}: {t.title}", body.comment or "",
               f"/app/tasks/{t.id}")
    audit(db, "task_status_changed", actor_id=auth.user.id, org_id=t.organization_id, target_type="task",
          target_id=t.id, details={"from": src, "to": dst},
          severity="warning" if (src, dst) in APPROVER_ONLY else "info")
    db.commit()
    return _view(db, t, full=True)


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


@router.post("/{task_id}/comments", status_code=201)
def comment(task_id: str, body: CommentIn, auth: AuthContext = Depends(require("tasks.update")),
            db: Session = Depends(get_db)) -> dict:
    t = _get_task(db, task_id, auth)
    db.add(TaskComment(organization_id=t.organization_id, task_id=t.id, author_id=auth.user.id, body=body.body.strip()))
    _activity(db, t, auth, "commented")
    db.commit()
    return _view(db, t, full=True)


@router.post("/{task_id}/evidence", status_code=201)
async def upload_evidence(task_id: str, file: UploadFile = File(...), note: str | None = Form(None, max_length=1000),
                          auth: AuthContext = Depends(require("tasks.update")), db: Session = Depends(get_db)) -> dict:
    t = _get_task(db, task_id, auth)
    content = await file.read(get_settings().max_upload_bytes + 1)
    try:
        vf = validate_evidence_upload(content, file.filename)
    except UploadRejectedError as e:
        audit(db, "upload_rejected", actor_id=auth.user.id, org_id=auth.org_id, severity="warning",
              details={"reason": str(e)[:200], "context": "evidence"})
        db.commit()
        raise HTTPException(422, str(e)) from None
    path = store_file(vf.content, "evidence", EXTENSION_FOR[vf.mime_type])
    ev = ComplianceEvidence(organization_id=t.organization_id, task_id=t.id, filename=vf.safe_name, storage_path=path,
                            mime_type=vf.mime_type, file_size=len(vf.content), sha256=vf.sha256, note=note,
                            uploaded_by=auth.user.id)
    db.add(ev)
    _activity(db, t, auth, "evidence_attached", {"filename": vf.safe_name, "sha256": vf.sha256})
    audit(db, "evidence_uploaded", actor_id=auth.user.id, org_id=t.organization_id, target_type="task",
          target_id=t.id, details={"filename": vf.safe_name, "size": len(vf.content)})
    db.commit()
    return _view(db, t, full=True)


@router.get("/{task_id}/evidence/{evidence_id}")
def download_evidence(task_id: str, evidence_id: str, auth: AuthContext = Depends(require("tasks.read")),
                      db: Session = Depends(get_db)) -> FileResponse:
    t = _get_task(db, task_id, auth)
    ev = db.get(ComplianceEvidence, parse_uuid(evidence_id, "evidence"))
    if ev is None or ev.task_id != t.id or ev.organization_id != auth.org_id:
        raise HTTPException(404, "Evidence not found")
    audit(db, "evidence_downloaded", actor_id=auth.user.id, org_id=auth.org_id, target_type="evidence", target_id=ev.id)
    db.commit()
    return FileResponse(resolve_storage_path(ev.storage_path), media_type=ev.mime_type, filename=ev.filename,
                        headers={"Content-Security-Policy": "default-src 'none'; sandbox"})


@router.delete("/{task_id}")
def delete_task(task_id: str, auth: AuthContext = Depends(require("tasks.update")), db: Session = Depends(get_db)) -> dict:
    t = _get_task(db, task_id, auth)
    if not (auth.role_key == "org_admin" or (t.created_by == auth.user.id and t.status == "open")):
        raise HTTPException(403, "Only administrators, or the creator of an open task, can delete it")
    audit(db, "task_deleted", actor_id=auth.user.id, org_id=t.organization_id, target_type="task", target_id=t.id,
          severity="warning", details={"title": t.title})
    db.delete(t)
    db.commit()
    return {"message": "Task deleted"}
