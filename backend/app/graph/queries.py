"""Read-side graph services used by the API and retrieval.

All queries are fixed templates with bound parameters and tenant filtering. When AGE is
unavailable, document-relationship traversal falls back to the authoritative relational
table (same data), and the response is marked `source: relational_fallback`.
"""

from __future__ import annotations

import uuid
from collections import deque

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.graph.age import AGEGraph, GraphUnavailableError
from app.graph.sync import doc_uid, org_tag
from app.models import DocumentRelationship, RegulatoryDocument

DOC_REL_TYPES = ["AMENDS", "SUPERSEDES", "REFERENCES", "RELATED_TO"]


def _orgs(org_id: uuid.UUID | None) -> list[str]:
    return ["public"] + ([str(org_id)] if org_id else [])


def neighbourhood(db: Session, uid: str, org_id: uuid.UUID | None, limit: int = 120) -> dict:
    """Nodes and edges around a node (1 hop), for the graph explorer."""
    g = AGEGraph(db)
    orgs = _orgs(org_id)
    rows = g.neighbours_any(uid, orgs, limit)
    nodes: dict[int, dict] = {}
    edges: list[dict] = []
    for a, r, b in rows:
        for v in (a, b):
            if isinstance(v, dict) and v.get("properties", {}).get("org", "public") in orgs:
                nodes[v["id"]] = {"id": str(v["id"]), "label": v["label"], **_node_props(v)}
        if isinstance(r, dict):
            edges.append({"id": str(r["id"]), "type": r["label"], "source": str(r["start_id"]),
                          "target": str(r["end_id"]), "confidence": r.get("properties", {}).get("confidence"),
                          "evidence": r.get("properties", {}).get("evidence")})
    valid = set(nodes)
    edges = [e for e in edges if int(e["source"]) in valid and int(e["target"]) in valid]
    return {"nodes": list(nodes.values()), "edges": edges, "source": "age"}


def _node_props(v: dict) -> dict:
    p = v.get("properties", {})
    keep = ("uid", "title", "name", "number", "ref", "heading", "status", "date", "doc_type", "document_id",
            "publication_date", "evidence", "excerpt", "page", "description", "kind", "confidence", "authority")
    return {k: p[k] for k in keep if k in p and p[k] not in (None, "")}


def related_documents(db: Session, doc_ids: list[uuid.UUID], org_id: uuid.UUID | None,
                      types: list[str] | None = None, prefer_graph: bool = False) -> tuple[list[dict], str]:
    """1-hop document relations for retrieval expansion. Returns (relations, source)."""
    types = types or DOC_REL_TYPES
    if not doc_ids:
        return [], "none"
    if not prefer_graph:
        # Hot path (every question): the relations table is the authoritative store the AGE graph
        # is projected from. One indexed SQL query here takes milliseconds; the equivalent untyped
        # Cypher match scanned the whole graph (~30 s with 5k clause/topic nodes).
        return _relational_related(db, doc_ids, org_id, types), "relational"
    orgs = _orgs(org_id)
    try:
        g = AGEGraph(db)
        rows = g.doc_relations([doc_uid(d) for d in doc_ids], orgs, types)
        out = []
        for a, r, b in rows:
            bprops = b.get("properties", {}) if isinstance(b, dict) else {}
            rprops = r.get("properties", {}) if isinstance(r, dict) else {}
            if not bprops.get("document_id"):
                continue
            outgoing = isinstance(r, dict) and isinstance(a, dict) and r.get("start_id") == a.get("id")
            out.append({
                "from_document_id": a["properties"].get("document_id"), "document_id": bprops["document_id"],
                "relation": r.get("label"), "direction": "outgoing" if outgoing else "incoming",
                "confidence": rprops.get("confidence"), "evidence": rprops.get("evidence"),
            })
        return out, "age"
    except GraphUnavailableError:
        return _relational_related(db, doc_ids, org_id, types), "relational_fallback"


def _visible(db: Session, doc_id: uuid.UUID, org_id: uuid.UUID | None) -> bool:
    d = db.get(RegulatoryDocument, doc_id)
    return d is not None and (d.organization_id is None or d.organization_id == org_id)


def _relational_related(db: Session, doc_ids: list[uuid.UUID], org_id: uuid.UUID | None,
                        types: list[str]) -> list[dict]:
    rels = db.scalars(select(DocumentRelationship).where(
        DocumentRelationship.relation_type.in_(types),
        or_(DocumentRelationship.source_document_id.in_(doc_ids), DocumentRelationship.target_document_id.in_(doc_ids)),
        DocumentRelationship.target_document_id.is_not(None),
    )).all()
    others = {r.target_document_id if r.source_document_id in doc_ids else r.source_document_id for r in rels}
    visible_ids = set(db.scalars(select(RegulatoryDocument.id).where(
        RegulatoryDocument.id.in_(others),
        or_(RegulatoryDocument.organization_id.is_(None), RegulatoryDocument.organization_id == org_id)))) if others else set()
    out = []
    for r in rels:
        outgoing = r.source_document_id in doc_ids
        other = r.target_document_id if outgoing else r.source_document_id
        if other is None or other not in visible_ids:
            continue
        out.append({"from_document_id": str(r.source_document_id if outgoing else r.target_document_id),
                    "document_id": str(other), "relation": r.relation_type,
                    "direction": "outgoing" if outgoing else "incoming", "confidence": r.confidence,
                    "evidence": r.evidence_text[:400]})
    return out


def amendment_chain(db: Session, doc_id: uuid.UUID, org_id: uuid.UUID | None, max_depth: int = 6) -> dict:
    """Bounded BFS over AMENDS/SUPERSEDES in both directions (multi-hop amendment history)."""
    seen = {doc_id}
    links: list[dict] = []
    frontier = deque([(doc_id, 0)])
    source = "age"
    while frontier:
        current, depth = frontier.popleft()
        if depth >= max_depth:
            continue
        rels, src = related_documents(db, [current], org_id, ["AMENDS", "SUPERSEDES"])
        if src == "relational_fallback":
            source = src
        for r in rels:
            other = uuid.UUID(r["document_id"])
            newer, older = (current, other) if r["direction"] == "outgoing" else (other, current)
            key = (str(newer), str(older), r["relation"])
            if key not in {(lk["newer"], lk["older"], lk["relation"]) for lk in links}:
                links.append({"newer": str(newer), "older": str(older), "relation": r["relation"],
                              "confidence": r["confidence"], "evidence": r["evidence"]})
            if other not in seen and len(seen) < 60:
                seen.add(other)
                frontier.append((other, depth + 1))
    docs = db.scalars(select(RegulatoryDocument).where(RegulatoryDocument.id.in_(seen))).all()
    return {
        "documents": [{"id": str(d.id), "title": d.title, "number": d.document_number, "status": d.status,
                       "publication_date": d.publication_date.isoformat() if d.publication_date else None,
                       "org": org_tag(d.organization_id)} for d in docs
                      if d.organization_id is None or d.organization_id == org_id],
        "links": links,
        "source": source,
    }
