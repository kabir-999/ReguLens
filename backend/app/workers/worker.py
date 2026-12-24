"""Background worker: `python -m app.workers.worker`.

Processes discovery, URL ingestion, upload ingestion, re-indexing and graph rebuild jobs.
"""

from __future__ import annotations

import os
import signal
import socket
import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.logging import configure_logging, get_logger
from app.core.metrics import metrics
from app.graph.sync import rebuild_all
from app.ingestion.manual import ensure_watch_dirs, refresh_rbi_alerts, scan_watch_folder
from app.ingestion.pipeline import IngestionError, IngestionHints, ingest_pdf
from app.ingestion.sources import SourceDisabledError, discover, resolve_pdf
from app.models import DocumentVersion, IngestionJob, RegulatoryAuthority, RegulatoryDocument
from app.rag.warmup import warm_models
from app.security.ssrf import RobotsDisallowedError, SafeFetcher, UnsafeURLError
from app.security.uploads import UploadRejectedError, resolve_storage_path, sniff_mime
from app.workers import queue

log = get_logger("worker")
_running = True


_CHALLENGE_MARKERS = (b"/TSPD/", b"bobcmn", b"cf-challenge", b"challenge-platform", b"captcha")


def _is_bot_challenge(body: bytes) -> bool:
    head = body[:20000].lower()
    return head.lstrip().startswith((b"<!doctype html", b"<html")) and any(m.lower() in head for m in _CHALLENGE_MARKERS)


def _jsonable(d: dict) -> dict:
    return {k: str(v) if isinstance(v, uuid.UUID) else v for k, v in d.items()}


def _stop(*_args) -> None:
    global _running
    _running = False


def process(db, job: IngestionJob, fetcher: SafeFetcher) -> None:
    started = time.perf_counter()
    try:
        if job.job_type == "discover":
            authority = db.get(RegulatoryAuthority, job.authority_id)
            found = discover(authority.code, fetcher, limit=int(job.payload.get("limit", 15)))
            queued = skipped = 0
            for d in found:
                exists = db.scalar(select(RegulatoryDocument.id).where(
                    RegulatoryDocument.source_url == d.page_url).limit(1))
                pending = db.scalar(select(IngestionJob.id).where(
                    IngestionJob.source_url == d.page_url,
                    IngestionJob.status.in_(["queued", "running", "succeeded", "duplicate"])).limit(1))
                if exists or pending:
                    skipped += 1
                    continue
                queue.enqueue(db, "ingest_url", authority_id=authority.id, source_url=d.page_url,
                              payload={"title": d.title, "published": d.published, "document_type": d.document_type},
                              created_by=job.created_by)
                queued += 1
            authority.last_synced_at = datetime.now(UTC)
            queue.complete(db, job, result={"discovered": len(found), "queued": queued, "skipped": skipped})

        elif job.job_type == "ingest_url":
            authority = db.get(RegulatoryAuthority, job.authority_id)
            from app.ingestion.sources import DiscoveredDocument

            doc = DiscoveredDocument(authority.code, job.payload.get("title", ""), job.source_url, None,
                                     job.payload.get("published"), job.payload.get("document_type"))
            pdf_url = job.payload.get("pdf_url") or resolve_pdf(doc, fetcher)
            if not pdf_url:
                queue.fail(db, job, "No official PDF link found on the source page", retryable=False)
                return
            res = fetcher.get(pdf_url)
            if res.status_code == 200 and sniff_mime(res.content) != "application/pdf" and _is_bot_challenge(res.content):
                # The regulator's site placed an interactive bot check in front of the file. That is an
                # access control: we do not attempt to bypass it. An administrator can upload the PDF instead.
                queue.fail(db, job, "The source site served a browser verification page instead of the PDF; "
                                    "automated download is not permitted. Download it manually and use Upload.",
                           retryable=False)
                return
            if res.status_code != 200 or sniff_mime(res.content) != "application/pdf":
                queue.fail(db, job, f"Source did not return a PDF (HTTP {res.status_code})",
                           retryable=res.status_code >= 500)
                return
            outcome = ingest_pdf(db, res.content, authority.code, None, job.source_url, IngestionHints(
                title=job.payload.get("title") or None, document_type=job.payload.get("document_type"),
                publication_date=job.payload.get("published")), job_id=job.id)
            job.document_id, job.version_id = outcome.document_id, outcome.version_id
            queue.complete(db, job, "duplicate" if outcome.status == "duplicate" else "succeeded",
                           result={**_jsonable(outcome.__dict__), "pdf_url": pdf_url})

        elif job.job_type == "ingest_upload":
            authority = db.get(RegulatoryAuthority, job.authority_id)
            path = resolve_storage_path(job.payload["storage_path"])
            content = path.read_bytes()
            target = job.payload.get("target_document_id")
            outcome = ingest_pdf(db, content, authority.code, job.organization_id, job.payload.get("source_url"),
                                 IngestionHints(title=job.payload.get("title") or None,
                                                document_number=job.payload.get("document_number") or None,
                                                document_type=job.payload.get("document_type") or None,
                                                publication_date=job.payload.get("publication_date") or None,
                                                target_document_id=uuid.UUID(target) if target else None,
                                                original_filename=job.payload.get("filename"),
                                                storage_path=job.payload["storage_path"]), job_id=job.id)
            job.document_id, job.version_id = outcome.document_id, outcome.version_id
            queue.complete(db, job, "duplicate" if outcome.status == "duplicate" else "succeeded",
                           result=_jsonable(outcome.__dict__))

        elif job.job_type == "rbi_alerts":
            queue.complete(db, job, result=refresh_rbi_alerts(db, fetcher, int(job.payload.get("limit", 20))))

        elif job.job_type == "graph_rebuild":
            queue.complete(db, job, result=rebuild_all(db))

        elif job.job_type == "reindex":
            v = db.get(DocumentVersion, uuid.UUID(job.payload["version_id"]))
            from app.workers.reindex import reindex_version

            queue.complete(db, job, result=reindex_version(db, v))
        else:
            queue.fail(db, job, f"Unknown job type {job.job_type}", retryable=False)
            return
        metrics.inc("jobs_total", {"type": job.job_type, "result": job.status})
    except (UnsafeURLError, RobotsDisallowedError, SourceDisabledError, UploadRejectedError) as exc:
        db.rollback()
        job = db.get(IngestionJob, job.id)
        queue.fail(db, job, f"{type(exc).__name__}: {exc}", retryable=False)
        metrics.inc("jobs_total", {"type": job.job_type, "result": "failed"})
    except IngestionError as exc:
        db.rollback()
        job = db.get(IngestionJob, job.id)
        queue.fail(db, job, f"Extraction error: {exc}", retryable=False)
        metrics.inc("jobs_total", {"type": job.job_type, "result": "failed"})
    except Exception as exc:
        db.rollback()
        job = db.get(IngestionJob, job.id)
        log.exception("job_failed", job_id=str(job.id), job_type=job.job_type)
        queue.fail(db, job, f"{type(exc).__name__}: {str(exc)[:500]}", retryable=True)
        metrics.inc("jobs_total", {"type": job.job_type, "result": "error"})
    finally:
        db.commit()
        metrics.observe("job_duration_seconds", time.perf_counter() - started, {"type": job.job_type})


