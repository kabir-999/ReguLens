"""Hybrid retrieval pipeline.

1. Query preprocessing + intent classification     (rag.query)
2. Metadata filtering (tenant, authority, type, dates)
3. BM25 lexical retrieval                           (rag.bm25)
4. Dense retrieval in Qdrant (BGE-M3)               (rag.vector_store)
5. Reciprocal Rank Fusion
6. Cross-encoder reranking (BGE reranker)           (rag.reranker)
7. Graph-based contextual expansion (Apache AGE)    (graph.queries)
8. Context assembly with a token budget
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.metrics import metrics
from app.graph.queries import related_documents
from app.ingestion.chunker import estimate_tokens
from app.models import DocumentChunk, DocumentVersion, RegulatoryAuthority, RegulatoryDocument
from app.rag.bm25 import get_bm25
from app.rag.embeddings import get_embedder
from app.rag.query import ProcessedQuery, preprocess
from app.rag.reranker import get_reranker
from app.rag.vector_store import get_vector_store

log = get_logger("retriever")


@dataclass
class RetrievalFilters:
    authorities: list[str] | None = None
    doc_types: list[str] | None = None
    document_ids: list[uuid.UUID] | None = None
    published_from: date | None = None
    published_to: date | None = None


@dataclass
class Evidence:
    source_id: str  # S1, S2, ... (stable within one answer)
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    version_id: uuid.UUID
    version_number: int
    title: str
    document_number: str | None
    authority: str
    document_type: str
    publication_date: str | None
    effective_date: str | None
    clause_ref: str | None
    section_ref: str | None
    heading: str | None
    page_start: int | None
    page_end: int | None
    text: str
    source_url: str | None
    injection_flag: bool
    scores: dict = field(default_factory=dict)
    via: str = "retrieval"  # retrieval | graph:<RELATION>

    def citation(self) -> dict:
        return {
            "source_id": self.source_id, "chunk_id": str(self.chunk_id), "document_id": str(self.document_id),
            "version_id": str(self.version_id), "version_number": self.version_number, "title": self.title,
            "document_number": self.document_number, "authority": self.authority,
            "document_type": self.document_type, "publication_date": self.publication_date,
            "effective_date": self.effective_date, "clause_ref": self.clause_ref, "section_ref": self.section_ref,
            "heading": self.heading, "page_start": self.page_start, "page_end": self.page_end,
            "excerpt": self.text[:1200], "source_url": self.source_url, "injection_flag": self.injection_flag,
            "scores": {k: round(v, 4) if isinstance(v, float) else v for k, v in self.scores.items()},
            "via": self.via,
        }


@dataclass
class RetrievalResult:
    query: ProcessedQuery
    evidence: list[Evidence]
    timings_ms: dict
    stages: dict
    graph_source: str
    reranker: str
    embedder: str
    warnings: list[str] = field(default_factory=list)


def rrf(rankings: list[list[uuid.UUID]], k: int = 60) -> dict[uuid.UUID, float]:
    scores: dict[uuid.UUID, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking, start=1):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
    return scores


class HybridRetriever:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.settings = get_settings()

    def _visible_doc_ids_by_date(self, org_id: uuid.UUID | None, f: RetrievalFilters) -> set[uuid.UUID] | None:
        if not (f.published_from or f.published_to or f.document_ids):
            return None
        stmt = select(RegulatoryDocument.id).where(
            (RegulatoryDocument.organization_id.is_(None)) | (RegulatoryDocument.organization_id == org_id))
        if f.published_from:
            stmt = stmt.where(RegulatoryDocument.publication_date >= f.published_from)
        if f.published_to:
            stmt = stmt.where(RegulatoryDocument.publication_date <= f.published_to)
        if f.document_ids:
            stmt = stmt.where(RegulatoryDocument.id.in_(f.document_ids))
        return set(self.db.scalars(stmt).all())

    def retrieve(self, query: str, org_id: uuid.UUID | None, filters: RetrievalFilters | None = None,
                 final_k: int | None = None, use_graph: bool = True, use_rerank: bool = True) -> RetrievalResult:
        s = self.settings
        f = filters or RetrievalFilters()
        t0 = time.perf_counter()
        timings: dict[str, float] = {}
        warnings: list[str] = []
        pq = preprocess(query)
        authorities = f.authorities or pq.authorities or None
        if f.published_from is None and pq.year_from:
            f.published_from = date(pq.year_from, 1, 1)
        if f.published_to is None and pq.year_to:
            f.published_to = date(pq.year_to, 12, 31)
        allowed_docs = self._visible_doc_ids_by_date(org_id, f)
        timings["preprocess"] = (time.perf_counter() - t0) * 1000

        # --- lexical
        t = time.perf_counter()
        bm25 = get_bm25(self.db).search(pq.expanded, org_id, s.retrieval_bm25_k, authorities, f.doc_types,
                                        allowed_docs)
        timings["bm25"] = (time.perf_counter() - t) * 1000

        # --- dense
        t = time.perf_counter()
        dense: list = []
        embedder_name = "unavailable"
        try:
            embedder = get_embedder()
            embedder_name = embedder.name
            qvec = embedder.embed_query(pq.normalized)
            dense = get_vector_store().search(qvec, org_id, s.retrieval_dense_k, authorities, f.doc_types,
                                              list(allowed_docs) if allowed_docs is not None else None)
        except Exception as exc:
            warnings.append("Dense retrieval unavailable; results use lexical retrieval only.")
            log.warning("dense_retrieval_failed", error=str(exc)[:300])
        timings["dense"] = (time.perf_counter() - t) * 1000

        # --- fusion
        bm25_rank = [cid for cid, _ in bm25]
        dense_rank = [h.chunk_id for h in dense]
        fused = rrf([bm25_rank, dense_rank], s.retrieval_rrf_k)
        candidates = sorted(fused, key=lambda c: -fused[c])[: s.retrieval_rerank_k]
        bm25_scores = dict(bm25)
        dense_scores = {h.chunk_id: h.score for h in dense}
        evidence = self._load(candidates, org_id)
        for ev in evidence:
            ev.scores = {"rrf": fused.get(ev.chunk_id, 0.0), "bm25": bm25_scores.get(ev.chunk_id),
                         "dense": dense_scores.get(ev.chunk_id),
                         "bm25_rank": bm25_rank.index(ev.chunk_id) + 1 if ev.chunk_id in bm25_scores else None,
                         "dense_rank": dense_rank.index(ev.chunk_id) + 1 if ev.chunk_id in dense_scores else None}
        evidence.sort(key=lambda e: -e.scores["rrf"])

        # --- rerank
        t = time.perf_counter()
        reranker = get_reranker()
        reranker_name = reranker.name if reranker.enabled else "none"
        if use_rerank and reranker.enabled and evidence:
            try:
                rs = reranker.score(pq.normalized, [self._rerank_text(e) for e in evidence])
                for e, sc in zip(evidence, rs, strict=True):
                    e.scores["rerank"] = sc
                evidence.sort(key=lambda e: -e.scores["rerank"])
            except Exception as exc:
                warnings.append("Reranker unavailable; using fused ranking.")
                reranker_name = "failed"
                log.warning("rerank_failed", error=str(exc)[:300])
        timings["rerank"] = (time.perf_counter() - t) * 1000
        k = final_k or s.retrieval_final_k
        top = evidence[:k]

        # --- graph expansion
        t = time.perf_counter()
        graph_source = "disabled"
        if use_graph and top:
            graph_source = self._expand_with_graph(top, pq, org_id, k)
        timings["graph"] = (time.perf_counter() - t) * 1000

        for i, e in enumerate(top, start=1):
            e.source_id = f"S{i}"
        timings["total"] = (time.perf_counter() - t0) * 1000
        metrics.observe("retrieval_duration_seconds", timings["total"] / 1000)
        return RetrievalResult(
            query=pq, evidence=top, timings_ms={k2: round(v, 1) for k2, v in timings.items()},
            stages={"bm25": len(bm25), "dense": len(dense), "fused": len(fused), "reranked": len(evidence),
                    "final": len(top)},
            graph_source=graph_source, reranker=reranker_name, embedder=embedder_name, warnings=warnings,
        )

    @staticmethod
    def _rerank_text(e: Evidence) -> str:
        head = " ".join(x for x in (e.title, e.clause_ref and f"Clause {e.clause_ref}", e.heading) if x)
        return f"{head}\n{e.text}"[:2000]

    def _expand_with_graph(self, top: list[Evidence], pq: ProcessedQuery, org_id: uuid.UUID | None, k: int) -> str:
        doc_ids = list(dict.fromkeys(e.document_id for e in top[:5]))
        types = ["AMENDS", "SUPERSEDES"] if pq.intent in ("amendment", "comparison") else \
            ["AMENDS", "SUPERSEDES", "REFERENCES"]
        try:
            rels, source = related_documents(self.db, doc_ids, org_id, types)
        except Exception as exc:
            log.warning("graph_expansion_failed", error=str(exc)[:300])
            return "failed"
        present = {e.document_id for e in top}
        added = 0
        for rel in sorted(rels, key=lambda r: -(r.get("confidence") or 0)):
            did = uuid.UUID(rel["document_id"])
            if did in present or added >= 3:
                continue
            best = get_bm25(self.db).search(pq.expanded, org_id, 1, document_ids={did})
            if not best:
                continue
            ev = self._load([best[0][0]], org_id)
            if ev:
                ev[0].via = f"graph:{rel['relation']}:{rel['direction']}"
                ev[0].scores = {"graph_confidence": rel.get("confidence"), "bm25": best[0][1]}
                top.append(ev[0])
                present.add(did)
                added += 1
        return source

    def _load(self, chunk_ids: list[uuid.UUID], org_id: uuid.UUID | None) -> list[Evidence]:
        if not chunk_ids:
            return []
        rows = self.db.execute(
            select(DocumentChunk, RegulatoryDocument, DocumentVersion, RegulatoryAuthority.code)
            .join(RegulatoryDocument, RegulatoryDocument.id == DocumentChunk.document_id)
            .join(DocumentVersion, DocumentVersion.id == DocumentChunk.version_id)
            .join(RegulatoryAuthority, RegulatoryAuthority.id == RegulatoryDocument.authority_id)
            .where(DocumentChunk.id.in_(chunk_ids))
            # Defence in depth: re-check tenant visibility against the authoritative store.
            .where((RegulatoryDocument.organization_id.is_(None)) | (RegulatoryDocument.organization_id == org_id))
        ).all()
        out = []
        for ch, doc, ver, code in rows:
            out.append(Evidence(
                source_id="", chunk_id=ch.id, document_id=doc.id, version_id=ver.id,
                version_number=ver.version_number, title=doc.title, document_number=doc.document_number,
                authority=code, document_type=doc.document_type,
                publication_date=doc.publication_date.isoformat() if doc.publication_date else None,
                effective_date=doc.effective_date.isoformat() if doc.effective_date else None,
                clause_ref=ch.clause_ref, section_ref=ch.section_ref, heading=ch.heading,
                page_start=ch.page_start, page_end=ch.page_end, text=ch.text,
                source_url=ver.source_url or doc.source_url, injection_flag=ch.injection_score >= 0.5,
            ))
        return out


def expand_with_following(db, evidence: list[Evidence], top: int = 5, max_chars: int = 4500) -> list[Evidence]:
    """Append the next chunk of the same document version to the top passages, so clauses split
    across a chunk boundary (lists, tables, "as set out below") reach the model whole. Citations
    still point at the retrieved chunk; page_end widens to cover the added text."""
    head = evidence[:top]
    if not head:
        return evidence
    # Two queries in total (not two per passage): the retrieved chunks' positions, then their successors.
    pos = {cid: (vid, idx) for cid, vid, idx in db.execute(
        select(DocumentChunk.id, DocumentChunk.version_id, DocumentChunk.chunk_index)
        .where(DocumentChunk.id.in_([e.chunk_id for e in head]))).all()}
    wanted = {(vid, idx + 1) for vid, idx in pos.values()}
    following = {(vid, idx): (text, page_end) for vid, idx, text, page_end in db.execute(
        select(DocumentChunk.version_id, DocumentChunk.chunk_index, DocumentChunk.text, DocumentChunk.page_end)
        .where(tuple_(DocumentChunk.version_id, DocumentChunk.chunk_index).in_(list(wanted)))).all()} if wanted else {}
    for e in head:
        if e.chunk_id not in pos:
            continue
        vid, idx = pos[e.chunk_id]
        nxt = following.get((vid, idx + 1))
        if nxt is None or len(e.text) + len(nxt[0]) > max_chars:
            continue
        e.text = f"{e.text}\n{nxt[0]}"
        if nxt[1] and (e.page_end or 0) < nxt[1]:
            e.page_end = nxt[1]
    return evidence


def assemble_context(evidence: list[Evidence], token_budget: int) -> tuple[list[Evidence], int]:
    """Keep evidence in rank order until the token budget is reached."""
    kept, used = [], 0
    for e in evidence:
        cost = estimate_tokens(e.text) + 40
        if used + cost > token_budget and kept:
            break
        kept.append(e)
        used += cost
    return kept, used
