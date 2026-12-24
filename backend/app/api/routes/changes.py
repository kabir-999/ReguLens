from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.agents.change import run_change_analysis
from app.agents.runtime import AgentContext
from app.api.deps import AuthContext, parse_uuid, require, user_rate_limit
from app.core.db import get_db
from app.models import DocumentVersion, RegulatoryAuthority, RegulatoryChange, RegulatoryDocument
from app.models.regulatory import CHANGE_CATEGORIES
from app.services.audit import audit

router = APIRouter(prefix="/api/changes", tags=["changes"])


def _visible(stmt, org_id):
    return stmt.where(or_(RegulatoryChange.organization_id.is_(None), RegulatoryChange.organization_id == org_id))


def _doc_brief(db: Session, doc_id, version_id) -> dict | None:
    if not doc_id:
        return None
    d = db.get(RegulatoryDocument, doc_id)
    v = db.get(DocumentVersion, version_id) if version_id else None
    return {"id": str(d.id), "title": d.title, "document_number": d.document_number, "status": d.status,
            "version_id": str(v.id) if v else None, "version_number": v.version_number if v else None,
            "source_url": (v.source_url if v else None) or d.source_url} if d else None


def _view(db: Session, c: RegulatoryChange, full: bool = False) -> dict:
    out = {
        "id": str(c.id), "authority": c.authority.code, "category": c.category, "title": c.title,
        "confidence": c.confidence, "review_status": c.review_status,
        "publication_date": c.publication_date.isoformat() if c.publication_date else None,
        "effective_date": c.effective_date.isoformat() if c.effective_date else None,
        "affected_entities": c.affected_entities, "explanation_source": c.explanation_source,
        "created_at": c.created_at.isoformat(), "previous_clause_ref": c.previous_clause_ref,
        "updated_clause_ref": c.updated_clause_ref,
        "document": _doc_brief(db, c.document_id, c.new_version_id),
        "previous_document": _doc_brief(db, c.previous_document_id, c.previous_version_id),
    }
    if full:
        out.update({"previous_clause_text": c.previous_clause_text, "updated_clause_text": c.updated_clause_text,
                    "related_obligations": c.related_obligations, "explanation": c.explanation,
                    "evidence": c.evidence})
    return out


@router.get("")
def list_changes(auth: AuthContext = Depends(require("changes.read")), db: Session = Depends(get_db),
                 category: list[str] = Query(default=[]), authority: list[str] = Query(default=[]),
                 review_status: str | None = Query(None, pattern="^(unreviewed|confirmed|dismissed)$"),
                 since: date | None = None, document_id: str | None = None,
                 min_confidence: float = Query(0.0, ge=0, le=1),
                 sort: Literal["newest", "confidence"] = "newest",
                 page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)) -> dict:
    stmt = _visible(select(RegulatoryChange), auth.org_id)
    if category:
        stmt = stmt.where(RegulatoryChange.category.in_([c for c in category if c in CHANGE_CATEGORIES]))
    if authority:
        stmt = stmt.join(RegulatoryAuthority).where(RegulatoryAuthority.code.in_(authority))
    if review_status:
        stmt = stmt.where(RegulatoryChange.review_status == review_status)
    if since:
        stmt = stmt.where(RegulatoryChange.created_at >= since)
    if document_id:
        stmt = stmt.where(RegulatoryChange.document_id == parse_uuid(document_id, "document"))
    if min_confidence:
        stmt = stmt.where(RegulatoryChange.confidence >= min_confidence)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    order = RegulatoryChange.confidence.desc() if sort == "confidence" else RegulatoryChange.created_at.desc()
    rows = db.scalars(stmt.order_by(order).offset((page - 1) * page_size).limit(page_size)).all()
    summary = dict(db.execute(_visible(select(RegulatoryChange.category, func.count()), auth.org_id)
                              .group_by(RegulatoryChange.category)).all())
    return {"items": [_view(db, c) for c in rows], "total": total, "page": page, "page_size": page_size,
            "summary": summary}


@router.get("/{change_id}")
def get_change(change_id: str, auth: AuthContext = Depends(require("changes.read")), db: Session = Depends(get_db)) -> dict:
    c = db.scalar(_visible(select(RegulatoryChange).where(RegulatoryChange.id == parse_uuid(change_id, "change")),
                           auth.org_id))
    if c is None:
        raise HTTPException(404, "Change not found")
    return _view(db, c, full=True)


