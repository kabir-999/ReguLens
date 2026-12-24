"""Make manual downloads cheap where automated download is not permitted.

* RBI alerts: RBI's RSS feed and notification pages are readable by automated clients, but its PDF
  host answers them with a bot challenge, which ReguLens does not bypass. So the worker reads the
  feed, records each new circular with its official PDF link, and the chat UI lists them. The user
  opens the link in their own browser (a normal, permitted download).
* Watch folder: any PDF saved under ``WATCH_FOLDER/<RBI|SEBI|IRDAI>/`` is validated and queued for
  ingestion into the shared corpus, then moved to ``imported/`` (or ``rejected/`` with a reason).
  A saved RBI PDF whose file name matches an alert inherits the alert's title, date and source page.
"""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.ingestion.sources import discover, resolve_pdf
from app.models import IngestionJob, RegulatoryAuthority, RegulatoryDocument
from app.security.ssrf import SafeFetcher
from app.security.uploads import UploadRejectedError, store_file, validate_pdf_upload
from app.workers import queue

log = get_logger(__name__)

ALERT = "rbi_alert"
AWAITING = "awaiting_upload"
AUTHORITY_DIRS = ("RBI", "SEBI", "IRDAI")


def refresh_rbi_alerts(db: Session, fetcher: SafeFetcher, limit: int = 20) -> dict:
    """Record new RBI circulars (title, date, official PDF link) that are not yet in the corpus."""
    rbi = db.scalar(select(RegulatoryAuthority).where(RegulatoryAuthority.code == "RBI"))
    added = known = 0
    for d in discover("RBI", fetcher, limit=limit):
        seen = db.scalar(select(IngestionJob.id).where(
            IngestionJob.job_type == ALERT, IngestionJob.source_url == d.page_url).limit(1))
        have = db.scalar(select(RegulatoryDocument.id).where(
            RegulatoryDocument.source_url == d.page_url).limit(1))
        if seen or have:
            known += 1
            continue
        try:
            pdf_url = resolve_pdf(d, fetcher)  # reads the notification page, never the challenged PDF host
        except Exception:  # the page link is still useful without the PDF link
            pdf_url = None
        job = queue.enqueue(db, ALERT, authority_id=rbi.id, source_url=d.page_url, payload={
            "title": d.title, "published": d.published, "document_type": d.document_type, "pdf_url": pdf_url})
        job.status = AWAITING  # never picked up by the job runner
        added += 1
    rbi.last_synced_at = datetime.now(UTC)
    return {"new_alerts": added, "already_known": known}


def pending_alerts(db: Session, limit: int = 50) -> list[dict]:
    jobs = db.scalars(select(IngestionJob).where(
        IngestionJob.job_type == ALERT, IngestionJob.status == AWAITING)
        .order_by(IngestionJob.created_at.desc()).limit(limit)).all()
    out = []
    for j in jobs:
        if db.scalar(select(RegulatoryDocument.id).where(RegulatoryDocument.source_url == j.source_url).limit(1)):
            j.status = "succeeded"  # it reached the corpus some other way
            continue
        out.append({"id": str(j.id), "title": j.payload.get("title"), "published": j.payload.get("published"),
                    "page_url": j.source_url, "pdf_url": j.payload.get("pdf_url"),
                    "file_name": _pdf_name(j.payload.get("pdf_url"))})
    return out


def _pdf_name(url: str | None) -> str | None:
    return url.rsplit("/", 1)[-1] if url else None


def _normalise(name: str) -> str:
    """'NT349E…PDF', 'nt349e….pdf' and Chrome's 'NT349E… (1).PDF' all compare equal."""
    return re.sub(r"\s*\(\d+\)(?=\.pdf$)", "", name.strip().lower())


def ensure_watch_dirs() -> Path | None:
    root = get_settings().watch_folder
    if root is None:
        return None
    root = root.expanduser()
    for a in AUTHORITY_DIRS:
        (root / a).mkdir(parents=True, exist_ok=True)
    return root


def scan_watch_folder(db: Session) -> list[str]:
    """Queue every settled PDF in the watch folder for ingestion. Returns the queued file names."""
    root = ensure_watch_dirs()
    if root is None:
        return []
    queued = []
    for code in AUTHORITY_DIRS:
        folder = root / code
        authority = db.scalar(select(RegulatoryAuthority).where(RegulatoryAuthority.code == code))
        for f in sorted(folder.iterdir()):
            if not f.is_file() or f.suffix.lower() != ".pdf" or time.time() - f.stat().st_mtime < 3:
                continue  # not a PDF, or still being written
            try:
                vf = validate_pdf_upload(f.read_bytes(), f.name)
            except UploadRejectedError as e:
                _move(f, folder / "rejected")
                (folder / "rejected" / f"{f.name}.reason.txt").write_text(str(e))
                log.warning("watch_folder_rejected", file=f.name, reason=str(e)[:200])
                continue
            hints: dict = {}
            alert = _matching_alert(db, f.name) if code == "RBI" else None
            if alert is not None:
                hints = {"title": alert.payload.get("title"), "publication_date": alert.payload.get("published"),
                         "document_type": alert.payload.get("document_type"), "source_url": alert.source_url}
                alert.status = "succeeded"
            path = store_file(vf.content, "documents", ".pdf")
            queue.enqueue(db, "ingest_upload", authority_id=authority.id, org_id=None, payload={
                "storage_path": path, "filename": vf.safe_name, "sha256": vf.sha256, "security_flags": vf.flags,
                "watch_folder": True, **hints})
            _move(f, folder / "imported")
            queued.append(f"{code}/{f.name}")
    return queued


def _matching_alert(db: Session, file_name: str) -> IngestionJob | None:
    want = _normalise(file_name)
    for j in db.scalars(select(IngestionJob).where(
            IngestionJob.job_type == ALERT, IngestionJob.status == AWAITING)).all():
        name = _pdf_name(j.payload.get("pdf_url"))
        if name and _normalise(name) == want:
            return j
    return None


def _move(f: Path, dest: Path) -> None:
    dest.mkdir(exist_ok=True)
    target = dest / f.name
    if target.exists():
        target = dest / f"{f.stem}-{int(time.time())}{f.suffix}"
    f.rename(target)
