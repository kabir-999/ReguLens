from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, parse_uuid, require
from app.core.cache import LRUCache
from app.core.config import get_settings
from app.core.db import get_db
from app.models import (
    DocumentChunk,
    DocumentRelationship,
    DocumentVersion,
    IngestionJob,
    RegulatoryAuthority,
    RegulatoryChange,
    RegulatoryDocument,
)
from app.models.regulatory import DOCUMENT_STATUSES, DOCUMENT_TYPES
from app.rag.retriever import HybridRetriever, RetrievalFilters
from app.repositories.preload import preload
from app.security.uploads import UploadRejectedError, resolve_storage_path, store_file, validate_pdf_upload
from app.services.audit import audit
from app.workers.queue import enqueue

router = APIRouter(prefix="/api/documents", tags=["documents"])


def visible(stmt, org_id: uuid.UUID | None):
    return stmt.where(or_(RegulatoryDocument.organization_id.is_(None), RegulatoryDocument.organization_id == org_id))


def get_visible_document(db: Session, doc_id: str, org_id: uuid.UUID | None) -> RegulatoryDocument:
    did = parse_uuid(doc_id, "document")
    doc = db.scalar(visible(select(RegulatoryDocument).where(RegulatoryDocument.id == did), org_id))
    if doc is None:
        raise HTTPException(404, "Document not found")
    return doc


def doc_summary(d: RegulatoryDocument, versions: int | None = None) -> dict:
    return {
        "id": str(d.id), "title": d.title, "document_number": d.document_number, "authority": d.authority.code,
        "authority_name": d.authority.name, "document_type": d.document_type, "status": d.status,
        "topics": d.topics, "publication_date": d.publication_date.isoformat() if d.publication_date else None,
        "effective_date": d.effective_date.isoformat() if d.effective_date else None,
        "source_url": d.source_url, "visibility": "organization" if d.organization_id else "public",
        "current_version_id": str(d.current_version_id) if d.current_version_id else None,
        "version_count": versions, "updated_at": d.updated_at.isoformat(),
    }


@router.get("")
def list_documents(
    auth: AuthContext = Depends(require("documents.read")), db: Session = Depends(get_db),
    q: str | None = Query(None, max_length=300), authority: list[str] = Query(default=[]),
    document_type: list[str] = Query(default=[]), status: list[str] = Query(default=[]),
    topic: str | None = Query(None, max_length=80), document_number: str | None = Query(None, max_length=200),
    published_from: date | None = None, published_to: date | None = None,
    effective_from: date | None = None, effective_to: date | None = None,
    visibility: Literal["all", "public", "organization"] = "all",
    sort: Literal["published_desc", "published_asc", "relevance", "updated_desc"] = "published_desc",
    page: int = Query(1, ge=1, le=10_000), page_size: int = Query(20, ge=1, le=100),
) -> dict:
    stmt = visible(select(RegulatoryDocument), auth.org_id).join(RegulatoryAuthority)
    if authority:
        stmt = stmt.where(RegulatoryAuthority.code.in_(authority))
    if document_type:
        stmt = stmt.where(RegulatoryDocument.document_type.in_([t for t in document_type if t in DOCUMENT_TYPES]))
    if status:
        stmt = stmt.where(RegulatoryDocument.status.in_([s for s in status if s in DOCUMENT_STATUSES]))
    if topic:
        stmt = stmt.where(RegulatoryDocument.topics.any(topic))
    if document_number:
        stmt = stmt.where(RegulatoryDocument.document_number.ilike(f"%{document_number.replace('%', '')}%"))
    if published_from:
        stmt = stmt.where(RegulatoryDocument.publication_date >= published_from)
    if published_to:
        stmt = stmt.where(RegulatoryDocument.publication_date <= published_to)
    if effective_from:
        stmt = stmt.where(RegulatoryDocument.effective_date >= effective_from)
    if effective_to:
        stmt = stmt.where(RegulatoryDocument.effective_date <= effective_to)
    if visibility == "public":
        stmt = stmt.where(RegulatoryDocument.organization_id.is_(None))
    elif visibility == "organization":
        stmt = stmt.where(RegulatoryDocument.organization_id == auth.org_id)
    rank = None
    if q:
        # Full-text search over titles/numbers and chunk text (websearch syntax, parameterised).
        tsq = func.websearch_to_tsquery("english", q)
        chunk_match = select(DocumentChunk.document_id).where(
            DocumentChunk.is_current.is_(True), DocumentChunk.search_vector.op("@@")(tsq))
        stmt = stmt.where(or_(RegulatoryDocument.search_vector.op("@@")(tsq),
                              RegulatoryDocument.id.in_(chunk_match),
                              RegulatoryDocument.document_number.ilike(f"%{q.replace('%', '')}%")))
        rank = func.ts_rank_cd(RegulatoryDocument.search_vector, tsq)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    if sort == "relevance" and rank is not None:
        stmt = stmt.order_by(rank.desc(), RegulatoryDocument.publication_date.desc().nullslast())
    elif sort == "published_asc":
        stmt = stmt.order_by(RegulatoryDocument.publication_date.asc().nullslast())
    elif sort == "updated_desc":
        stmt = stmt.order_by(RegulatoryDocument.updated_at.desc())
    else:
        stmt = stmt.order_by(RegulatoryDocument.publication_date.desc().nullslast(), RegulatoryDocument.created_at.desc())
    docs = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    counts = dict(db.execute(select(DocumentVersion.document_id, func.count()).where(
        DocumentVersion.document_id.in_([d.id for d in docs])).group_by(DocumentVersion.document_id)).all()) if docs else {}
    return {"items": [doc_summary(d, counts.get(d.id, 0)) for d in docs], "total": total, "page": page,
            "page_size": page_size}


