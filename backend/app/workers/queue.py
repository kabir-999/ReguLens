"""Durable PostgreSQL job queue (SELECT ... FOR UPDATE SKIP LOCKED).

Chosen over Celery+Redis to avoid an extra broker: jobs survive restarts, multiple workers
can run safely, failed jobs retry with exponential backoff, and stale locks from crashed
workers are reclaimed.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import IngestionJob


def _now() -> datetime:
    return datetime.now(UTC)


def enqueue(db: Session, job_type: str, *, authority_id: uuid.UUID | None = None, org_id: uuid.UUID | None = None,
            source_url: str | None = None, payload: dict | None = None, created_by: uuid.UUID | None = None,
            max_attempts: int = 3) -> IngestionJob:
    job = IngestionJob(job_type=job_type, authority_id=authority_id, organization_id=org_id, source_url=source_url,
                       payload=payload or {}, created_by=created_by, max_attempts=max_attempts)
    db.add(job)
    db.flush()
    return job


def claim(db: Session, worker_id: str) -> IngestionJob | None:
    job = db.scalar(
        select(IngestionJob)
        .where(IngestionJob.status == "queued", IngestionJob.run_after <= _now())
        .order_by(IngestionJob.created_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        return None
    job.status = "running"
    job.locked_at = _now()
    job.locked_by = worker_id
    job.started_at = job.started_at or _now()
    job.attempts += 1
    db.commit()
    return job


def complete(db: Session, job: IngestionJob, status: str = "succeeded", result: dict | None = None) -> None:
    job.status = status
    job.result = result or {}
    job.finished_at = _now()
    job.locked_at = None
    job.locked_by = None
    job.last_error = None if status != "failed" else job.last_error


def fail(db: Session, job: IngestionJob, error: str, retryable: bool = True) -> None:
    job.last_error = error[:2000]
    job.locked_at = None
    job.locked_by = None
    if retryable and job.attempts < job.max_attempts:
        job.status = "queued"
        job.run_after = _now() + timedelta(seconds=30 * (2 ** (job.attempts - 1)))
    else:
        job.status = "failed"
        job.finished_at = _now()


def reclaim_stale(db: Session) -> int:
    cutoff = _now() - timedelta(minutes=get_settings().worker_stale_lock_minutes)
    res = db.execute(
        update(IngestionJob)
        .where(IngestionJob.status == "running", IngestionJob.locked_at < cutoff)
        .values(status="queued", locked_at=None, locked_by=None, last_error="Reclaimed after worker timeout")
    )
    return res.rowcount
