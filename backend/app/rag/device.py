"""Where the local embedding and reranking models run."""

from __future__ import annotations

from functools import lru_cache


@lru_cache
def model_device() -> str:
    """Apple-silicon GPU when present, else CPU.

    Both models must share a device: with the reranker on the GPU and the embedder on the CPU,
    query embedding slowed from 0.2 s to 2.5 s. On the GPU: embed ~0.15 s, rerank 16 passages ~1 s.
    """
    try:
        import torch

        return "mps" if torch.backends.mps.is_available() else "cpu"
    except Exception:
        return "cpu"