def run_once(worker_id: str | None = None, fetcher: SafeFetcher | None = None) -> bool:
    """Process at most one job. Returns True if a job was processed."""
    worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}"
    db = get_sessionmaker()()
    own_fetcher = fetcher is None
    fetcher = fetcher or SafeFetcher()
    try:
        job = queue.claim(db, worker_id)
        if job is None:
            return False
        log.info("job_started", job_id=str(job.id), job_type=job.job_type, attempt=job.attempts)
        process(db, job, fetcher)
        log.info("job_finished", job_id=str(job.id), status=job.status)
        return True
    finally:
        if own_fetcher:
            fetcher.close()
        db.close()


def schedule_auto_sync(db) -> list[str]:
    """Queue a discovery job for each auto-sync regulator whose last sync is older than the interval."""
    from app.ingestion.sources import SOURCES

    s = get_settings()
    if s.auto_sync_hours <= 0:
        return []
    due = datetime.now(UTC) - timedelta(hours=s.auto_sync_hours)
    queued = []
    for code in s.auto_sync_authorities:
        if not SOURCES.get(code, {}).get("automated"):
            continue
        a = db.scalar(select(RegulatoryAuthority).where(RegulatoryAuthority.code == code))
        if a is None or (a.last_synced_at is not None and a.last_synced_at > due):
            continue
        pending = db.scalar(select(IngestionJob.id).where(
            IngestionJob.job_type == "discover", IngestionJob.authority_id == a.id,
            IngestionJob.status.in_(["queued", "running"])).limit(1))
        if pending:
            continue
        queue.enqueue(db, "discover", authority_id=a.id, payload={"limit": s.auto_sync_limit, "auto": True})
        a.last_synced_at = datetime.now(UTC)  # marks the attempt, so a failing source is not retried every minute
        queued.append(code)
    if s.rbi_alerts and "RBI" not in s.auto_sync_authorities:
        rbi = db.scalar(select(RegulatoryAuthority).where(RegulatoryAuthority.code == "RBI"))
        pending = db.scalar(select(IngestionJob.id).where(
            IngestionJob.job_type == "rbi_alerts", IngestionJob.status.in_(["queued", "running"])).limit(1))
        if rbi is not None and not pending and (rbi.last_synced_at is None or rbi.last_synced_at <= due):
            queue.enqueue(db, "rbi_alerts", authority_id=rbi.id, payload={"limit": s.auto_sync_limit})
            rbi.last_synced_at = datetime.now(UTC)
            queued.append("RBI alerts")
    return queued


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    fetcher = SafeFetcher()
    log.info("worker_started", worker_id=worker_id)
    if settings.environment != "test":
        warm_models(include_reranker=False)  # ingestion needs only the embedder
    last_reclaim = last_scan = 0.0
    folder = ensure_watch_dirs()
    if folder:
        log.info("watch_folder_enabled", path=str(folder))
    while _running:
        if folder and time.monotonic() - last_scan > 10:
            db = get_sessionmaker()()
            try:
                found = scan_watch_folder(db)
                db.commit()
                if found:
                    log.info("watch_folder_queued", files=found)
            except Exception:
                db.rollback()
                log.exception("watch_folder_error")
            finally:
                db.close()
            last_scan = time.monotonic()
        if time.monotonic() - last_reclaim > 60:
            db = get_sessionmaker()()
            try:
                n = queue.reclaim_stale(db)
                synced = schedule_auto_sync(db)
                db.commit()
                if n:
                    log.warning("reclaimed_stale_jobs", count=n)
                if synced:
                    log.info("auto_sync_queued", authorities=synced)
            except Exception:
                db.rollback()
                log.exception("auto_sync_error")
            finally:
                db.close()
            last_reclaim = time.monotonic()
        try:
            worked = run_once(worker_id, fetcher)
        except Exception:
            log.exception("worker_loop_error")
            worked = False
        if not worked:
            time.sleep(settings.worker_poll_seconds)
    fetcher.close()
    log.info("worker_stopped")


if __name__ == "__main__":
    main()
