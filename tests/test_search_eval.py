"""Session 6, lab step 5 and the evaluation set: cost, metrics, gate calibration, questions."""

from __future__ import annotations

import json
from pathlib import Path

from orbitra.search.cost import QuestionUsage, cost_usd, per_thousand
from orbitra.search.metrics import calibrate, gate_metrics, percentile, retrieval_metrics

ROOT = Path(__file__).resolve().parents[1]


def test_cost_sums_every_turn_and_the_embeddings():
    usage = QuestionUsage(model_calls=3, input_tokens=6_000, output_tokens=400, embed_tokens=50)
    expected = (6_000 * 0.4 + 400 * 1.6 + 50 * 0.02) / 1e6
    assert abs(cost_usd(usage, 0.4, 1.6, 0.02) - expected) < 1e-12
    assert per_thousand([0.001, 0.003]) == 2.0


def test_percentile_is_nearest_rank():
    assert percentile(list(range(1, 101)), 95) == 95
    assert percentile([], 95) == 0.0


def test_retrieval_metrics():
    rows = [
        {"answerable": True, "expected_docs": ["a"], "docs": ["a", "b"], "ms": 10},
        {"answerable": True, "expected_docs": ["a"], "docs": ["b", "a"], "ms": 30},
        {"answerable": False, "expected_docs": [], "docs": ["b"], "ms": 20},
    ]
    m = retrieval_metrics(rows)
    assert m["hit@1"] == 0.5 and m["mrr@10"] == 0.75 and m["recall@5"] == 1.0


def test_calibration_separates_answerable_from_unanswerable():
    rows = [{"answerable": True, "gate_score": s} for s in (2.0, 3.5, 1.2)]
    rows += [{"answerable": False, "gate_score": s} for s in (-4.0, -1.0)]
    best = calibrate(rows)
    assert best["balanced_accuracy"] == 1.0 and -1.0 < best["threshold"] <= 1.2
    assert gate_metrics(rows, best["threshold"])["false_not_found_rate"] == 0.0


def test_question_set_matches_the_corpus():
    questions = json.loads((ROOT / "eval" / "retrieval_questions.json").read_text(encoding="utf-8"))
    docs = {p.name for p in (ROOT / "docs").glob("*.md")}
    assert [q["id"] for q in questions][:8] == [f"Q{i}" for i in range(1, 9)]  # session 4-5 ids kept
    assert len({q["id"] for q in questions}) == len(questions)
    for q in questions:
        assert set(q["expected_docs"]) <= docs, q["id"]
        assert q["answerable"] == bool(q["expected_docs"]), q["id"]
    assert sum(not q["answerable"] for q in questions) >= 5
