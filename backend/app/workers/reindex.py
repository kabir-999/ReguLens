"""Re-embed an existing version (e.g. after changing the embedding model)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DocumentChunk, DocumentVersion, RegulatoryDocument
from app.rag.embeddings import get_embedder
from app.rag.vector_store import PUBLIC, get_vector_store


def reindex_version(db: Session, version: DocumentVersion) -> dict:
    doc = db.get(RegulatoryDocument, version.document_id)
    chunks = db.scalars(select(DocumentChunk).where(DocumentChunk.version_id == version.id)
                        .order_by(DocumentChunk.chunk_index)).all()
    vectors = get_embedder().embed_documents(
        [f"{doc.title}\n{(c.clause_ref and 'Clause ' + c.clause_ref) or ''} {c.heading or ''}\n{c.text}" for c in chunks])
    store = get_vector_store()
    store.delete_version(version.id)
    store.upsert([(c.id, v, {"org": str(c.organization_id) if c.organization_id else PUBLIC,
                             "document_id": str(doc.id), "version_id": str(version.id),
                             "authority": doc.authority.code, "doc_type": doc.document_type,
                             "is_current": c.is_current}) for c, v in zip(chunks, vectors, strict=True)])
    return {"chunks": len(chunks)}
