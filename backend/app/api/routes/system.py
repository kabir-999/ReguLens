"""Health, readiness, metrics and platform administration endpoints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.agents.llm import get_llm
from app.api.deps import AuthContext, require
from app.core.config import get_settings
from app.core.db import get_db
from app.core.metrics import metrics
from app.graph.age import AGEGraph
from app.models import AgentRun, IngestionJob
from app.rag.vector_store import get_vector_store

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health() -> dict:
    """Liveness: the process is up. No dependency checks, no internal details."""
    return {"status": "ok"}


@router.get("/health/ready")
def ready(db: Session = Depends(get_db)) -> JSONResponse:
    """Readiness: required dependencies reachable. Optional components reported as degraded."""
    checks = {}
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "unavailable"
    checks["graph"] = "ok" if AGEGraph(db).available() else "degraded"
    checks["vector_store"] = "ok" if get_vector_store().healthy() else "degraded"
    status = 200 if checks["database"] == "ok" else 503
    return JSONResponse({"status": "ready" if status == 200 else "not_ready", "checks": checks}, status_code=status)


@router.get("/metrics", response_class=PlainTextResponse)
def prometheus(request: Request, auth: AuthContext = Depends(require("admin.system"))) -> str:
    return metrics.render()


@router.get("/admin/system")
def system_overview(auth: AuthContext = Depends(require("admin.system")), db: Session = Depends(get_db)) -> dict:
    s = get_settings()
    day = datetime.now(UTC) - timedelta(days=1)
    agent_rows = db.execute(select(AgentRun.agent, AgentRun.status, func.count(), func.avg(AgentRun.duration_ms),
                                   func.sum(AgentRun.prompt_tokens), func.sum(AgentRun.completion_tokens))
                            .where(AgentRun.created_at >= day).group_by(AgentRun.agent, AgentRun.status)).all()
    failed_jobs = db.scalar(select(func.count()).select_from(IngestionJob).where(IngestionJob.status == "failed"))
    try:
        vectors = get_vector_store().count()
    except Exception:
        vectors = None
    llm = get_llm()
    return {
        "environment": s.environment,
        "llm": {"provider": llm.name, "model": llm.model},
        "embedding": {"backend": s.embedding_backend, "model": s.embedding_model},
        "reranker": {"backend": s.reranker_backend, "model": s.reranker_model},
        "vector_count": vectors, "failed_jobs": failed_jobs,
        "agents_24h": [{"agent": a, "status": st, "runs": n, "avg_ms": round(float(avg or 0)),
                        "prompt_tokens": int(pt or 0), "completion_tokens": int(ct or 0)}
                       for a, st, n, avg, pt, ct in agent_rows],
        "metrics": metrics.snapshot(),
    }
