from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, parse_uuid, require
from app.core.db import get_db
from app.ingestion.sources import SOURCES
from app.models import DocumentVersion, IngestionJob, RegulatoryAuthority
from app.services.audit import audit
from app.workers.queue import enqueue

router = APIRouter(prefix="/api/ingestion", tags=["ingestion"])


def _scope(stmt, auth: AuthContext):
    if auth.can("admin.system"):
        return stmt
    return stmt.where(IngestionJob.organization_id == auth.org_id)


@router.get("/overview")
def overview(auth: AuthContext = Depends(require("ingestion.view")), db: Session = Depends(get_db)) -> dict:
    base = _scope(select(IngestionJob), auth).subquery()
    counts = dict(db.execute(select(base.c.status, func.count()).group_by(base.c.status)).all())
    since = datetime.now(UTC) - timedelta(days=7)
    recent = dict(db.execute(select(base.c.status, func.count()).where(base.c.created_at >= since)
                             .group_by(base.c.status)).all())
    finished = sum(recent.get(s, 0) for s in ("succeeded", "failed", "duplicate"))
    auths = db.scalars(select(RegulatoryAuthority).order_by(RegulatoryAuthority.code)).all()
    extraction_errors = db.scalar(select(func.count()).select_from(DocumentVersion).where(DocumentVersion.status == "failed"))
    ocr_versions = db.scalar(select(func.count()).select_from(DocumentVersion).where(
        DocumentVersion.extraction_method.in_(["ocr", "mixed"])))
    return {
        "counts": counts, "last_7_days": recent,
        "success_rate_7d": round(recent.get("succeeded", 0) / finished, 3) if finished else None,
        "extraction_errors": extraction_errors, "ocr_documents": ocr_versions,
        "sources": [{"code": a.code, "name": a.name, "website": a.website,
                     "automated": SOURCES.get(a.code, {}).get("automated", False),
                     "reason": SOURCES.get(a.code, {}).get("reason"),
                     "last_synced_at": a.last_synced_at.isoformat() if a.last_synced_at else None} for a in auths],
        "can_run_discovery": auth.can("ingestion.run"),
    }


@router.get("/jobs")
def jobs(auth: AuthContext = Depends(require("ingestion.view")), db: Session = Depends(get_db),
         status: list[str] = Query(default=[]), job_type: str | None = None,
         page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)) -> dict:
    stmt = _scope(select(IngestionJob), auth)
    if status:
        stmt = stmt.where(IngestionJob.status.in_(status))
    if job_type:
        stmt = stmt.where(IngestionJob.job_type == job_type)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(IngestionJob.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [{"id": str(j.id), "job_type": j.job_type, "status": j.status, "source_url": j.source_url,
                       "title": j.payload.get("title") or j.payload.get("filename"), "attempts": j.attempts,
                       "max_attempts": j.max_attempts, "error": j.last_error, "result": j.result,
                       "document_id": str(j.document_id) if j.document_id else None,
                       "created_at": j.created_at.isoformat(),
                       "finished_at": j.finished_at.isoformat() if j.finished_at else None,
                       "scope": "organization" if j.organization_id else "public"} for j in rows],
            "total": total, "page": page, "page_size": page_size}


class DiscoverIn(BaseModel):
    authority: str = Field(pattern="^(RBI|SEBI|IRDAI)$")
    limit: int = Field(10, ge=1, le=50)


@router.post("/discover", status_code=202)
def run_discovery(body: DiscoverIn, auth: AuthContext = Depends(require("ingestion.run")),
                  db: Session = Depends(get_db)) -> dict:
    cfg = SOURCES.get(body.authority, {})
    if not cfg.get("automated"):
        raise HTTPException(409, cfg.get("reason") or "Automated discovery is not available for this authority")
    a = db.scalar(select(RegulatoryAuthority).where(RegulatoryAuthority.code == body.authority))
    running = db.scalar(select(IngestionJob.id).where(IngestionJob.job_type == "discover",
                                                      IngestionJob.authority_id == a.id,
                                                      IngestionJob.status.in_(["queued", "running"])).limit(1))
    if running:
        raise HTTPException(409, "A discovery job for this authority is already in progress")
    job = enqueue(db, "discover", authority_id=a.id, payload={"limit": body.limit}, created_by=auth.user.id)
    audit(db, "discovery_started", actor_id=auth.user.id, target_type="ingestion_job", target_id=job.id,
          details={"authority": body.authority})
    db.commit()
    return {"job_id": str(job.id)}


@router.post("/jobs/{job_id}/retry", status_code=202)
def retry(job_id: str, auth: AuthContext = Depends(require("ingestion.view")), db: Session = Depends(get_db)) -> dict:
    job = db.scalar(_scope(select(IngestionJob).where(IngestionJob.id == parse_uuid(job_id, "job")), auth))
    if job is None:
        raise HTTPException(404, "Job not found")
    if job.organization_id is None and not auth.can("ingestion.run"):
        raise HTTPException(403, "Only platform administrators can retry public ingestion jobs")
    if job.status != "failed":
        raise HTTPException(409, "Only failed jobs can be retried")
    job.status, job.attempts, job.run_after, job.last_error = "queued", 0, datetime.now(UTC), None
    audit(db, "ingestion_retry", actor_id=auth.user.id, org_id=auth.org_id, target_type="ingestion_job", target_id=job.id)
    db.commit()
    return {"message": "Job re-queued"}


@router.post("/graph/rebuild", status_code=202)
def graph_rebuild(auth: AuthContext = Depends(require("admin.system")), db: Session = Depends(get_db)) -> dict:
    pending = db.scalar(select(IngestionJob.id).where(IngestionJob.job_type == "graph_rebuild",
                                                      or_(IngestionJob.status == "queued",
                                                          IngestionJob.status == "running")).limit(1))
    if pending:
        raise HTTPException(409, "A graph rebuild is already queued")
    job = enqueue(db, "graph_rebuild", created_by=auth.user.id)
    audit(db, "graph_rebuild_requested", actor_id=auth.user.id, target_type="ingestion_job", target_id=job.id)
    db.commit()
    return {"job_id": str(job.id)}