@router.get("/facets")
def facets(auth: AuthContext = Depends(require("documents.read")), db: Session = Depends(get_db)) -> dict:
    base = visible(select(RegulatoryDocument), auth.org_id).subquery()
    topics = db.execute(select(func.unnest(base.c.topics).label("t"), func.count()).group_by("t")
                        .order_by(func.count().desc()).limit(30)).all()
    types = db.execute(select(base.c.document_type, func.count()).group_by(base.c.document_type)).all()
    auths = db.execute(select(RegulatoryAuthority.code, RegulatoryAuthority.name, func.count(base.c.id))
                       .outerjoin(base, base.c.authority_id == RegulatoryAuthority.id)
                       .group_by(RegulatoryAuthority.code, RegulatoryAuthority.name)).all()
    return {"topics": [{"value": t, "count": c} for t, c in topics],
            "document_types": [{"value": t, "count": c} for t, c in types],
            "authorities": [{"value": code, "name": name, "count": c} for code, name, c in auths],
            "statuses": list(DOCUMENT_STATUSES)}


class SemanticSearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    authorities: list[str] = Field(default_factory=list, max_length=5)
    document_types: list[str] = Field(default_factory=list, max_length=8)
    limit: int = Field(10, ge=1, le=30)


@router.post("/semantic-search")
def semantic_search(body: SemanticSearchIn, auth: AuthContext = Depends(require("documents.read")),
                    db: Session = Depends(get_db)) -> dict:
    res = HybridRetriever(db).retrieve(body.query, auth.org_id, RetrievalFilters(
        authorities=body.authorities or None, doc_types=body.document_types or None), final_k=body.limit,
        use_graph=False)
    return {"results": [e.citation() for e in res.evidence], "timings_ms": res.timings_ms, "stages": res.stages,
            "reranker": res.reranker, "embedder": res.embedder, "warnings": res.warnings,
            "intent": res.query.intent}


