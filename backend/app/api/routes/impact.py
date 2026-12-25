from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.impact import DEFAULT_FUNCTIONS, mark_reviewed, resume_after_review, start_assessment
from app.agents.runtime import AgentContext
from app.api.deps import AuthContext, parse_uuid, require, user_rate_limit
from app.core.db import get_db, get_sessionmaker
from app.models import (
    ActionPlan,
    BusinessProfile,
    ComplianceObligation,
    ImpactAssessment,
    OrganizationMember,
    RegulatoryDocument,
)
from app.models.compliance import ENTITY_TYPES
from app.repositories.preload import preload
from app.services.audit import audit
from app.services.notify import notify_org_permission

router = APIRouter(prefix="/api/impact", tags=["impact"])


class ProfileIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    entity_type: Literal["payment_aggregator", "nbfc", "bank", "fintech_lender", "investment_platform",
                         "insurance_intermediary"]
    business_functions: list[str] = Field(default_factory=list, max_length=12)
    description: str = Field("", max_length=3000)

    @field_validator("business_functions")
    @classmethod
    def _funcs(cls, v: list[str]) -> list[str]:
        out = [" ".join(f.split())[:80] for f in v if f and f.strip()]
        return list(dict.fromkeys(out))


def _profile_view(p: BusinessProfile) -> dict:
    return {"id": str(p.id), "name": p.name, "entity_type": p.entity_type, "business_functions": p.business_functions,
            "description": p.description, "created_at": p.created_at.isoformat()}


@router.get("/entity-types")
def entity_types(auth: AuthContext = Depends(require("impact.read"))) -> dict:
    return {"items": [{"value": e, "default_functions": DEFAULT_FUNCTIONS[e]} for e in ENTITY_TYPES]}


@router.get("/profiles")
def profiles(auth: AuthContext = Depends(require("impact.read")), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(BusinessProfile).where(BusinessProfile.organization_id == auth.org_id)
                      .order_by(BusinessProfile.created_at.desc())).all()
    return {"items": [_profile_view(p) for p in rows]}


@router.post("/profiles", status_code=201)
def create_profile(body: ProfileIn, auth: AuthContext = Depends(require("impact.run")), db: Session = Depends(get_db)) -> dict:
    p = BusinessProfile(organization_id=auth.require_org, created_by=auth.user.id, **body.model_dump())
    db.add(p)
    db.flush()
    audit(db, "profile_created", actor_id=auth.user.id, org_id=auth.org_id, target_type="business_profile", target_id=p.id)
    db.commit()
    return _profile_view(p)


def _get_profile(db: Session, pid: str, auth: AuthContext) -> BusinessProfile:
    p = db.get(BusinessProfile, parse_uuid(pid, "profile"))
    if p is None or p.organization_id != auth.org_id:
        raise HTTPException(404, "Profile not found")
    return p


@router.put("/profiles/{pid}")
def update_profile(pid: str, body: ProfileIn, auth: AuthContext = Depends(require("impact.run")),
                   db: Session = Depends(get_db)) -> dict:
    p = _get_profile(db, pid, auth)
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    audit(db, "profile_updated", actor_id=auth.user.id, org_id=auth.org_id, target_type="business_profile", target_id=p.id)
    db.commit()
    return _profile_view(p)


@router.delete("/profiles/{pid}")
def delete_profile(pid: str, auth: AuthContext = Depends(require("impact.run")), db: Session = Depends(get_db)) -> dict:
    p = _get_profile(db, pid, auth)
    audit(db, "profile_deleted", actor_id=auth.user.id, org_id=auth.org_id, target_type="business_profile",
          target_id=p.id, severity="warning")
    db.delete(p)
    db.commit()
    return {"message": "Profile deleted"}


