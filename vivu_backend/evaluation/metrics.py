"""Exact information retrieval & operational metrics for Vi Vu evaluation."""
from __future__ import annotations

import math
from typing import Any, Iterable, Optional


def recall_at_k(retrieved_ids: list[int], relevant_ids: set[int], k: int) -> float:
    """Fraction of relevant items appearing in the top-k retrieved IDs."""
    if not relevant_ids or k <= 0:
        return 0.0
    top_k = set(retrieved_ids[:k])
    return len(top_k & relevant_ids) / len(relevant_ids)


def precision_at_k(retrieved_ids: list[int], relevant_ids: set[int], k: int) -> float:
    """Fraction of top-k retrieved items that are relevant."""
    if k <= 0 or not retrieved_ids:
        return 0.0
    top_k = retrieved_ids[:k]
    return sum(1 for pid in top_k if pid in relevant_ids) / len(top_k)


def reciprocal_rank(retrieved_ids: list[int], relevant_ids: set[int]) -> float:
    """Reciprocal rank (1 / rank) of the first relevant item, or 0.0 if none."""
    if not relevant_ids or not retrieved_ids:
        return 0.0
    for rank, pid in enumerate(retrieved_ids, start=1):
        if pid in relevant_ids:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(
    retrieved_ids: list[int],
    relevant_ids: set[int],
    k: int,
    graded_relevance: Optional[dict[int, float]] = None,
) -> float:
    """Normalized Discounted Cumulative Gain at cutoff k."""
    if not relevant_ids or k <= 0 or not retrieved_ids:
        return 0.0

    def _rel(pid: int) -> float:
        if graded_relevance is not None:
            return float(graded_relevance.get(pid, 0.0))
        return 1.0 if pid in relevant_ids else 0.0

    dcg = 0.0
    for rank, pid in enumerate(retrieved_ids[:k], start=1):
        gain = _rel(pid)
        if gain > 0:
            dcg += gain / math.log2(rank + 1)

    if graded_relevance is not None:
        ideal_gains = sorted((float(v) for v in graded_relevance.values() if v > 0), reverse=True)[:k]
    else:
        ideal_gains = [1.0] * min(len(relevant_ids), k)

    idcg = sum(g / math.log2(rank + 1) for rank, g in enumerate(ideal_gains, start=1))
    if idcg <= 0:
        return 0.0
    return dcg / idcg


def id_validity_rate(all_retrieved_ids: Iterable[int], valid_db_ids: set[int]) -> float:
    """Percentage (0-100) of retrieved IDs that exist in the active SQLite database."""
    ids = list(all_retrieved_ids)
    if not ids:
        return 100.0
    valid_count = sum(1 for pid in ids if pid in valid_db_ids)
    return 100.0 * valid_count / len(ids)


def percentile_ms(latencies_ms: list[float], p: float) -> float:
    """Compute linear-interpolated percentile (0..100) of latencies in milliseconds."""
    if not latencies_ms:
        return 0.0
    ordered = sorted(float(x) for x in latencies_ms)
    if len(ordered) == 1:
        return ordered[0]
    rank = (p / 100.0) * (len(ordered) - 1)
    lo = int(math.floor(rank))
    hi = int(math.ceil(rank))
    if lo == hi:
        return ordered[lo]
    frac = rank - lo
    return ordered[lo] + frac * (ordered[hi] - ordered[lo])


def aggregate_metrics(
    per_query_results: list[dict[str, Any]],
    valid_db_ids: set[int],
) -> dict[str, Any]:
    """Aggregate IR and latency metrics across all evaluated queries."""
    in_scope = [r for r in per_query_results if r.get("relevant_ids")]
    edge_cases = [r for r in per_query_results if not r.get("relevant_ids")]

    n_in = len(in_scope)
    recall5 = sum(recall_at_k(r["retrieved_ids"], set(r["relevant_ids"]), 5) for r in in_scope) / n_in if n_in else 0.0
    recall10 = sum(recall_at_k(r["retrieved_ids"], set(r["relevant_ids"]), 10) for r in in_scope) / n_in if n_in else 0.0
    prec5 = sum(precision_at_k(r["retrieved_ids"], set(r["relevant_ids"]), 5) for r in in_scope) / n_in if n_in else 0.0
    mrr = sum(reciprocal_rank(r["retrieved_ids"], set(r["relevant_ids"])) for r in in_scope) / n_in if n_in else 0.0
    ndcg10 = sum(ndcg_at_k(r["retrieved_ids"], set(r["relevant_ids"]), 10) for r in in_scope) / n_in if n_in else 0.0

    all_ids = [pid for r in per_query_results for pid in r["retrieved_ids"]]
    validity = id_validity_rate(all_ids, valid_db_ids)

    latencies = [float(r["latency_ms"]) for r in per_query_results]
    p50 = percentile_ms(latencies, 50.0)
    p95 = percentile_ms(latencies, 95.0)
    avg_lat = sum(latencies) / len(latencies) if latencies else 0.0

    edge_rejected = sum(1 for r in edge_cases if len(r["retrieved_ids"]) == 0)
    edge_rejection_rate = (100.0 * edge_rejected / len(edge_cases)) if edge_cases else 100.0

    return {
        "total_queries": len(per_query_results),
        "in_scope_queries": n_in,
        "edge_queries": len(edge_cases),
        "recall_at_5": round(recall5, 4),
        "recall_at_10": round(recall10, 4),
        "precision_at_5": round(prec5, 4),
        "mrr": round(mrr, 4),
        "ndcg_at_10": round(ndcg10, 4),
        "id_validity_rate_pct": round(validity, 2),
        "edge_rejection_rate_pct": round(edge_rejection_rate, 2),
        "p50_latency_ms": round(p50, 2),
        "p95_latency_ms": round(p95, 2),
        "avg_latency_ms": round(avg_lat, 2),
    }