@router.get("/{doc_id}")
def get_document(doc_id: str, auth: AuthContext = Depends(require("documents.read")),
                 db: Session = Depends(get_db)) -> dict:
    d = get_visible_document(db, doc_id, auth.org_id)
    versions = db.scalars(select(DocumentVersion).where(DocumentVersion.document_id == d.id)
                          .order_by(DocumentVersion.version_number.desc())).all()
    rels_out = db.scalars(select(DocumentRelationship).where(DocumentRelationship.source_document_id == d.id)).all()
    rels_in = db.scalars(select(DocumentRelationship).where(DocumentRelationship.target_document_id == d.id)).all()
    preload(db, RegulatoryDocument, [r.target_document_id for r in rels_out] + [r.source_document_id for r in rels_in])

    def rel_view(r: DocumentRelationship, outgoing: bool) -> dict | None:
        other_id = r.target_document_id if outgoing else r.source_document_id
        other = db.get(RegulatoryDocument, other_id) if other_id else None
        if other is not None and other.organization_id not in (None, auth.org_id):
            return None
        return {"id": str(r.id), "relation": r.relation_type, "direction": "outgoing" if outgoing else "incoming",
                "confidence": r.confidence, "evidence": r.evidence_text, "page": r.evidence_page,
                "reference": r.target_reference,
                "document": {"id": str(other.id), "title": other.title, "document_number": other.document_number,
                             "status": other.status} if other else None}

    cur = next((v for v in versions if v.id == d.current_version_id), None)
    return {
        **doc_summary(d, len(versions)),
        "effective_date_evidence": d.effective_date_evidence,
        "metadata": cur.extracted_metadata if cur else {},
        "versions": [{"id": str(v.id), "version_number": v.version_number, "status": v.status,
                      "content_hash": v.content_hash, "file_size": v.file_size, "page_count": v.page_count,
                      "extraction_method": v.extraction_method, "security_flags": v.security_flags,
                      "created_at": v.created_at.isoformat(), "indexed_at": v.indexed_at.isoformat() if v.indexed_at else None,
                      "graph_synced": v.graph_synced_at is not None, "source_url": v.source_url,
                      "is_current": v.id == d.current_version_id, "error": v.error} for v in versions],
        "relationships": [x for x in [*(rel_view(r, True) for r in rels_out), *(rel_view(r, False) for r in rels_in)] if x],
        "change_count": db.scalar(select(func.count()).select_from(RegulatoryChange).where(
            RegulatoryChange.document_id == d.id)),
    }


