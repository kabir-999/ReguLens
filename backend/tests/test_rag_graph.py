from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.graph.age import AGEGraph, parse_agtype
from app.graph.queries import amendment_chain, neighbourhood, related_documents
from app.graph.sync import doc_uid
from app.models import RegulatoryDocument
from app.rag.bm25 import BM25Index, tokenize
from app.rag.query import preprocess
from app.rag.retriever import HybridRetriever, rrf
from tests.fixtures import amending_circular, kyc_circular, pa_direction_v1
from tests.test_ingestion import upload


def _org(api) -> uuid.UUID:
    return uuid.UUID(api.get("/api/auth/me").json()["active_organization"]["id"])


# ------------------------------------------------------------------ units
def test_rrf_fuses_rankings():
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    scores = rrf([[a, b, c], [b, c]], k=60)
    assert max(scores, key=scores.get) == b  # strong in both lists beats top of one
    assert scores[a] == pytest.approx(1 / 61)


def test_bm25_ranking_and_tenant_filter():
    idx = BM25Index()
    o1, o2 = uuid.uuid4(), uuid.uuid4()
    rows = [(uuid.uuid4(), uuid.uuid4(), None, "RBI", "circular", "escrow account with scheduled commercial bank"),
            (uuid.uuid4(), uuid.uuid4(), o1, "RBI", "circular", "escrow escrow escrow private note"),
            (uuid.uuid4(), uuid.uuid4(), None, "SEBI", "circular", "mutual fund disclosure norms")]
    idx.build(rows)
    res_o2 = idx.search("escrow account", o2, 10)
    assert [r[0] for r in res_o2] == [rows[0][0]]  # o1's private chunk invisible to o2
    res_o1 = idx.search("escrow", o1, 10)
    assert {r[0] for r in res_o1} == {rows[0][0], rows[1][0]}
    assert idx.search("mutual fund", None, 10, authorities=["RBI"]) == []


def test_tokenizer_keeps_circular_numbers():
    toks = tokenize("Refer RBI/2019-20/174 and clause 2.1")
    assert "rbi/2019-20/174" in toks and "2019" in toks and "2.1" in toks


def test_query_preprocessing_intent_and_expansion():
    q = preprocess("Compare the previous and current escrow requirements for PAs under RBI rules since 2020")
    assert q.intent == "comparison"
    assert "payment aggregator" in q.expanded
    assert q.authorities == ["RBI"] and q.year_from == 2020
    assert preprocess("What is the deadline for KYC updation?").intent == "deadline"


def test_agtype_parsing():
    v = parse_agtype('{"id": 1, "label": "Clause", "properties": {"uid": "x"}}::vertex')
    assert v["label"] == "Clause" and v["properties"]["uid"] == "x"
    assert parse_agtype('"text"') == "text"


# ------------------------------------------------------------- retrieval
def test_hybrid_retrieval_finds_relevant_clause(make_user, db):
    api, _ = make_user()
    upload(api, pa_direction_v1(), "pa.pdf")
    upload(api, kyc_circular(), "kyc.pdf")
    res = HybridRetriever(db).retrieve("What is the minimum net worth for a payment aggregator?", _org(api))
    assert res.evidence, res
    top = res.evidence[0]
    assert top.clause_ref == "2.1" and "15 crore" in top.text
    assert res.stages["bm25"] > 0 and res.stages["dense"] > 0
    assert top.source_id == "S1" and top.page_start == 1


def test_retrieval_isolated_between_organizations(make_user, db):
    owner, _ = make_user(org="Org A")
    other, _ = make_user(org="Org B")
    upload(owner, pa_direction_v1(), "private.pdf")
    res = HybridRetriever(db).retrieve("payment aggregator escrow account", _org(other))
    assert res.evidence == []
    res_owner = HybridRetriever(db).retrieve("payment aggregator escrow account", _org(owner))
    assert res_owner.evidence


def test_semantic_search_endpoint(make_user):
    api, _ = make_user()
    upload(api, kyc_circular())
    r = api.post("/api/documents/semantic-search", json={"query": "how long must transaction records be kept"})
    assert r.status_code == 200
    assert any("five years" in x["excerpt"] for x in r.json()["results"])


