"""metrics.py — retrieval and gate metrics, pure functions (PROVIDED)."""

from __future__ import annotations

import math
from collections import defaultdict


def percentile(values: list[float], p: float) -> float:
    """Nearest-rank percentile: p95 = the value 95% of the measures are at or below."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def first_rank(docs: list[str], expected: list[str]) -> int | None:
    return next((i for i, d in enumerate(docs, start=1) if d in expected), None)


def retrieval_metrics(rows: list[dict], k: int = 5) -> dict:
    """rows: {answerable, expected_docs, docs (ranked source names), ms}. Answerable questions only."""
    ans = [r for r in rows if r["answerable"]]
    n = len(ans) or 1
    ranks = [first_rank(r["docs"], r["expected_docs"]) for r in ans]
    recall = [len(set(r["docs"][:k]) & set(r["expected_docs"])) / len(set(r["expected_docs"])) for r in ans]
    return {
        "hit@1": round(sum(rk == 1 for rk in ranks) / n, 2),
        f"recall@{k}": round(sum(recall) / n, 2),
        "mrr@10": round(sum(1 / rk for rk in ranks if rk and rk <= 10) / n, 2),
        "p50_ms": round(percentile([r["ms"] for r in rows], 50), 1),
        "p95_ms": round(percentile([r["ms"] for r in rows], 95), 1),
    }


def recall_by_category(rows: list[dict], k: int = 5) -> dict[str, float]:
    groups: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        if r["answerable"]:
            groups[r["category"]].append(
                len(set(r["docs"][:k]) & set(r["expected_docs"])) / len(set(r["expected_docs"]))
            )
    return {c: round(sum(v) / len(v), 2) for c, v in sorted(groups.items())}


def gate_metrics(rows: list[dict], threshold: float) -> dict:
    """rows: {answerable, gate_score}. A None score means the gate cannot judge: it stays open."""

    def refused(r):
        return r["gate_score"] is not None and r["gate_score"] < threshold

    out = [r for r in rows if not r["answerable"]]
    ins = [r for r in rows if r["answerable"]]
    nf = sum(map(refused, out)) / (len(out) or 1)
    false_nf = sum(map(refused, ins)) / (len(ins) or 1)
    return {
        "threshold": round(threshold, 4),
        "not_found_rate": round(nf, 2),
        "false_not_found_rate": round(false_nf, 2),
        "balanced_accuracy": round((nf + 1 - false_nf) / 2, 2),
    }


def calibrate(rows: list[dict]) -> dict:
    """Try every observed score as threshold; keep the best balanced accuracy.
    Ties go to the LOWEST threshold: refusing a real question is the costlier error for an ops team."""
    scores = sorted({r["gate_score"] for r in rows if r["gate_score"] is not None})
    if not scores:
        return {"threshold": None, "note": "no calibrated score in this mode (BM25 alone)"}
    candidates = [scores[0] - 1e-6] + scores
    return max((gate_metrics(rows, t) for t in candidates), key=lambda m: (m["balanced_accuracy"], -m["threshold"]))
