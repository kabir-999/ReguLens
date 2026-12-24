"""Okapi BM25 lexical index over current document chunks.

An inverted index is built from PostgreSQL and cached in-process; it is rebuilt when the
corpus fingerprint (chunk count + latest indexed version timestamp) changes. Tenant
visibility filtering is applied at query time, so private chunks never leave their tenant.
"""

from __future__ import annotations

import math
import re
import threading
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import DocumentChunk, DocumentVersion, RegulatoryAuthority, RegulatoryDocument

STOPWORDS = frozenset(
    ["a", "an", "and", "are", "as", "at", "be", "been", "by", "for", "from", "has", "have", "in", "into", "is", "it", "its", "of", "on", "or", "shall", "should", "such", "that", "the", "their", "there", "these", "this", "those", "to", "under", "was", "were", "which", "will", "with", "any", "all", "may", "also", "other", "than", "not", "no"]
)
_TOKEN = re.compile(r"[a-z0-9]+(?:[./\-][a-z0-9]+)*")


def tokenize(text: str) -> list[str]:
    out: list[str] = []
    for tok in _TOKEN.findall(text.lower()):
        if tok in STOPWORDS:
            continue
        out.append(tok)
        if any(ch in tok for ch in "./-"):
            out.extend(p for p in re.split(r"[./\-]", tok) if p and p not in STOPWORDS and len(p) > 1)
    return out


@dataclass
class _DocMeta:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    org: str
    authority: str
    doc_type: str
    length: int


class BM25Index:
    def __init__(self, k1: float = 1.4, b: float = 0.72) -> None:
        self.k1, self.b = k1, b
        self.postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self.docs: list[_DocMeta] = []
        self.avgdl = 0.0
        self.fingerprint: tuple | None = None

    def build(self, rows: list[tuple[uuid.UUID, uuid.UUID, uuid.UUID | None, str, str, str]]) -> None:
        postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        docs: list[_DocMeta] = []
        total = 0
        for idx, (cid, did, org, authority, doc_type, text) in enumerate(rows):
            toks = tokenize(text)
            total += len(toks)
            docs.append(_DocMeta(cid, did, str(org) if org else "public", authority, doc_type, len(toks)))
            for term, tf in Counter(toks).items():
                postings[term].append((idx, tf))
        self.postings, self.docs = postings, docs
        self.avgdl = total / len(docs) if docs else 0.0

    def search(self, query: str, org_id: uuid.UUID | None, limit: int, authorities: list[str] | None = None,
               doc_types: list[str] | None = None, document_ids: set[uuid.UUID] | None = None
               ) -> list[tuple[uuid.UUID, float]]:
        if not self.docs:
            return []
        allowed_orgs = {"public"} | ({str(org_id)} if org_id else set())
        n = len(self.docs)
        scores: dict[int, float] = defaultdict(float)
        for term in set(tokenize(query)):
            plist = self.postings.get(term)
            if not plist:
                continue
            idf = math.log(1 + (n - len(plist) + 0.5) / (len(plist) + 0.5))
            for idx, tf in plist:
                d = self.docs[idx]
                denom = tf + self.k1 * (1 - self.b + self.b * d.length / (self.avgdl or 1))
                scores[idx] += idf * tf * (self.k1 + 1) / denom
        results = []
        for idx, sc in sorted(scores.items(), key=lambda x: -x[1]):
            d = self.docs[idx]
            if d.org not in allowed_orgs:
                continue
            if authorities and d.authority not in authorities:
                continue
            if doc_types and d.doc_type not in doc_types:
                continue
            if document_ids is not None and d.document_id not in document_ids:
                continue
            results.append((d.chunk_id, sc))
            if len(results) >= limit:
                break
        return results


_index = BM25Index()
_lock = threading.Lock()


def _fingerprint(db: Session) -> tuple:
    count = db.scalar(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.is_current.is_(True)))
    latest = db.scalar(select(func.max(DocumentVersion.indexed_at)))
    return (count, latest)


def get_bm25(db: Session) -> BM25Index:
    fp = _fingerprint(db)
    if _index.fingerprint == fp:
        return _index
    with _lock:
        if _index.fingerprint != fp:
            rows = db.execute(
                select(DocumentChunk.id, DocumentChunk.document_id, DocumentChunk.organization_id,
                       RegulatoryAuthority.code, RegulatoryDocument.document_type,
                       func.concat_ws(" ", DocumentChunk.heading, DocumentChunk.clause_ref, DocumentChunk.text))
                .join(RegulatoryDocument, RegulatoryDocument.id == DocumentChunk.document_id)
                .join(RegulatoryAuthority, RegulatoryAuthority.id == RegulatoryDocument.authority_id)
                .where(DocumentChunk.is_current.is_(True))
            ).all()
            _index.build([tuple(r) for r in rows])
            _index.fingerprint = fp
    return _index


def invalidate() -> None:
    _index.fingerprint = None