class ReviewIn(BaseModel):
    review_status: Literal["confirmed", "dismissed", "unreviewed"]


@router.post("/{change_id}/review")
def review(change_id: str, body: ReviewIn, auth: AuthContext = Depends(require("changes.review")),
           db: Session = Depends(get_db)) -> dict:
    c = db.scalar(_visible(select(RegulatoryChange).where(RegulatoryChange.id == parse_uuid(change_id, "change")),
                           auth.org_id))
    if c is None:
        raise HTTPException(404, "Change not found")
    if c.organization_id is None:
        raise HTTPException(403, "Changes in the shared public corpus are reviewed per organization via tasks; "
                                 "create a task to track your organization's review.")
    c.review_status = body.review_status
    c.reviewed_by = auth.user.id
    audit(db, "change_reviewed", actor_id=auth.user.id, org_id=auth.org_id, target_type="change", target_id=c.id,
          details={"status": body.review_status})
    db.commit()
    return {"message": "Review recorded"}


class CompareIn(BaseModel):
    previous_version_id: str
    updated_version_id: str
    explain: bool = True


@router.post("/compare")
def compare(body: CompareIn, auth: AuthContext = Depends(require("changes.analyze")),
            _rl: AuthContext = Depends(user_rate_limit("compare", 10)), db: Session = Depends(get_db)) -> dict:
    parse_uuid(body.previous_version_id, "version")
    parse_uuid(body.updated_version_id, "version")
    if body.previous_version_id == body.updated_version_id:
        raise HTTPException(422, "Choose two different versions")
    ctx = AgentContext(db=db, org_id=auth.org_id, user_id=auth.user.id, agent="change")
    try:
        result = run_change_analysis(ctx, body.previous_version_id, body.updated_version_id, body.explain)
    except LookupError:
        db.commit()
        raise HTTPException(404, "Version not found") from None
    audit(db, "comparison_run", actor_id=auth.user.id, org_id=auth.org_id,
          details={"previous": body.previous_version_id, "updated": body.updated_version_id})
    db.commit()
    return result


@router.post("/{change_id}/explain")
def explain(change_id: str, auth: AuthContext = Depends(require("changes.analyze")),
            _rl: AuthContext = Depends(user_rate_limit("explain", 10)), db: Session = Depends(get_db)) -> dict:
    """Generate (and store) a verified AI explanation for one detected change."""
    c = db.scalar(_visible(select(RegulatoryChange).where(RegulatoryChange.id == parse_uuid(change_id, "change")),
                           auth.org_id))
    if c is None:
        raise HTTPException(404, "Change not found")
    if not (c.previous_version_id and c.new_version_id):
        raise HTTPException(422, "This change has no clause pair to explain")
    ctx = AgentContext(db=db, org_id=auth.org_id, user_id=auth.user.id, agent="change")
    result = run_change_analysis(ctx, str(c.previous_version_id), str(c.new_version_id), True)
    match = next((x for x in result["changes"] if x.get("updated") and x["updated"].get("clause_ref") == c.updated_clause_ref
                  and x.get("explanation_source") == "llm"), None)
    if match is None:
        match = next((x for x in result["changes"] if x.get("explanation_source") == "llm"
                      and (x.get("updated") or {}).get("text", "")[:200] == (c.updated_clause_text or "")[:200]), None)
    if match is None:
        db.commit()
        return {"explanation": c.explanation, "explanation_source": c.explanation_source,
                "warnings": result["warnings"] or ["The model did not produce an explanation for this clause."]}
    rule_note = c.explanation if c.explanation_source == "rule" else None
    c.explanation = match["explanation"] + (f"\n\nPractical impact: {match['practical_impact']}"
                                            if match.get("practical_impact") else "")
    c.explanation_source = "llm"
    c.evidence = [*[e for e in c.evidence if e.get("type") != "ai_explanation"],
                  {"type": "ai_explanation", "quote": match.get("explanation_quote"),
                   "verified": match.get("explanation_verified"), "uncertainty": match.get("uncertainty"),
                   "rule_rationale": rule_note}]
    db.commit()
    return {"explanation": c.explanation, "explanation_source": "llm", "verified": match.get("explanation_verified"),
            "uncertainty": match.get("uncertainty"), "warnings": result["warnings"]}