@router.get("/{doc_id}/versions/{version_id}/chunks")
def version_chunks(doc_id: str, version_id: str, auth: AuthContext = Depends(require("documents.read")),
                   db: Session = Depends(get_db), page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                   highlight: str | None = Query(None, max_length=60)) -> dict:
    d = get_visible_document(db, doc_id, auth.org_id)
    vid = parse_uuid(version_id, "version")
    stmt = select(DocumentChunk).where(DocumentChunk.version_id == vid, DocumentChunk.document_id == d.id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    chunks = db.scalars(stmt.order_by(DocumentChunk.chunk_index).offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [{"id": str(c.id), "index": c.chunk_index, "clause_ref": c.clause_ref, "section_ref": c.section_ref,
                       "heading": c.heading, "text": c.text, "page_start": c.page_start, "page_end": c.page_end,
                       "is_table": c.is_table, "injection_flag": c.injection_score >= 0.5,
                       "highlight": str(c.id) == highlight} for c in chunks],
            "total": total, "page": page, "page_size": page_size}


@router.get("/{doc_id}/chunks/{chunk_id}/locate")
def locate_chunk(doc_id: str, chunk_id: str, auth: AuthContext = Depends(require("documents.read")),
                 db: Session = Depends(get_db)) -> dict:
    """Find the page of a chunk within its version listing (used to open citations in place)."""
    d = get_visible_document(db, doc_id, auth.org_id)
    ch = db.get(DocumentChunk, parse_uuid(chunk_id, "chunk"))
    if ch is None or ch.document_id != d.id:
        raise HTTPException(404, "Passage not found")
    return {"version_id": str(ch.version_id), "chunk_index": ch.chunk_index, "page": ch.chunk_index // 50 + 1}


@router.get("/{doc_id}/versions/{version_id}/download")
def download(doc_id: str, version_id: str, auth: AuthContext = Depends(require("documents.read")),
             db: Session = Depends(get_db)) -> FileResponse:
    d = get_visible_document(db, doc_id, auth.org_id)
    v = db.get(DocumentVersion, parse_uuid(version_id, "version"))
    if v is None or v.document_id != d.id:
        raise HTTPException(404, "Version not found")
    path = resolve_storage_path(v.storage_path)
    if not path.is_file():
        raise HTTPException(404, "Original file is not available")
    audit(db, "document_downloaded", actor_id=auth.user.id, org_id=auth.org_id, target_type="document_version",
          target_id=v.id, ip=auth.ip)
    db.commit()
    safe = (d.document_number or d.title[:60]).replace("/", "-")
    safe = "".join(ch for ch in safe if ch.isalnum() or ch in " .-_()")[:80] or "document"
    return FileResponse(path, media_type="application/pdf", filename=f"{safe}-v{v.version_number}.pdf",
                        headers={"Content-Security-Policy": "default-src 'none'; sandbox",
                                 "X-Content-Type-Options": "nosniff"})


_PAGE_COUNTS = LRUCache(max_items=2048)
_PAGE_PNGS = LRUCache(max_items=400, max_bytes=128 * 1024 * 1024)
# The URL names an immutable version, so the browser may keep it; "private" keeps it out of shared caches.
_PNG_HEADERS = {"Cache-Control": "private, max-age=86400, immutable", "X-Content-Type-Options": "nosniff"}


def _visible_version(db: Session, doc_id: str, version_id: str, org_id) -> tuple[RegulatoryDocument, DocumentVersion]:
    d = get_visible_document(db, doc_id, org_id)
    v = db.get(DocumentVersion, parse_uuid(version_id, "version"))
    if v is None or v.document_id != d.id:
        raise HTTPException(404, "Version not found")
    return d, v


@router.get("/{doc_id}/versions/{version_id}/viewer")
def viewer_info(doc_id: str, version_id: str, auth: AuthContext = Depends(require("documents.read")),
                db: Session = Depends(get_db)) -> dict:
    """What the in-app document viewer needs: page count and labels."""
    import fitz

    d, v = _visible_version(db, doc_id, version_id, auth.org_id)
    path = resolve_storage_path(v.storage_path)
    if not path.is_file():
        raise HTTPException(404, "Original file is not available")
    pages = _PAGE_COUNTS.get(v.id)
    if pages is None:
        with fitz.open(path) as pdf:
            pages = pdf.page_count
        _PAGE_COUNTS.set(v.id, pages)
    return {"title": d.title, "authority": d.authority.code, "page_count": pages,
            "source_url": d.source_url, "version_number": v.version_number,
            "download_url": f"/api/documents/{d.id}/versions/{v.id}/download"}


def _norm_word(w: str) -> str:
    return "".join(ch for ch in w.lower() if ch.isalnum())


def _highlight_rects(page, text: str, n: int = 5) -> list:
    """Rectangles covering the cited passage: page words that sit inside any run of n words shared
    with the chunk, merged per line (PDF line breaks and hyphenation defeat plain phrase search)."""
    import fitz

    cw = [x for x in (_norm_word(w) for w in text.split()) if x]
    grams = {tuple(cw[i:i + n]) for i in range(len(cw) - n + 1)}
    words = [w for w in page.get_text("words") if _norm_word(w[4])]
    norm = [_norm_word(w[4]) for w in words]
    hit = [False] * len(words)
    for i in range(len(words) - n + 1):
        if tuple(norm[i:i + n]) in grams:
            for j in range(i, i + n):
                hit[j] = True
    lines: dict[tuple[int, int], fitz.Rect] = {}
    for w, h in zip(words, hit, strict=True):
        if h:
            key = (w[5], w[6])  # block, line
            r = fitz.Rect(w[:4])
            lines[key] = lines[key] | r if key in lines else r
    return list(lines.values())


@router.get("/{doc_id}/versions/{version_id}/pages/{page_no}.png")
def page_image(doc_id: str, version_id: str, page_no: int, chunk: str | None = Query(None, max_length=40),
               zoom: float = Query(1.6, ge=0.5, le=3.0), auth: AuthContext = Depends(require("documents.read")),
               db: Session = Depends(get_db)) -> Response:
    """Render one page as an image, highlighting the cited chunk if given. The PDF itself never runs
    in the browser, so its scripts or forms cannot execute."""
    import fitz

    _d, v = _visible_version(db, doc_id, version_id, auth.org_id)
    path = resolve_storage_path(v.storage_path)
    if not path.is_file():
        raise HTTPException(404, "Original file is not available")
    if chunk:
        c = db.get(DocumentChunk, parse_uuid(chunk, "chunk"))
        if c is None or c.version_id != v.id:
            raise HTTPException(404, "Passage not found")
    # Access was checked above; a stored version's file never changes, so its renders can be reused.
    key = (v.id, page_no, chunk or "", round(zoom, 2))
    png = _PAGE_PNGS.get(key)
    if png is not None:
        return Response(png, media_type="image/png", headers=_PNG_HEADERS)
    with fitz.open(path) as pdf:
        if not 1 <= page_no <= pdf.page_count:
            raise HTTPException(404, "Page not found")
        page = pdf[page_no - 1]
        if chunk:
            for r in _highlight_rects(page, c.text):
                annot = page.add_highlight_annot(r)
                annot.set_colors(stroke=(1.0, 0.85, 0.2))
                annot.update(opacity=0.45)
        png = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), annots=True).tobytes("png")
    _PAGE_PNGS.set(key, png)
    return Response(png, media_type="image/png", headers=_PNG_HEADERS)


