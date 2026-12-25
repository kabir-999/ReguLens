"""Embedding backends.

* local  – BGE-M3 dense embeddings via sentence-transformers (default; self-hosted, 1024-d)
* http   – any OpenAI-compatible /embeddings endpoint (e.g. HF TEI, vLLM, Ollama serving bge-m3)
* hash   – deterministic feature-hashing embedder for automated tests/CI only. It is refused
           in production by configuration validation and is never presented as semantic search.
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
from functools import lru_cache
from typing import Protocol

import httpx
import numpy as np

from app.core.config import get_settings
from app.core.logging import get_logger
from app.rag.device import model_device

log = get_logger("embeddings")


class Embedder(Protocol):
    name: str
    dim: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class LocalBGEEmbedder:
    def __init__(self, model_name: str, dim: int) -> None:
        self.name = model_name
        self.dim = dim
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import SentenceTransformer

                    log.info("loading_embedding_model", model=self.name)
                    self._model = SentenceTransformer(self.name, device=model_device())
                    self._model.max_seq_length = 1024
        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        vecs = model.encode(texts, batch_size=8, normalize_embeddings=True, show_progress_bar=False)
        return [v.tolist() for v in vecs]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


class HTTPEmbedder:
    def __init__(self, url: str, model_name: str, dim: int, api_key: str | None) -> None:
        self.name = model_name
        self.dim = dim
        self.url = url.rstrip("/")
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.Client(timeout=60, headers=headers)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 32):
            resp = self._client.post(f"{self.url}/embeddings", json={"model": self.name, "input": texts[i:i + 32]})
            resp.raise_for_status()
            data = sorted(resp.json()["data"], key=lambda d: d["index"])
            for d in data:
                v = np.asarray(d["embedding"], dtype=np.float32)
                out.append((v / (np.linalg.norm(v) or 1.0)).tolist())
        return out

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


_TOKEN = re.compile(r"[a-z0-9]+")


class HashEmbedder:
    """TEST-ONLY. Signed feature hashing of word unigrams/bigrams and character trigrams."""

    def __init__(self, dim: int = 1024) -> None:
        self.name = "hash-test-embedder"
        self.dim = dim

    def _vec(self, text: str) -> list[float]:
        v = np.zeros(self.dim, dtype=np.float32)
        toks = _TOKEN.findall(text.lower())
        feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]
        for t in toks:
            feats += [t[i:i + 3] for i in range(max(1, len(t) - 2))]
        for f in feats:
            h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
            v[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        n = math.sqrt(float((v * v).sum())) or 1.0
        return (v / n).tolist()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


@lru_cache
def get_embedder() -> Embedder:
    s = get_settings()
    if s.embedding_backend == "http":
        if not s.embedding_http_url:
            raise RuntimeError("EMBEDDING_HTTP_URL is required for EMBEDDING_BACKEND=http")
        key = s.embedding_http_api_key.get_secret_value() if s.embedding_http_api_key else None
        return HTTPEmbedder(s.embedding_http_url, s.embedding_model, s.embedding_dim, key)
    if s.embedding_backend == "hash":
        return HashEmbedder(s.embedding_dim)
    return LocalBGEEmbedder(s.embedding_model, s.embedding_dim)
