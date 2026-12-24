"""Retrieval benchmark runner.

Usage (from backend/):
    python -m app.evaluation.run --dataset benchmarks/sebi_circulars_v1.json --out ../evaluations/eval_results_sebi_v1.json

Evaluates public documents only (no organization context), at document level: chunk hits are mapped to
their document and de-duplicated, keeping each document's best rank. Relevance labels reference
documents by their official source URL, so a dataset is portable across databases.

Configurations (ablation):
  bm25          lexical only
  dense         BGE-M3 dense only
  hybrid        BM25 + dense fused with Reciprocal Rank Fusion
  hybrid_rerank hybrid + cross-encoder reranking (the production retriever, graph expansion off
                because expansion adds context but does not change ranking)

Documents in the corpus that the dataset does not mention are treated as non-relevant. Dataset
queries whose relevant documents are not present in the database are reported and skipped.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.evaluation.metrics import dedupe, ndcg_at_k, percentile, precision_at_k, recall_at_k, reciprocal_rank
from app.models import DocumentChunk, RegulatoryDocument
from app.rag.bm25 import get_bm25
from app.rag.embeddings import get_embedder
from app.rag.query import preprocess
from app.rag.retriever import HybridRetriever, rrf
from app.rag.vector_store import get_vector_store

CONFIGS = ("bm25", "dense", "hybrid", "hybrid_rerank")
DEPTH = 50  # candidate depth for the single-retriever configurations


def _chunk_docs(db, chunk_ids: list[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    if not chunk_ids:
        return {}
    rows = db.execute(select(DocumentChunk.id, DocumentChunk.document_id).where(DocumentChunk.id.in_(chunk_ids)))
    return dict(rows.all())


def _rank(db, config: str, query: str) -> list[uuid.UUID]:
    s = get_settings()
    pq = preprocess(query)
    if config == "hybrid_rerank":
        res = HybridRetriever(db).retrieve(query, None, final_k=s.retrieval_rerank_k, use_graph=False, use_rerank=True)
        return dedupe([e.document_id for e in res.evidence])
    if config == "hybrid" or config == "bm25":
        bm25 = [cid for cid, _ in get_bm25(db).search(pq.expanded, None, DEPTH if config == "bm25" else s.retrieval_bm25_k)]
    if config == "dense" or config == "hybrid":
        vec = get_embedder().embed_query(pq.normalized)
        dense = [h.chunk_id for h in get_vector_store().search(vec, None, DEPTH if config == "dense" else s.retrieval_dense_k)]
    if config == "bm25":
        ranked = bm25
    elif config == "dense":
        ranked = dense
    else:
        fused = rrf([bm25, dense], s.retrieval_rrf_k)
        ranked = sorted(fused, key=lambda c: -fused[c])
    owners = _chunk_docs(db, ranked)
    return dedupe([owners[c] for c in ranked if c in owners])


def run(dataset_path: Path, ks: list[int], configs: list[str], repeats: int = 1) -> dict:
    data = json.loads(dataset_path.read_text())
    db = get_sessionmaker()()
    try:
        url_to_doc = {u: d for d, u in db.execute(
            select(RegulatoryDocument.id, RegulatoryDocument.source_url)
            .where(RegulatoryDocument.organization_id.is_(None), RegulatoryDocument.source_url.is_not(None))).all()}
        corpus_docs = db.scalar(select(func.count()).select_from(RegulatoryDocument)
                                .where(RegulatoryDocument.organization_id.is_(None)))
        corpus_chunks = db.scalar(select(func.count()).select_from(DocumentChunk)
                                  .where(DocumentChunk.organization_id.is_(None), DocumentChunk.is_current.is_(True)))
        key_to_doc = {k: url_to_doc.get(v["source_url"]) for k, v in data["documents"].items()}
        missing_docs = sorted(k for k, d in key_to_doc.items() if d is None)

        queries, skipped = [], []
        for q in data["queries"]:
            rel = {key_to_doc[k]: g for k, g in q["relevant"].items() if key_to_doc.get(k)}
            if len(rel) != len(q["relevant"]):
                skipped.append(q["id"])
                continue
            queries.append((q, rel))

        # Warm models so the first query's latency is not a model load.
        get_embedder().embed_query("warmup")
        HybridRetriever(db).retrieve("warmup", None, use_graph=False)

        results: dict[str, dict] = {}
        per_query: dict[str, list[dict]] = {}
        for config in configs:
            rows, latencies = [], []
            for q, rel in queries:
                ranked: list[uuid.UUID] = []
                for _ in range(repeats):
                    t = time.perf_counter()
                    ranked = _rank(db, config, q["query"])
                    latencies.append((time.perf_counter() - t) * 1000)
                row = {"id": q["id"], "type": q.get("type"), "rr": reciprocal_rank(ranked, rel),
                       "first_relevant_rank": next((i for i, d in enumerate(ranked, 1) if d in rel), None)}
                for k in ks:
                    row[f"recall@{k}"] = recall_at_k(ranked, rel, k)
                    row[f"precision@{k}"] = precision_at_k(ranked, rel, k)
                    row[f"ndcg@{k}"] = ndcg_at_k(ranked, rel, k)
                rows.append(row)
            agg = {"queries": len(rows), "mrr": statistics.fmean(r["rr"] for r in rows) if rows else 0.0}
            for k in ks:
                for m in ("recall", "precision", "ndcg"):
                    agg[f"{m}@{k}"] = statistics.fmean(r[f"{m}@{k}"] for r in rows) if rows else 0.0
            agg["latency_ms_p50"] = percentile(latencies, 50)
            agg["latency_ms_p95"] = percentile(latencies, 95)
            agg["latency_ms_mean"] = statistics.fmean(latencies) if latencies else 0.0
            results[config] = {k: round(v, 4) if isinstance(v, float) else v for k, v in agg.items()}
            per_query[config] = rows

        s = get_settings()
        return {
            "dataset": data.get("name"), "dataset_file": str(dataset_path),
            "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "environment": {"python": platform.python_version(), "machine": platform.machine(),
                            "system": platform.system(), "embedding_model": s.embedding_model,
                            "reranker_model": s.reranker_model, "embedding_backend": s.embedding_backend,
                            "reranker_backend": s.reranker_backend, "repeats": repeats},
            "corpus": {"public_documents": corpus_docs, "public_current_chunks": corpus_chunks},
            "evaluated_queries": len(queries), "skipped_queries": skipped, "missing_documents": missing_docs,
            "ks": ks, "results": results, "per_query": per_query,
        }
    finally:
        db.close()


def _table(report: dict) -> str:
    ks = report["ks"]
    cols = ["mrr"] + [f"{m}@{k}" for k in ks for m in ("recall", "precision", "ndcg")] + ["latency_ms_p50", "latency_ms_p95"]
    lines = ["| config | " + " | ".join(cols) + " |", "|---|" + "---|" * len(cols)]
    for cfg, r in report["results"].items():
        lines.append(f"| {cfg} | " + " | ".join(f"{r[c]:.3f}" if "latency" not in c else f"{r[c]:.0f}" for c in cols) + " |")
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description="ReguLens retrieval benchmark")
    p.add_argument("--dataset", type=Path, required=True)
    p.add_argument("--k", type=int, nargs="+", default=[1, 3, 5, 10])
    p.add_argument("--configs", nargs="+", default=list(CONFIGS), choices=CONFIGS)
    p.add_argument("--repeats", type=int, default=1, help="Repeat each query to stabilise latency figures")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    report = run(a.dataset, a.k, a.configs, a.repeats)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2, default=str))
    print(f"Corpus: {report['corpus']}  evaluated={report['evaluated_queries']}  skipped={report['skipped_queries']}")
    if report["missing_documents"]:
        print(f"Documents not in database: {report['missing_documents']}")
    print(_table(report))


if __name__ == "__main__":
    main()
