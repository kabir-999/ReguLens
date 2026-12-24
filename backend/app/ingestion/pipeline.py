"""Regulatory document ingestion pipeline.

Stages: hash/dedupe -> validate -> extract text+tables (OCR fallback) -> metadata -> version
detection -> clause-aware chunking -> injection scoring -> persist -> embed -> Qdrant upsert ->
relationship extraction + resolution -> graph projection -> change detection -> status.

Versions are append-only: a changed document creates a new document_versions row; the
previous version, its file and its chunks are preserved (chunks marked not current).
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.agents.change_detection import compare_versions, load_clauses
from app.core.logging import get_logger
from app.core.metrics import metrics
from app.graph.sync import sync_document
from app.ingestion.chunker import chunk_document
from app.ingestion.metadata import extract_metadata, normalise_ref
from app.ingestion.pdf import extract_pdf
from app.models import (
    DocumentChunk,
    DocumentRelationship,
    DocumentVersion,
    RegulatoryAuthority,
    RegulatoryChange,
    RegulatoryDocument,
)
from app.rag import bm25
from app.rag.embeddings import get_embedder
from app.rag.vector_store import PUBLIC, get_vector_store
from app.security.prompt_guard import injection_score
from app.security.uploads import inspect_pdf, store_file

log = get_logger("ingestion")


class IngestionError(Exception):
    pass


@dataclass
class IngestionOutcome:
    status: str  # indexed | duplicate
    document_id: uuid.UUID
    version_id: uuid.UUID
    version_number: int
    chunks: int = 0
    relationships: int = 0
    changes: int = 0
    graph_synced: bool = False
    message: str = ""


@dataclass
class IngestionHints:
    title: str | None = None
    document_number: str | None = None
    document_type: str | None = None
    publication_date: str | None = None
    target_document_id: uuid.UUID | None = None  # explicit "new version of" for uploads
    original_filename: str | None = None
    storage_path: str | None = None  # already-stored upload (avoid a second copy)


def _visible_scope(stmt, org_id: uuid.UUID | None):
    return stmt.where(RegulatoryDocument.organization_id.is_(None) if org_id is None
                      else RegulatoryDocument.organization_id == org_id)


def ingest_pdf(db: Session, content: bytes, authority_code: str, org_id: uuid.UUID | None,
               source_url: str | None, hints: IngestionHints | None = None,
               job_id: uuid.UUID | None = None) -> IngestionOutcome:
    hints = hints or IngestionHints()
    authority = db.scalar(select(RegulatoryAuthority).where(RegulatoryAuthority.code == authority_code))
    if authority is None:
        raise IngestionError(f"Unknown regulatory authority {authority_code}")

    sha = hashlib.sha256(content).hexdigest()
    dup = db.execute(_visible_scope(
        select(DocumentVersion, RegulatoryDocument).join(RegulatoryDocument,
                                                         RegulatoryDocument.id == DocumentVersion.document_id)
        .where(DocumentVersion.content_hash == sha), org_id)).first()
    if dup:
        ver, doc = dup
        metrics.inc("ingestion_documents_total", {"result": "duplicate"})
        return IngestionOutcome("duplicate", doc.id, ver.id, ver.version_number,
                                message="Identical content already ingested")

    page_count, flags = inspect_pdf(content, 3000)
    extracted = extract_pdf(content)
    if sum(len(p.text) for p in extracted.pages) < 50:
        raise IngestionError("No extractable text (OCR unavailable or failed)")
    pages = [(p.number, p.text) for p in extracted.pages]
    meta = extract_metadata(pages, hint_title=hints.title)
    if hints.document_number:
        meta.document_number = normalise_ref(hints.document_number)
    if hints.document_type:
        meta.document_type = hints.document_type
    if hints.publication_date:
        from datetime import date

        meta.publication_date = date.fromisoformat(hints.publication_date)

    # ---- version detection: same document => new version; never overwrite.
    document: RegulatoryDocument | None = None
    if hints.target_document_id:
        document = db.scalar(_visible_scope(select(RegulatoryDocument).where(
            RegulatoryDocument.id == hints.target_document_id), org_id))
        if document is None:
            raise IngestionError("Target document not found")
    elif meta.document_number:
        document = db.scalar(_visible_scope(select(RegulatoryDocument).where(
            RegulatoryDocument.authority_id == authority.id,
            RegulatoryDocument.document_number == meta.document_number), org_id))
    if document is None and source_url:
        document = db.scalar(_visible_scope(select(RegulatoryDocument).where(
            RegulatoryDocument.source_url == source_url), org_id))

    text_hash = hashlib.sha256(" ".join(extracted.full_text.split()).encode()).hexdigest()
    if document is not None and document.current_version_id:
        current = db.get(DocumentVersion, document.current_version_id)
        if current is not None and (current.extracted_metadata or {}).get("text_hash") == text_hash:
            metrics.inc("ingestion_documents_total", {"result": "duplicate"})
            return IngestionOutcome("duplicate", document.id, current.id, current.version_number,
                                    message="Same document text as the current version (file bytes differ)")

    title = (meta.title or hints.original_filename or "Untitled regulatory document").strip()[:1000]

    # ---- chunk + embed BEFORE any writes. Embedding (and first-time model loading) can take minutes;
    # doing it outside the write transaction avoids holding row locks and idle-in-transaction timeouts.
    tables = [(p.number, t) for p in extracted.pages for t in p.tables]
    chunks = chunk_document(pages, tables)
    if not chunks:
        raise IngestionError("Chunking produced no content")
    embed_title = document.title if document is not None else title
    headings = [(c.heading or None) and c.heading[:500] for c in chunks]
    texts = [f"{embed_title}\n{(c.clause_ref and 'Clause ' + c.clause_ref) or ''} {h or ''}\n{c.text}"
             for c, h in zip(chunks, headings, strict=True)]
    db.commit()  # end the read-only transaction (dedup checks) before the slow step
    vectors = get_embedder().embed_documents(texts)

    if document is None:
        document = RegulatoryDocument(
            authority_id=authority.id, organization_id=org_id, document_number=meta.document_number,
            title=title, document_type=meta.document_type, status="active", topics=meta.topics,
            source_url=source_url, publication_date=meta.publication_date, effective_date=meta.effective_date,
            effective_date_evidence=meta.effective_date_evidence,
        )
        db.add(document)
        db.flush()
        previous_version = None
        number = 1
    else:
        previous_version = db.get(DocumentVersion, document.current_version_id) if document.current_version_id else None
        number = (db.scalar(select(DocumentVersion.version_number).where(
            DocumentVersion.document_id == document.id).order_by(DocumentVersion.version_number.desc()).limit(1))
                  or 0) + 1

    storage_path = hints.storage_path or store_file(content, "documents", ".pdf")
    version = DocumentVersion(
        document_id=document.id, version_number=number, content_hash=sha, storage_path=storage_path,
        original_filename=hints.original_filename, file_size=len(content), page_count=page_count,
        extraction_method=extracted.method, extracted_chars=sum(len(p.text) for p in extracted.pages),
        extracted_metadata={
            "pdf": extracted.metadata, "document_number": meta.document_number, "title": meta.title,
            "text_hash": text_hash, "own_references": meta.own_references,
            "publication_date": meta.publication_date.isoformat() if meta.publication_date else None,
            "publication_date_evidence": meta.publication_date_evidence,
            "effective_date": meta.effective_date.isoformat() if meta.effective_date else None,
            "effective_date_evidence": meta.effective_date_evidence, "topics": meta.topics,
            "entities": meta.entities, "references": meta.references, "deadlines": meta.deadlines,
        },
        security_flags=flags, source_url=source_url, status="processing",
    )
    db.add(version)
    db.flush()

    # ---- persist chunks
    rows: list[DocumentChunk] = []
    for i, c in enumerate(chunks):
        rows.append(DocumentChunk(
            version_id=version.id, document_id=document.id, organization_id=org_id, chunk_index=i,
            section_ref=c.section_ref, clause_ref=c.clause_ref, heading=headings[i],
            text=c.text, is_table=c.is_table, page_start=c.page_start, page_end=c.page_end,
            token_count=c.token_count, injection_score=injection_score(c.text), is_current=True,
        ))
    db.add_all(rows)
    db.flush()
    flagged = sum(1 for r in rows if r.injection_score >= 0.5)
    if flagged:
        version.security_flags = [*version.security_flags, f"prompt_injection_patterns:{flagged}"]

    # ---- vectors (computed above) -> Qdrant (Postgres remains authoritative)
    store = get_vector_store()
    store.upsert([
        (r.id, vec, {"org": str(org_id) if org_id else PUBLIC, "document_id": str(document.id),
                     "version_id": str(version.id), "authority": authority.code,
                     "doc_type": document.document_type, "is_current": True})
        for r, vec in zip(rows, vectors, strict=True)
    ])
    if previous_version is not None:
        db.execute(update(DocumentChunk).where(DocumentChunk.version_id == previous_version.id)
                   .values(is_current=False))
        store.set_current(previous_version.id, False)

    # ---- document-level updates (new version becomes current)
    document.current_version_id = version.id
    if meta.publication_date:
        document.publication_date = meta.publication_date
    if meta.effective_date:
        document.effective_date = meta.effective_date
        document.effective_date_evidence = meta.effective_date_evidence
    if meta.topics:
        document.topics = meta.topics
    if title and (document.title.startswith("Untitled") or hints.title):
        document.title = title

    # ---- relationships (evidence-backed) + resolution against the corpus
    rel_count = 0
    for rel in meta.relations:
        target = db.scalar(select(RegulatoryDocument).where(
            RegulatoryDocument.document_number == rel.target_reference,
            (RegulatoryDocument.organization_id.is_(None)) | (RegulatoryDocument.organization_id == org_id),
        ))
        if target is not None and target.id == document.id:
            continue
        db.add(DocumentRelationship(
            source_document_id=document.id, source_version_id=version.id,
            target_document_id=target.id if target else None, target_reference=rel.target_reference[:300],
            relation_type=rel.relation_type, confidence=rel.confidence, evidence_text=rel.evidence,
            evidence_page=rel.page,
        ))
        rel_count += 1
        if target is not None and rel.relation_type == "SUPERSEDES" and rel.confidence >= 0.85:
            target.status = "superseded"  # explicit textual evidence ("in supersession of ...")
    # Resolve earlier dangling references that point at this document's number.
    resolved_sources: set[uuid.UUID] = set()
    if document.document_number:
        dangling = db.scalars(select(DocumentRelationship).where(
            DocumentRelationship.target_document_id.is_(None),
            DocumentRelationship.target_reference == document.document_number)).all()
        for d in dangling:
            src = db.get(RegulatoryDocument, d.source_document_id)
            if src and (src.organization_id is None or src.organization_id == org_id) and src.id != document.id:
                if document.organization_id is None or src.organization_id == document.organization_id:
                    d.target_document_id = document.id
                    resolved_sources.add(src.id)
    db.flush()

    # ---- change detection
    change_count = 0
    if previous_version is not None:
        change_count += _record_changes(db, document, previous_version, version, document, cross=False,
                                        explicit=True)
    amend_rels = db.scalars(select(DocumentRelationship).where(
        DocumentRelationship.source_version_id == version.id,
        DocumentRelationship.relation_type.in_(["AMENDS", "SUPERSEDES"]),
        DocumentRelationship.target_document_id.is_not(None))).all()
    for rel in amend_rels:
        target = db.get(RegulatoryDocument, rel.target_document_id)
        if target and target.current_version_id:
            tv = db.get(DocumentVersion, target.current_version_id)
            if rel.relation_type == "SUPERSEDES":
                db.add(RegulatoryChange(
                    authority_id=authority.id, organization_id=org_id, document_id=document.id,
                    new_version_id=version.id, previous_document_id=target.id, previous_version_id=tv.id if tv else None,
                    category="superseded_regulation",
                    title=f"{document.document_number or document.title[:80]} supersedes {target.document_number or target.title[:80]}",
                    updated_clause_text=rel.evidence_text, explanation=None, explanation_source="rule",
                    confidence=rel.confidence,
                    evidence=[{"type": "relationship", "text": rel.evidence_text, "page": rel.evidence_page,
                               "version_id": str(version.id)}],
                    publication_date=document.publication_date, effective_date=document.effective_date,
                ))
                change_count += 1
            if tv:
                change_count += _record_changes(db, document, tv, version, target, cross=True, explicit=True,
                                                limit=25)

    version.status = "indexed"
    version.indexed_at = datetime.now(UTC)
    db.flush()

    graph_ok = sync_document(db, document, version)
    for sid in resolved_sources:
        src = db.get(RegulatoryDocument, sid)
        if src and src.current_version_id:
            sync_document(db, src, db.get(DocumentVersion, src.current_version_id))
    bm25.invalidate()
    metrics.inc("ingestion_documents_total", {"result": "indexed"})
    log.info("document_indexed", document_id=str(document.id), version=number, chunks=len(rows),
             relationships=rel_count, changes=change_count, graph=graph_ok, job_id=str(job_id) if job_id else None)
    return IngestionOutcome("indexed", document.id, version.id, number, len(rows), rel_count, change_count, graph_ok,
                            "Indexed" + ("" if graph_ok else " (graph projection pending: AGE unavailable)"))


def _record_changes(db: Session, document: RegulatoryDocument, old_v: DocumentVersion, new_v: DocumentVersion,
                    old_doc: RegulatoryDocument, cross: bool, explicit: bool, limit: int = 80) -> int:
    candidates = compare_versions(load_clauses(db, old_v.id), load_clauses(db, new_v.id),
                                  cross_document=cross, explicit_amendment=explicit, max_changes=limit)
    for c in candidates:
        db.add(RegulatoryChange(
            authority_id=document.authority_id, organization_id=document.organization_id, document_id=document.id,
            new_version_id=new_v.id, previous_document_id=old_doc.id, previous_version_id=old_v.id,
            category=c.category, title=c.title[:500],
            previous_clause_ref=c.previous.ref if c.previous else None,
            previous_clause_text=c.previous.text if c.previous else None,
            updated_clause_ref=c.updated.ref if c.updated else None,
            updated_clause_text=c.updated.text if c.updated else None,
            affected_entities=c.affected_entities, related_obligations=c.obligations,
            explanation=c.rationale, explanation_source="rule", confidence=c.confidence,
            evidence=[e for e in (
                {"type": "previous_clause", "version_id": str(old_v.id), "clause_ref": c.previous.ref,
                 "page": c.previous.page, "chunk_id": str(c.previous.chunk_id) if c.previous.chunk_id else None}
                if c.previous else None,
                {"type": "updated_clause", "version_id": str(new_v.id), "clause_ref": c.updated.ref,
                 "page": c.updated.page, "chunk_id": str(c.updated.chunk_id) if c.updated.chunk_id else None}
                if c.updated else None,
                {"type": "diff", "ops": c.diff[:400], "similarity": c.similarity},
            ) if e],
            publication_date=document.publication_date, effective_date=document.effective_date,
        ))
    return len(candidates)
