import math

from app.evaluation.metrics import dedupe, ndcg_at_k, percentile, precision_at_k, recall_at_k, reciprocal_rank


def test_basic_ranking_metrics():
    ranked = ["a", "x", "b", "y"]
    rel = {"a": 2, "b": 1, "c": 1}
    assert recall_at_k(ranked, rel, 1) == 1 / 3
    assert recall_at_k(ranked, rel, 3) == 2 / 3
    assert precision_at_k(ranked, rel, 2) == 0.5
    assert reciprocal_rank(["x", "b"], rel) == 0.5
    assert reciprocal_rank(["x"], rel) == 0.0


def test_ndcg_perfect_and_partial():
    rel = {"a": 2, "b": 1}
    assert ndcg_at_k(["a", "b"], rel, 2) == 1.0
    dcg = (2**1 - 1) / math.log2(2) + (2**2 - 1) / math.log2(3)
    idcg = (2**2 - 1) / math.log2(2) + (2**1 - 1) / math.log2(3)
    assert abs(ndcg_at_k(["b", "a"], rel, 2) - dcg / idcg) < 1e-12
    assert ndcg_at_k(["z"], {}, 5) == 0.0


def test_dedupe_and_percentile():
    assert dedupe(["a", "b", "a", "c", "b"]) == ["a", "b", "c"]
    assert percentile([5, 1, 3, 2, 4], 50) == 3
    assert percentile([5, 1, 3, 2, 4], 95) == 5
