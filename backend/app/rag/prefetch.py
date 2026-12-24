"""Download and load the local retrieval models once, before the API and worker start.

    python -m app.rag.prefetch

Run by the one-shot `models` service in docker compose. Loading each model (not just downloading
the repository) makes the library fetch exactly the files it will later read, so the API and worker
can then run with HF_HUB_OFFLINE=1 and never touch the network for models at runtime.
Exits non-zero if a configured local model cannot be prepared.
"""

from __future__ import annotations

import sys
import time

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger

log = get_logger("prefetch")


def main() -> int:
    s = get_settings()
    configure_logging(s.log_level, s.log_json)
    t = time.monotonic()
    try:
        if s.embedding_backend == "local":
            from app.rag.embeddings import get_embedder

            get_embedder().embed_query("prefetch")
            log.info("model_ready", model=s.embedding_model)
        if s.reranker_backend == "local":
            from app.rag.reranker import get_reranker

            get_reranker().score("prefetch", ["prefetch"])
            log.info("model_ready", model=s.reranker_model)
    except Exception as exc:
        log.error("model_prefetch_failed", error_type=type(exc).__name__, error=str(exc)[:300])
        return 1
    log.info("models_prefetched", seconds=round(time.monotonic() - t, 1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
