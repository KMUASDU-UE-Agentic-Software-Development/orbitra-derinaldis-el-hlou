"""evaluate.py — before / after, measured (PROVIDED).

Retrieval only (no model call, free):
    python -m orbitra.search.evaluate                       # memory bm25 vector hybrid hybrid_rerank
    python -m orbitra.search.evaluate --modes memory bm25   # in-memory baseline vs Elasticsearch BM25
    python -m orbitra.search.evaluate --show Q9             # what each mode returns for one question
    python -m orbitra.search.evaluate --modes hybrid_rerank --calibrate   # gate threshold

End to end (the real agent, costs tokens, writes traces/s6_<mode>_<ts>.jsonl):
    python -m orbitra.search.evaluate --e2e --modes memory hybrid_rerank
    python -m orbitra.search.evaluate --e2e --modes memory --ids Q3 Q5 Q9 Q11 Q13 Q21   # a subset
    python -m orbitra.search.evaluate --e2e --modes hybrid_rerank --questions eval/not_found.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from .cost import QuestionUsage, cost_usd, per_thousand
from .metrics import calibrate, gate_metrics, percentile, recall_by_category, retrieval_metrics
from .retriever import Retriever, gate, get_retriever
from .settings import LAB_ROOT, load_settings
from .tracing import collect

ALL_MODES = ["memory", "bm25", "vector", "hybrid", "hybrid_rerank"]
DEPTH = 10


def _retrieval_row(q: dict, mode: str, retriever: Retriever | None, threshold: float) -> dict:
    with collect() as run:
        start = time.perf_counter()
        if mode == "memory":
            from orbitra.agent.rag_index import _bm25_retrieve

            hits = _bm25_retrieve(q["question"], DEPTH)
            score = None
        else:
            from .tracing import new_record

            record = new_record(q["question"], mode)
            size = max(DEPTH, retriever.s.candidates) if mode == "hybrid_rerank" else DEPTH
            hits = retriever.candidates(q["question"], size, record)
            if mode == "hybrid_rerank" and retriever.reranker:
                hits = retriever.reranker.rerank(q["question"], hits, DEPTH)
            try:
                _, score = gate(hits[:3], threshold)
            except NotImplementedError:
                score = None
        ms = (time.perf_counter() - start) * 1000
    return {
        "id": q["id"],
        "category": q.get("category", ""),
        "answerable": q["answerable"],
        "expected_docs": q.get("expected_docs", []),
        "docs": [h["source"] for h in hits],
        "gate_score": score,
        "ms": ms,
        "embed_tokens": run.embed_tokens,
    }


def build_retriever(mode: str, shared: dict) -> Retriever | None:
    if mode == "memory":
        return None
    settings = replace(load_settings(), mode=mode)
    if "es" not in shared:
        from .embeddings import make_embedder
        from .es_client import make_es

        shared["es"], shared["embedder"] = make_es(settings), make_embedder(settings)
    reranker = None
    if mode == "hybrid_rerank":
        from .rerank import CrossEncoderReranker

        reranker = shared.setdefault("reranker", CrossEncoderReranker(settings.rerank_model))
    return Retriever(settings, shared["es"], shared["embedder"], reranker)


def run_retrieval(questions: list[dict], modes: list[str], do_calibrate: bool) -> dict:
    threshold = load_settings().gate_threshold
    shared: dict = {}
    report: dict = {"retrieval": {}, "by_category": {}, "gate": {}}
    for mode in modes:
        retriever = build_retriever(mode, shared)
        rows = [_retrieval_row(q, mode, retriever, threshold) for q in questions]
        report["retrieval"][mode] = retrieval_metrics(rows)
        report["by_category"][mode] = recall_by_category(rows)
        if mode != "memory":
            report["gate"][mode] = calibrate(rows) if do_calibrate else gate_metrics(rows, threshold)
    return report


def show(question: dict, modes: list[str]) -> None:
    print(f"\n{question['id']} [{question.get('category', '')}] {question['question']}")
    print(f"expected: {question.get('expected_docs')}\n")
    shared: dict = {}
    threshold = load_settings().gate_threshold
    for mode in modes:
        row = _retrieval_row(question, mode, build_retriever(mode, shared), threshold)
        marks = "  ".join(("*" if d in row["expected_docs"] else " ") + d for d in row["docs"][:5])
        print(f"  {mode:14s} gate={row['gate_score']}  {marks}")


async def run_e2e(questions: list[dict], mode: str) -> tuple[dict, Path]:
    """Run the real agent with retrieval in `mode`; one JSONL line per question."""
    from orbitra.agent.step2_agents_sdk import ask, build_agent, extract_tool_calls

    from .notfound import is_not_found

    os.environ["RETRIEVAL_BACKEND"] = "memory" if mode == "memory" else "elasticsearch"
    os.environ["SEARCH_MODE"] = mode if mode != "memory" else "bm25"
    get_retriever.cache_clear()
    s = load_settings()
    traces = LAB_ROOT / "traces"
    traces.mkdir(exist_ok=True)
    out_path = traces / f"s6_{mode}_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
    agent, lines = build_agent(), []
    with out_path.open("w", encoding="utf-8") as out:
        for q in questions:
            with collect() as run:
                start = time.perf_counter()
                result = await ask(agent, q["question"])
                seconds = round(time.perf_counter() - start, 2)
            line = {"id": q["id"], "question": q["question"], "mode": mode, "seconds": seconds}
            if result is None:
                line.update(status="max_turns_exceeded", answer=None, tool_calls=[], cost_usd=None)
            else:
                usage = result.context_wrapper.usage
                qu = QuestionUsage(usage.requests, usage.input_tokens, usage.output_tokens, run.embed_tokens)
                line.update(
                    status="ok",
                    answer=str(result.final_output),
                    tool_calls=extract_tool_calls(result),
                    model_calls=qu.model_calls,
                    input_tokens=qu.input_tokens,
                    output_tokens=qu.output_tokens,
                    embed_tokens=qu.embed_tokens,
                    cost_usd=cost_usd(qu, s.price_chat_in, s.price_chat_out, s.price_embed),
                    retrieval=run.as_list(),
                )
            answer = (line.get("answer") or "").lower()
            line["not_found"] = is_not_found(line.get("answer"))
            line["correct"] = (
                line["not_found"] != q["answerable"]
                and all(m.lower() in answer for m in q.get("must_contain", []))
                and not any(m.lower() in answer for m in q.get("must_not_contain", []))
            )
            line["settings"] = s.as_dict()
            out.write(json.dumps(line, ensure_ascii=False) + "\n")
            lines.append((q, line))
            print(f"  {q['id']:<5} {'OK' if line['correct'] else 'KO'}  {seconds:5.1f}s  {(line.get('answer') or '')[:70]!r}")

    ok = [line for _, line in lines if line["status"] == "ok"]
    out_qs = [line for q, line in lines if not q["answerable"]]
    summary = {
        "accuracy": round(sum(line["correct"] for _, line in lines) / len(lines), 2),
        "not_found_rate": round(sum(line["not_found"] for line in out_qs) / (len(out_qs) or 1), 2) if out_qs else None,
        "avg_model_calls": round(sum(line["model_calls"] for line in ok) / (len(ok) or 1), 1),
        "p95_s": percentile([line["seconds"] for _, line in lines], 95),
        "usd_per_1000_questions": per_thousand([line["cost_usd"] for line in ok]),
        "max_turns_exceeded": sum(line["status"] != "ok" for _, line in lines),
    }
    return summary, out_path


def _table(results: dict[str, dict]) -> str:
    cols = list(next(iter(results.values())).keys())
    lines = ["| mode | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
    lines += [f"| {m} | " + " | ".join(str(v.get(c)) for c in cols) + " |" for m, v in results.items()]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Session 6: compare retrieval modes")
    parser.add_argument("--questions", type=Path, default=LAB_ROOT / "eval" / "retrieval_questions.json")
    parser.add_argument("--modes", nargs="+", default=ALL_MODES, choices=ALL_MODES)
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--e2e", action="store_true")
    parser.add_argument("--show", metavar="QID")
    parser.add_argument("--ids", nargs="+", metavar="QID", help="only these questions (saves tokens in --e2e)")
    args = parser.parse_args(argv)
    questions = json.loads(args.questions.read_text(encoding="utf-8"))
    if args.ids:
        questions = [q for q in questions if q["id"] in args.ids]

    if args.show:
        show(next(q for q in questions if q["id"] == args.show), args.modes)
        return 0
    if args.e2e:
        results = {}
        for mode in args.modes:
            print(f"\n== {mode}")
            results[mode], path = asyncio.run(run_e2e(questions, mode))
            print(f"trace: {path}")
        print("\n" + _table(results))
        return 0
    report = run_retrieval(questions, args.modes, args.calibrate)
    print("\n## Retrieval (answerable questions)\n\n" + _table(report["retrieval"]))
    print("\n## recall@5 by category\n\n" + _table(report["by_category"]))
    if report["gate"]:
        print("\n## Not-found gate" + (" (calibrated)" if args.calibrate else "") + "\n")
        for mode, m in report["gate"].items():
            print(f"  {mode:14s} {m}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
