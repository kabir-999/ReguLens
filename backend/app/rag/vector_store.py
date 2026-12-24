"""Qdrant vector store. Point ids are PostgreSQL document_chunks.id (stable cross-store reference).

Synchronisation rule: PostgreSQL is authoritative. Qdrant payloads carry only the fields
needed for filtering; text is always re-read from PostgreSQL. A chunk is visible to a tenant
when payload.org == "public" or payload.org == <tenant id>.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from functools import lru_cache

from qdrant_client import QdrantClient
from qdrant_client.http import models as qm

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger("qdrant")

PUBLIC = "public"


@dataclass
class VectorHit:
    chunk_id: uuid.UUID
    score: float


class VectorStore:
    def __init__(self, client: QdrantClient, collection: str, dim: int) -> None:
        self.client = client
        self.collection = collection
        self.dim = dim
        self._ready = False

    def ensure_collection(self) -> None:
        if self._ready:
            return
        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                self.collection,
                vectors_config=qm.VectorParams(size=self.dim, distance=qm.Distance.COSINE),
                hnsw_config=qm.HnswConfigDiff(m=16, ef_construct=128),
            )
            for field, schema in (("org", qm.PayloadSchemaType.KEYWORD), ("document_id", qm.PayloadSchemaType.KEYWORD),
                                  ("version_id", qm.PayloadSchemaType.KEYWORD),
                                  ("authority", qm.PayloadSchemaType.KEYWORD),
                                  ("doc_type", qm.PayloadSchemaType.KEYWORD),
                                  ("is_current", qm.PayloadSchemaType.BOOL)):
                self.client.create_payload_index(self.collection, field, field_schema=schema)
        self._ready = True

    def upsert(self, points: list[tuple[uuid.UUID, list[float], dict]]) -> None:
        self.ensure_collection()
        for i in range(0, len(points), 128):
            batch = points[i:i + 128]
            self.client.upsert(
                self.collection,
                points=[qm.PointStruct(id=str(pid), vector=vec, payload=payload) for pid, vec, payload in batch],
                wait=True,
            )

    def set_current(self, version_id: uuid.UUID, is_current: bool) -> None:
        self.ensure_collection()
        self.client.set_payload(
            self.collection, payload={"is_current": is_current},
            points=qm.Filter(must=[qm.FieldCondition(key="version_id", match=qm.MatchValue(value=str(version_id)))]),
        )

    def delete_version(self, version_id: uuid.UUID) -> None:
        self.ensure_collection()
        self.client.delete(
            self.collection,
            points_selector=qm.FilterSelector(filter=qm.Filter(must=[
                qm.FieldCondition(key="version_id", match=qm.MatchValue(value=str(version_id)))])),
        )

    def search(
        self,
        vector: list[float],
        org_id: uuid.UUID | None,
        limit: int,
        authorities: list[str] | None = None,
        doc_types: list[str] | None = None,
        document_ids: list[uuid.UUID] | None = None,
        current_only: bool = True,
    ) -> list[VectorHit]:
        self.ensure_collection()
        orgs = [PUBLIC] + ([str(org_id)] if org_id else [])
        must: list[qm.Condition] = [qm.FieldCondition(key="org", match=qm.MatchAny(any=orgs))]
        if current_only:
            must.append(qm.FieldCondition(key="is_current", match=qm.MatchValue(value=True)))
        if authorities:
            must.append(qm.FieldCondition(key="authority", match=qm.MatchAny(any=authorities)))
        if doc_types:
            must.append(qm.FieldCondition(key="doc_type", match=qm.MatchAny(any=doc_types)))
        if document_ids:
            must.append(qm.FieldCondition(key="document_id", match=qm.MatchAny(any=[str(d) for d in document_ids])))
        res = self.client.query_points(
            self.collection, query=vector, query_filter=qm.Filter(must=must), limit=limit,
            search_params=qm.SearchParams(hnsw_ef=128), with_payload=False,
        )
        return [VectorHit(uuid.UUID(str(p.id)), float(p.score)) for p in res.points]

    def count(self) -> int:
        self.ensure_collection()
        return self.client.count(self.collection, exact=False).count

    def healthy(self) -> bool:
        try:
            self.client.get_collections()
            return True
        except Exception:
            return False


@lru_cache
def get_vector_store() -> VectorStore:
    s = get_settings()
    if s.qdrant_url == ":memory:":
        client = QdrantClient(location=":memory:")
    else:
        client = QdrantClient(url=s.qdrant_url,
                              api_key=s.qdrant_api_key.get_secret_value() if s.qdrant_api_key else None,
                              timeout=30, prefer_grpc=False)
    return VectorStore(client, s.qdrant_collection, s.embedding_dim)
