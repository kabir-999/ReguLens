"""Model warm-up so the first job or query does not pay the model load cost."""

from __future__ import annotations

import threading
import time

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger("warmup")


def warm_models(include_reranker: bool = True) -> None:
    """Load the embedder (and optionally the reranker). Never raises."""
    start = time.monotonic()
    try:
        from app.rag.embeddings import get_embedder

        # Realistic sizes: on the Apple GPU each new input shape is compiled on first use, which
        # otherwise lands on the first user's question (~20 s).
        query = "What are the reporting requirements for regulated entities under this direction?"
        passage = "The regulated entity shall comply with the requirements set out in these directions. " * 30
        embedder = get_embedder()
        for q in (query, "KYC updation timeline", query * 3):
            embedder.embed_query(q)
        if include_reranker:
            from app.rag.reranker import get_reranker

            reranker = get_reranker()
            for n in (16, 8, 3):
                reranker.score(query, [passage] * n)
        log.info("models_warm", seconds=round(time.monotonic() - start, 1))
    except Exception as exc:  # warm-up failure must not stop the service; first use retries the load
        log.warning("model_warmup_failed", error_type=type(exc).__name__)


def warm_models_in_background(include_reranker: bool = True) -> None:
    if get_settings().environment == "test":
        return
    threading.Thread(target=warm_models, args=(include_reranker,), name="model-warmup", daemon=True).start()
