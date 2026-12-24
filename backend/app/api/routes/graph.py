"""Graph exploration API. Only fixed, parameterised traversals are exposed — never raw Cypher."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, require
from app.api.routes.documents import get_visible_document
from app.core.db import get_db
from app.graph.age import AGEGraph, GraphUnavailableError
from app.graph.queries import amendment_chain, neighbourhood
from app.graph.sync import doc_uid

router = APIRouter(prefix="/api/graph", tags=["graph"])

_UID = re.compile(r"^(doc|clause|section|topic|entity|auth|deadline|amendment|obligation|bf|ref):[A-Za-z0-9:._\-/ ]{1,200}$")


@router.get("/status")
def status(auth: AuthContext = Depends(require("graph.read")), db: Session = Depends(get_db)) -> dict:
    g = AGEGraph(db)
    if not g.available():
        return {"available": False, "nodes": {}, "edges": {}}
    try:
        return {"available": True, "nodes": g.label_counts(), "edges": g.edge_counts()}
    except GraphUnavailableError:
        return {"available": False, "nodes": {}, "edges": {}}


@router.get("/documents/{doc_id}")
def document_graph(doc_id: str, auth: AuthContext = Depends(require("graph.read")), db: Session = Depends(get_db)) -> dict:
    d = get_visible_document(db, doc_id, auth.org_id)
    try:
        return neighbourhood(db, doc_uid(d.id), auth.org_id)
    except GraphUnavailableError:
        raise HTTPException(503, "The knowledge graph is temporarily unavailable") from None


@router.get("/node")
def node_graph(uid: str = Query(..., max_length=220), auth: AuthContext = Depends(require("graph.read")),
               db: Session = Depends(get_db)) -> dict:
    if not _UID.match(uid):
        raise HTTPException(422, "Invalid node identifier")
    if uid.startswith("doc:"):
        get_visible_document(db, uid[4:], auth.org_id)
    try:
        result = neighbourhood(db, uid, auth.org_id)
    except GraphUnavailableError:
        raise HTTPException(503, "The knowledge graph is temporarily unavailable") from None
    if not result["nodes"]:
        raise HTTPException(404, "Node not found")
    return result


@router.get("/documents/{doc_id}/amendment-chain")
def chain(doc_id: str, auth: AuthContext = Depends(require("graph.read")), db: Session = Depends(get_db)) -> dict:
    d = get_visible_document(db, doc_id, auth.org_id)
    return amendment_chain(db, d.id, auth.org_id)