@router.post("/upload", status_code=202)
async def upload(
    file: UploadFile = File(...),
    authority: str = Form(..., pattern="^(RBI|SEBI|IRDAI)$"),
    visibility: Literal["organization", "public"] = Form("organization"),
    title: str | None = Form(None, max_length=500),
    document_number: str | None = Form(None, max_length=200),
    document_type: str | None = Form(None, max_length=32),
    publication_date: date | None = Form(None),
    source_url: str | None = Form(None, max_length=2000),
    target_document_id: str | None = Form(None),
    auth: AuthContext = Depends(require("documents.upload")),
    db: Session = Depends(get_db),
) -> dict:
    if visibility == "public" and not auth.can("documents.manage_global"):
        raise HTTPException(403, "Only platform administrators can add documents to the shared public corpus")
    if document_type and document_type not in DOCUMENT_TYPES:
        raise HTTPException(422, "Invalid document type")
    if source_url and not source_url.startswith("https://"):
        raise HTTPException(422, "Source URL must be an https URL")
    content = await file.read(get_settings().max_upload_bytes + 1)
    try:
        vf = validate_pdf_upload(content, file.filename)
    except UploadRejectedError as e:
        audit(db, "upload_rejected", actor_id=auth.user.id, org_id=auth.org_id, severity="warning", ip=auth.ip,
              details={"reason": str(e)[:200], "filename": (file.filename or "")[:100]})
        db.commit()
        raise HTTPException(422, str(e)) from None
    org_scope = None if visibility == "public" else auth.require_org
    if target_document_id:
        target = get_visible_document(db, target_document_id, auth.org_id)
        if target.organization_id != org_scope:
            raise HTTPException(403, "You cannot add versions to this document")
    auth_row = db.scalar(select(RegulatoryAuthority).where(RegulatoryAuthority.code == authority))
    path = store_file(vf.content, "documents", ".pdf")
    job = enqueue(db, "ingest_upload", authority_id=auth_row.id, org_id=org_scope, created_by=auth.user.id, payload={
        "storage_path": path, "filename": vf.safe_name, "title": title, "document_number": document_number,
        "document_type": document_type, "publication_date": publication_date.isoformat() if publication_date else None,
        "source_url": source_url, "target_document_id": target_document_id, "sha256": vf.sha256,
        "security_flags": vf.flags})
    audit(db, "document_uploaded", actor_id=auth.user.id, org_id=auth.org_id, target_type="ingestion_job",
          target_id=job.id, ip=auth.ip, details={"filename": vf.safe_name, "size": len(vf.content),
                                                 "visibility": visibility, "sha256": vf.sha256})
    db.commit()
    return {"job_id": str(job.id), "status": job.status, "message": "Upload accepted and queued for ingestion"}


@router.get("/jobs/{job_id}")
def upload_job(job_id: str, auth: AuthContext = Depends(require("documents.read")), db: Session = Depends(get_db)) -> dict:
    job = db.get(IngestionJob, parse_uuid(job_id, "job"))
    if job is None or (job.organization_id not in (None, auth.org_id)) or \
            (job.organization_id is None and job.created_by != auth.user.id and not auth.can("ingestion.view")):
        raise HTTPException(404, "Job not found")
    return {"id": str(job.id), "status": job.status, "attempts": job.attempts, "error": job.last_error,
            "document_id": str(job.document_id) if job.document_id else None, "result": job.result}
