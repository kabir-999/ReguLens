"""Ranking metrics for retrieval evaluation.

All functions take a ranked list of item ids (best first, duplicates already removed) and a
mapping of relevant ids to graded relevance (1 = relevant, 2 = highly relevant). Binary metrics
treat any grade > 0 as relevant.
"""

from __future__ import annotations

import math
from collections.abc import Hashable, Mapping, Sequence


def dedupe(ranked: Sequence[Hashable]) -> list[Hashable]:
    seen: set[Hashable] = set()
    out = []
    for x in ranked:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def recall_at_k(ranked: Sequence[Hashable], relevant: Mapping[Hashable, int], k: int) -> float:
    rel = {d for d, g in relevant.items() if g > 0}
    if not rel:
        return 0.0
    return len(rel & set(ranked[:k])) / len(rel)


def precision_at_k(ranked: Sequence[Hashable], relevant: Mapping[Hashable, int], k: int) -> float:
    """Hits in the top k divided by k (standard definition; penalises short result lists)."""
    if k <= 0:
        return 0.0
    return sum(1 for d in ranked[:k] if relevant.get(d, 0) > 0) / k


def reciprocal_rank(ranked: Sequence[Hashable], relevant: Mapping[Hashable, int]) -> float:
    for i, d in enumerate(ranked, start=1):
        if relevant.get(d, 0) > 0:
            return 1.0 / i
    return 0.0


def ndcg_at_k(ranked: Sequence[Hashable], relevant: Mapping[Hashable, int], k: int) -> float:
    """nDCG with exponential gain (2^rel - 1) and log2 discount."""
    def dcg(grades: Sequence[int]) -> float:
        return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(grades))

    actual = dcg([relevant.get(d, 0) for d in ranked[:k]])
    ideal = dcg(sorted((g for g in relevant.values() if g > 0), reverse=True)[:k])
    return actual / ideal if ideal > 0 else 0.0


def percentile(values: Sequence[float], p: float) -> float:
    """Nearest-rank percentile (p in 0..100)."""
    if not values:
        return 0.0
    s = sorted(values)
    idx = max(0, min(len(s) - 1, math.ceil(p / 100 * len(s)) - 1))
    return s[idx]