def _run_assessment_bg(org_id: uuid.UUID, user_id: uuid.UUID, assessment_id: uuid.UUID) -> None:
    db = get_sessionmaker()()
    try:
        ctx = AgentContext(db=db, org_id=org_id, user_id=user_id, agent="impact")
        start_assessment(ctx, assessment_id)
        a = db.get(ImpactAssessment, assessment_id)
        if a and a.status == "awaiting_review":
            notify_org_permission(db, org_id, "tasks.approve", "impact_plan_ready",
                                  "AI action plan awaiting review",
                                  f"Impact assessment for {a.profile.name} produced an action plan.",
                                  f"/app/impact/{assessment_id}")
            db.commit()
    finally:
        db.close()


@router.post("/profiles/{pid}/assess", status_code=202)
def assess(pid: str, background: BackgroundTasks, auth: AuthContext = Depends(require("impact.run")),
           _rl: AuthContext = Depends(user_rate_limit("impact", 5)), db: Session = Depends(get_db)) -> dict:
    p = _get_profile(db, pid, auth)
    a = ImpactAssessment(organization_id=auth.require_org, profile_id=p.id, status="running", created_by=auth.user.id)
    db.add(a)
    db.flush()
    audit(db, "impact_assessment_started", actor_id=auth.user.id, org_id=auth.org_id, target_type="assessment", target_id=a.id)
    db.commit()
    background.add_task(_run_assessment_bg, auth.org_id, auth.user.id, a.id)
    return {"id": str(a.id), "status": a.status}


def _assessment_view(db: Session, a: ImpactAssessment) -> dict:
    if a.status == "running" and a.created_at < datetime.now(UTC) - timedelta(minutes=30):
        a.status, a.error = "failed", "Assessment timed out (worker restarted or exceeded limits)"
        db.commit()
    plan = db.scalar(select(ActionPlan).where(ActionPlan.assessment_id == a.id).order_by(ActionPlan.created_at.desc()))
    return {"id": str(a.id), "status": a.status, "summary": a.summary, "missing_information": a.missing_information,
            "error": a.error, "created_at": a.created_at.isoformat(), "profile": _profile_view(a.profile),
            "trace": a.agent_trace,
            "obligation_count": db.scalar(select(func.count()).select_from(ComplianceObligation).where(
                ComplianceObligation.assessment_id == a.id)),
            "action_plan": {"id": str(plan.id), "status": plan.status, "items": plan.items,
                            "review_note": plan.review_note,
                            "reviewed_at": plan.reviewed_at.isoformat() if plan.reviewed_at else None} if plan else None}


