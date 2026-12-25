"""Cross-encoder reranking (BGE reranker), with HTTP and disabled modes."""

from __future__ import annotations

import threading
from functools import lru_cache
from typing import Protocol

import httpx

from app.core.config import get_settings
from app.core.logging import get_logger
from app.rag.device import model_device

log = get_logger("reranker")


class Reranker(Protocol):
    name: str
    enabled: bool

    def score(self, query: str, passages: list[str]) -> list[float]: ...


class LocalCrossEncoderReranker:
    enabled = True

    def __init__(self, model_name: str) -> None:
        self.name = model_name
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import CrossEncoder

                    log.info("loading_reranker", model=self.name)
                    self._model = CrossEncoder(self.name, max_length=384, device=model_device())
        return self._model

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        model = self._load()
        scores = model.predict([(query, p) for p in passages], batch_size=16, show_progress_bar=False)
        return [float(s) for s in scores]


class HTTPReranker:
    """Text Embeddings Inference compatible /rerank endpoint."""

    enabled = True

    def __init__(self, url: str, model_name: str) -> None:
        self.name = model_name
        self.url = url.rstrip("/")
        self._client = httpx.Client(timeout=60)

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        resp = self._client.post(f"{self.url}/rerank", json={"query": query, "texts": passages, "raw_scores": True})
        resp.raise_for_status()
        scores = [0.0] * len(passages)
        for item in resp.json():
            scores[item["index"]] = float(item["score"])
        return scores


class NoReranker:
    name = "none"
    enabled = False

    def score(self, query: str, passages: list[str]) -> list[float]:
        return [0.0] * len(passages)


@lru_cache
def get_reranker() -> Reranker:
    s = get_settings()
    if s.reranker_backend == "none":
        return NoReranker()
    if s.reranker_backend == "http":
        if not s.reranker_http_url:
            raise RuntimeError("RERANKER_HTTP_URL is required for RERANKER_BACKEND=http")
        return HTTPReranker(s.reranker_http_url, s.reranker_model)
    return LocalCrossEncoderReranker(s.reranker_model)
