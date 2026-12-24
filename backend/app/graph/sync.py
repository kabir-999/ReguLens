"""Projection of authoritative relational records into the Apache AGE knowledge graph.

Synchronisation rules (see ARCHITECTURE.md):
* PostgreSQL relational tables are the source of truth; the graph is a derived projection.
* Every node has a stable `uid` derived from relational ids, so MERGE is idempotent and
  duplicates cannot arise; re-syncing a document replaces its outgoing derived edges.
* Every node carries `org` ("public" or an organization id) used for tenant filtering.
* Relationship edges carry provenance: confidence, evidence excerpt, source version id.
* `document_versions.graph_synced_at` records sync state; `rebuild_all` repairs drift.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.graph.age import AGEGraph, GraphUnavailableError
from app.models import (
    ComplianceObligation,
    DocumentChunk,
    DocumentRelationship,
    DocumentVersion,
    RegulatoryDocument,
)

log = get_logger("graph.sync")

DOC_LABEL = {"master_direction": "MasterDirection", "circular": "Circular", "master_circular": "Circular"}


def doc_label(document_type: str) -> str:
    return DOC_LABEL.get(document_type, "Regulation")


def doc_uid(doc_id: uuid.UUID | str) -> str:
    return f"doc:{doc_id}"


def org_tag(org_id: uuid.UUID | None) -> str:
    return str(org_id) if org_id else "public"


def sync_document(db: Session, document: RegulatoryDocument, version: DocumentVersion) -> bool:
    """Project one document version. Returns False (without raising) if the graph is unavailable."""
    try:
        g = AGEGraph(db)
        g.ensure_graph()
        org = org_tag(document.organization_id)
        label = doc_label(document.document_type)
        uid = doc_uid(document.id)
        auth = document.authority
        g.merge_node("RegulatoryAuthority", f"auth:{auth.code}", {"name": auth.name, "code": auth.code,
                                                                   "org": "public"})
        g.merge_node(label, uid, {
            "title": document.title[:300], "number": document.document_number, "status": document.status,
            "doc_type": document.document_type, "publication_date": str(document.publication_date or ""),
            "effective_date": str(document.effective_date or ""), "org": org, "document_id": str(document.id),
            "version": version.version_number, "authority": auth.code,
        })
        g.merge_edge(label, uid, "ISSUED_BY", "RegulatoryAuthority", f"auth:{auth.code}", {"confidence": 1.0})

        # Remove previously derived outgoing edges so a re-sync reflects the current version only.
        for edge in ("CONTAINS", "HAS_CLAUSE", "APPLIES_TO", "RELATED_TO", "HAS_DEADLINE", "AMENDS",
                     "SUPERSEDES", "REFERENCES"):
            g.delete_outgoing(label, uid, edge)

        meta = version.extracted_metadata or {}
        for topic in document.topics or []:
            g.merge_node("RegulatoryTopic", f"topic:{topic}", {"name": topic.replace("_", " "), "org": "public"})
            g.merge_edge(label, uid, "RELATED_TO", "RegulatoryTopic", f"topic:{topic}",
                         {"confidence": 0.6, "basis": "keyword taxonomy"})
        for entity in meta.get("entities", []):
            g.merge_node("RegulatedEntity", f"entity:{entity}", {"name": entity.replace("_", " "), "org": "public"})
            g.merge_edge(label, uid, "APPLIES_TO", "RegulatedEntity", f"entity:{entity}",
                         {"confidence": 0.55, "basis": "entity mentions in text (needs verification)"})
        for dl in meta.get("deadlines", [])[:15]:
            duid = f"deadline:{document.id}:{dl['date']}"
            g.merge_node("Deadline", duid, {"date": dl["date"], "evidence": dl["evidence"][:400],
                                            "page": dl.get("page"), "org": org})
            g.merge_edge(label, uid, "HAS_DEADLINE", "Deadline", duid, {"confidence": 0.7})

        chunks = db.scalars(select(DocumentChunk).where(DocumentChunk.version_id == version.id)
                            .order_by(DocumentChunk.chunk_index)).all()
        sections_done: set[str] = set()
        for ch in chunks:
            if ch.is_table or not ch.clause_ref:
                continue
            cuid = f"clause:{document.id}:{ch.clause_ref}"
            g.merge_node("Clause", cuid, {"ref": ch.clause_ref, "heading": (ch.heading or "")[:200],
                                          "chunk_id": str(ch.id), "page": ch.page_start, "org": org,
                                          "document_id": str(document.id), "excerpt": ch.text[:240]})
            if ch.section_ref:
                suid = f"section:{document.id}:{ch.section_ref}"
                if ch.section_ref not in sections_done:
                    g.merge_node("Section", suid, {"ref": ch.section_ref, "org": org,
                                                   "document_id": str(document.id)})
                    g.merge_edge(label, uid, "CONTAINS", "Section", suid, {"confidence": 1.0})
                    sections_done.add(ch.section_ref)
                g.merge_edge("Section", suid, "HAS_CLAUSE", "Clause", cuid, {"confidence": 1.0})
            g.merge_edge(label, uid, "HAS_CLAUSE", "Clause", cuid, {"confidence": 1.0})

        rels = db.scalars(select(DocumentRelationship).where(
            DocumentRelationship.source_version_id == version.id)).all()
        for rel in rels:
            _project_relationship(db, g, document, label, uid, rel)

        version.graph_synced_at = datetime.now(UTC)
        return True
    except GraphUnavailableError as exc:
        log.warning("graph_unavailable", error=str(exc)[:200])
        return False


def _project_relationship(db: Session, g: AGEGraph, document: RegulatoryDocument, label: str, uid: str,
                          rel: DocumentRelationship) -> None:
    if rel.target_document_id:
        target = db.get(RegulatoryDocument, rel.target_document_id)
        if target is None:
            return
        t_label, t_uid = doc_label(target.document_type), doc_uid(target.id)
        g.merge_node(t_label, t_uid, {"title": target.title[:300], "number": target.document_number,
                                      "org": org_tag(target.organization_id), "document_id": str(target.id),
                                      "status": target.status, "doc_type": target.document_type})
    else:
        t_label, t_uid = "Regulation", f"ref:{rel.target_reference}"
        g.merge_node(t_label, t_uid, {"title": f"Referenced document {rel.target_reference}",
                                      "number": rel.target_reference, "status": "not_indexed", "org": "public"})
    props = {"confidence": rel.confidence, "evidence": rel.evidence_text[:400], "page": rel.evidence_page,
             "source_version_id": str(rel.source_version_id), "relationship_id": str(rel.id)}
    g.merge_edge(label, uid, rel.relation_type, t_label, t_uid, props)
    if rel.relation_type in ("AMENDS", "SUPERSEDES"):
        auid = f"amendment:{rel.id}"
        g.merge_node("Amendment", auid, {"kind": rel.relation_type.lower(), "evidence": rel.evidence_text[:400],
                                         "confidence": rel.confidence, "org": org_tag(document.organization_id)})
        g.merge_edge(label, uid, "CONTAINS", "Amendment", auid, {"confidence": rel.confidence})
        g.merge_edge("Amendment", auid, "AFFECTS", t_label, t_uid, {"confidence": rel.confidence})


def sync_obligation(db: Session, obl: ComplianceObligation) -> bool:
    try:
        g = AGEGraph(db)
        g.ensure_graph()
        org = str(obl.organization_id)
        ouid = f"obligation:{obl.id}"
        g.merge_node("Obligation", ouid, {"description": obl.description[:300], "org": org,
                                          "review_status": obl.review_status, "obligation_id": str(obl.id)})
        doc = db.get(RegulatoryDocument, obl.document_id)
        if obl.clause_ref and doc:
            cuid = f"clause:{doc.id}:{obl.clause_ref}"
            g.merge_node("Clause", cuid, {"ref": obl.clause_ref, "org": org_tag(doc.organization_id),
                                          "document_id": str(doc.id)})
            g.merge_edge("Clause", cuid, "DEFINES", "Obligation", ouid, {"confidence": obl.confidence})
        bf = f"bf:{org}:{obl.business_function}"
        g.merge_node("BusinessFunction", bf, {"name": obl.business_function, "org": org})
        g.merge_edge("Obligation", ouid, "AFFECTS", "BusinessFunction", bf, {"confidence": obl.confidence})
        if obl.suggested_action:
            g.merge_edge("BusinessFunction", bf, "REQUIRES_ACTION", "Obligation", ouid,
                         {"action": obl.suggested_action[:300], "confidence": obl.confidence})
        if obl.effective_date:
            duid = f"deadline:obl:{obl.id}"
            g.merge_node("Deadline", duid, {"date": obl.effective_date.isoformat(), "org": org})
            g.merge_edge("Obligation", ouid, "HAS_DEADLINE", "Deadline", duid, {"confidence": obl.confidence})
        return True
    except GraphUnavailableError:
        return False


def rebuild_all(db: Session) -> dict:
    """Re-project every current document version (repairs relational/graph drift)."""
    docs = db.scalars(select(RegulatoryDocument).where(RegulatoryDocument.current_version_id.is_not(None))).all()
    ok = failed = 0
    for d in docs:
        v = db.get(DocumentVersion, d.current_version_id)
        if v and sync_document(db, d, v):
            ok += 1
        else:
            failed += 1
        db.commit()
    return {"synced": ok, "failed": failed}