@router.get("/assessments")
def assessments(auth: AuthContext = Depends(require("impact.read")), db: Session = Depends(get_db),
                page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)) -> dict:
    stmt = select(ImpactAssessment).where(ImpactAssessment.organization_id == auth.org_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(ImpactAssessment.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [{"id": str(a.id), "status": a.status, "profile": a.profile.name, "entity_type": a.profile.entity_type,
                       "summary": a.summary, "created_at": a.created_at.isoformat()} for a in rows], "total": total}


def _get_assessment(db: Session, aid: str, auth: AuthContext) -> ImpactAssessment:
    a = db.get(ImpactAssessment, parse_uuid(aid, "assessment"))
    if a is None or a.organization_id != auth.org_id:
        raise HTTPException(404, "Assessment not found")
    return a


@router.get("/assessments/{aid}")
def assessment(aid: str, auth: AuthContext = Depends(require("impact.read")), db: Session = Depends(get_db)) -> dict:
    return _assessment_view(db, _get_assessment(db, aid, auth))


@router.get("/assessments/{aid}/obligations")
def obligations(aid: str, auth: AuthContext = Depends(require("impact.read")), db: Session = Depends(get_db),
                review_status: str | None = None, business_function: str | None = None) -> dict:
    a = _get_assessment(db, aid, auth)
    stmt = select(ComplianceObligation).where(ComplianceObligation.assessment_id == a.id,
                                              ComplianceObligation.organization_id == auth.org_id)
    if review_status:
        stmt = stmt.where(ComplianceObligation.review_status == review_status)
    if business_function:
        stmt = stmt.where(ComplianceObligation.business_function == business_function)
    rows = db.scalars(stmt.order_by(ComplianceObligation.confidence.desc())).all()
    preload(db, RegulatoryDocument, [o.document_id for o in rows])  # one query, not one per obligation
    out = []
    for o in rows:
        d = db.get(RegulatoryDocument, o.document_id)
        out.append({"id": str(o.id), "description": o.description, "source_quote": o.source_quote,
                    "clause_ref": o.clause_ref, "page": o.page, "business_function": o.business_function,
                    "effective_date": o.effective_date.isoformat() if o.effective_date else None,
                    "suggested_action": o.suggested_action, "applicability_rationale": o.applicability_rationale,
                    "confidence": o.confidence, "verification_status": o.verification_status,
                    "review_status": o.review_status, "owner_id": str(o.owner_id) if o.owner_id else None,
                    "chunk_id": str(o.chunk_id) if o.chunk_id else None,
                    "document": {"id": str(d.id), "title": d.title, "document_number": d.document_number,
                                 "authority": d.authority.code} if d else None})
    return {"items": out}


class ObligationReviewIn(BaseModel):
    review_status: Literal["unreviewed", "applicable", "not_applicable", "needs_information"] | None = None
    owner_id: str | None = None


@router.patch("/obligations/{oid}")
def review_obligation(oid: str, body: ObligationReviewIn, auth: AuthContext = Depends(require("impact.read")),
                      db: Session = Depends(get_db)) -> dict:
    o = db.get(ComplianceObligation, parse_uuid(oid, "obligation"))
    if o is None or o.organization_id != auth.org_id:
        raise HTTPException(404, "Obligation not found")
    if body.review_status is not None:
        if not auth.can("impact.review"):
            raise HTTPException(403, "Reviewing applicability requires the Reviewer role")
        o.review_status = body.review_status
        o.reviewed_by = auth.user.id
    if body.owner_id is not None:
        if not auth.can("impact.run") and not auth.can("impact.review"):
            raise HTTPException(403, "You cannot assign owners")
        if body.owner_id == "":
            o.owner_id = None
        else:
            uid = parse_uuid(body.owner_id, "user")
            if db.scalar(select(OrganizationMember).where(OrganizationMember.organization_id == auth.org_id,
                                                          OrganizationMember.user_id == uid)) is None:
                raise HTTPException(422, "Owner must be a member of your organization")
            o.owner_id = uid
    audit(db, "obligation_reviewed", actor_id=auth.user.id, org_id=auth.org_id, target_type="obligation", target_id=o.id,
          details=body.model_dump(exclude_none=True))
    db.commit()
    return {"message": "Updated"}


class PlanDecisionIn(BaseModel):
    approve: bool
    note: str | None = Field(None, max_length=2000)
    items: list[dict] | None = Field(None, max_length=60)


@router.post("/action-plans/{plan_id}/decision")
def decide_plan(plan_id: str, body: PlanDecisionIn, auth: AuthContext = Depends(require("tasks.approve")),
                db: Session = Depends(get_db)) -> dict:
    plan = db.get(ActionPlan, parse_uuid(plan_id, "action plan"))
    if plan is None or plan.organization_id != auth.org_id:
        raise HTTPException(404, "Action plan not found")
    if plan.status != "pending_review":
        raise HTTPException(409, "This action plan has already been reviewed")
    mark_reviewed(plan, auth.user.id, body.approve, body.note, body.items)
    audit(db, "action_plan_approved" if body.approve else "action_plan_rejected", actor_id=auth.user.id,
          org_id=auth.org_id, target_type="action_plan", target_id=plan.id, severity="warning")
    db.commit()
    ctx = AgentContext(db=db, org_id=auth.org_id, user_id=auth.user.id, agent="impact")
    try:
        created = resume_after_review(ctx, plan.assessment_id) if plan.assessment_id else []
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None
    return {"status": plan.status, "created_task_ids": created}