def test_full_text_explorer_search(make_user):
    api, _ = make_user()
    upload(api, kyc_circular())
    upload(api, pa_direction_v1())
    r = api.get("/api/documents", params={"q": "escrow"}).json()
    assert r["total"] == 1 and "Payment Aggregators" in r["items"][0]["title"]
    r = api.get("/api/documents", params={"document_number": "2099-00/120"}).json()
    assert r["total"] == 1
    facets = api.get("/api/documents/facets").json()
    assert any(a["value"] == "RBI" and a["count"] == 2 for a in facets["authorities"])


# ------------------------------------------------------------------ graph
def test_graph_projection_and_neighbourhood(make_user, db):
    api, _ = make_user()
    j = upload(api, pa_direction_v1())
    org = _org(api)
    g = neighbourhood(db, doc_uid(j["document_id"]), org)
    labels = {n["label"] for n in g["nodes"]}
    assert {"Circular", "Clause", "RegulatoryAuthority"} <= labels or {"Regulation", "Clause"} <= labels
    types = {e["type"] for e in g["edges"]}
    assert "ISSUED_BY" in types and "HAS_CLAUSE" in types
    counts = AGEGraph(db).label_counts()
    assert counts.get("Clause", 0) >= 5


def test_graph_amendment_chain_and_related_documents(make_user, db):
    api, _ = make_user()
    base = upload(api, pa_direction_v1(), "base.pdf")
    amend = upload(api, amending_circular(), "amend.pdf")
    org = _org(api)
    rels, source = related_documents(db, [uuid.UUID(amend["document_id"])], org, ["AMENDS"], prefer_graph=True)
    assert source == "age"
    assert any(r["document_id"] == base["document_id"] and r["direction"] == "outgoing" for r in rels)
    chain = amendment_chain(db, uuid.UUID(base["document_id"]), org)
    assert any(lk["newer"] == amend["document_id"] and lk["older"] == base["document_id"] for lk in chain["links"])
    r = api.get(f"/api/graph/documents/{base['document_id']}/amendment-chain")
    assert r.status_code == 200 and len(r.json()["documents"]) == 2


def test_graph_tenant_isolation(make_user, db):
    owner, _ = make_user(org="Graph A")
    other, _ = make_user(org="Graph B")
    j = upload(owner, pa_direction_v1())
    # API: the other tenant cannot even resolve the document
    assert other.get(f"/api/graph/documents/{j['document_id']}").status_code == 404
    assert other.get("/api/graph/node", params={"uid": f"doc:{j['document_id']}"}).status_code == 404
    # Service: neighbourhood filtering drops nodes of other tenants
    g = neighbourhood(db, "auth:RBI", _org(other))
    assert all(n.get("document_id") != j["document_id"] for n in g["nodes"])


def test_graph_api_rejects_arbitrary_identifiers(make_user):
    api, _ = make_user()
    for bad in ["MATCH (n) RETURN n", "doc:x'}) DETACH DELETE n //", "anything"]:
        r = api.get("/api/graph/node", params={"uid": bad})
        assert r.status_code in (404, 422), bad


def test_graph_values_are_parameterised(db):
    g = AGEGraph(db)
    g.ensure_graph()
    evil = "x'}) MATCH (m) DETACH DELETE m //"
    g.merge_node("RegulatoryTopic", "topic:evil", {"name": evil, "org": "public"})
    g.merge_node("RegulatoryTopic", "topic:other", {"name": "kept", "org": "public"})
    rows = g.run("MATCH (n:RegulatoryTopic) RETURN n.name", None)
    names = {r[0] for r in rows}
    assert evil in names and "kept" in names
    with pytest.raises(ValueError):
        g.merge_node("Topic) DETACH DELETE (n", "x", {})
    with pytest.raises(ValueError):
        g.merge_node("RegulatoryTopic", "y", {"bad key": 1})
    db.rollback()


def test_document_visibility_check_in_retriever_load(make_user, db):
    owner, _ = make_user(org="Owner Org")
    other, _ = make_user(org="Other Org")
    upload(owner, kyc_circular())
    chunk_ids = [c for (c,) in db.execute(select(RegulatoryDocument.id)).all()]
    assert chunk_ids
    from app.models import DocumentChunk

    cids = list(db.scalars(select(DocumentChunk.id)).all())
    assert HybridRetriever(db)._load(cids, _org(other)) == []
    assert len(HybridRetriever(db)._load(cids, _org(owner))) == len(cids)
