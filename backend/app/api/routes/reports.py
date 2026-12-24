from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.report import generate_report
from app.agents.runtime import AgentContext
from app.api.deps import AuthContext, parse_uuid, require, user_rate_limit
from app.core.db import get_db
from app.models import GeneratedReport, User
from app.services.audit import audit
from app.services.pdf_export import render_report_pdf

router = APIRouter(prefix="/api/reports", tags=["reports"])


class ReportIn(BaseModel):
    report_type: Literal["regulatory_change", "compliance_impact", "regulatory_comparison", "research",
                         "investigation_summary"]
    title: str | None = Field(None, max_length=300)
    assessment_id: str | None = None
    investigation_id: str | None = None
    document_id: str | None = None
    change_ids: list[str] = Field(default_factory=list, max_length=60)
    since: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


@router.post("", status_code=201)
def create(body: ReportIn, auth: AuthContext = Depends(require("reports.generate")),
           _rl: AuthContext = Depends(user_rate_limit("reports", 10)), db: Session = Depends(get_db)) -> dict:
    for f in ("assessment_id", "investigation_id", "document_id"):
        if getattr(body, f):
            parse_uuid(getattr(body, f), f.split("_")[0])
    for cid in body.change_ids:
        parse_uuid(cid, "change")
    if body.report_type == "compliance_impact" and not body.assessment_id:
        raise HTTPException(422, "Select an impact assessment")
    if body.report_type in ("research", "investigation_summary") and not body.investigation_id:
        raise HTTPException(422, "Select a research conversation")
    params = body.model_dump(exclude={"report_type", "title"}, exclude_none=True)
    ctx = AgentContext(db=db, org_id=auth.require_org, user_id=auth.user.id, agent="report")
    try:
        content = generate_report(ctx, body.report_type, params, body.title)
    except LookupError as e:
        db.commit()
        raise HTTPException(404, str(e)) from None
    rep = GeneratedReport(organization_id=auth.org_id, report_type=body.report_type, title=content["title"][:300],
                          parameters=params, content=content, created_by=auth.user.id)
    db.add(rep)
    db.flush()
    audit(db, "report_generated", actor_id=auth.user.id, org_id=auth.org_id, target_type="report", target_id=rep.id,
          details={"type": body.report_type})
    db.commit()
    return {"id": str(rep.id), "title": rep.title, "content": content}


@router.get("")
def list_reports(auth: AuthContext = Depends(require("reports.read")), db: Session = Depends(get_db),
                 report_type: str | None = None, page: int = Query(1, ge=1),
                 page_size: int = Query(20, ge=1, le=100)) -> dict:
    stmt = select(GeneratedReport).where(GeneratedReport.organization_id == auth.org_id)
    if report_type:
        stmt = stmt.where(GeneratedReport.report_type == report_type)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(GeneratedReport.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [{"id": str(r.id), "title": r.title, "report_type": r.report_type,
                       "created_at": r.created_at.isoformat(),
                       "created_by": (u.full_name if (u := db.get(User, r.created_by)) else None) if r.created_by else None,
                       "source_count": len(r.content.get("sources", [])),
                       "summary_verification": (r.content.get("confidence") or {}).get("summary_verification")}
                      for r in rows], "total": total, "page": page, "page_size": page_size}


def _get(db: Session, rid: str, auth: AuthContext) -> GeneratedReport:
    r = db.get(GeneratedReport, parse_uuid(rid, "report"))
    if r is None or r.organization_id != auth.org_id:
        raise HTTPException(404, "Report not found")
    return r


@router.get("/{rid}")
def get_report(rid: str, auth: AuthContext = Depends(require("reports.read")), db: Session = Depends(get_db)) -> dict:
    r = _get(db, rid, auth)
    return {"id": str(r.id), "title": r.title, "report_type": r.report_type, "created_at": r.created_at.isoformat(),
            "parameters": r.parameters, "content": r.content}


@router.get("/{rid}/pdf")
def export_pdf(rid: str, auth: AuthContext = Depends(require("reports.export")), db: Session = Depends(get_db)) -> Response:
    r = _get(db, rid, auth)
    pdf = render_report_pdf(r.content)
    audit(db, "report_exported", actor_id=auth.user.id, org_id=auth.org_id, target_type="report", target_id=r.id,
          severity="info", details={"format": "pdf"})
    db.commit()
    name = "".join(c for c in r.title if c.isalnum() or c in " -_")[:80].strip().replace(" ", "-") or "report"
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})


@router.delete("/{rid}")
def delete_report(rid: str, auth: AuthContext = Depends(require("reports.generate")), db: Session = Depends(get_db)) -> dict:
    r = _get(db, rid, auth)
    if r.created_by != auth.user.id and auth.role_key != "org_admin":
        raise HTTPException(403, "Only the author or an administrator can delete this report")
    audit(db, "report_deleted", actor_id=auth.user.id, org_id=auth.org_id, target_type="report", target_id=r.id,
          severity="warning")
    db.delete(r)
    db.commit()
    return {"message": "Report deleted"}
