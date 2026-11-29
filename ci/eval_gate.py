"""eval_gate.py — offline retrieval-eval gate for CI (Feature 9, specs/containers-ci-cd.md).

Runs the retrieval evaluation in memory mode only (pure-Python BM25 of orbitra/agent/rag_index.py:
no model, no embeddings, no Elasticsearch, no network) and compares it with a committed baseline.

    python -m ci.eval_gate                      # exit 0 OK, 1 regression, 2 baseline/question-set problem
    python -m ci.eval_gate --update-baseline    # (re)write the baseline; commit it in a reviewed change

The baseline is never raised automatically: an improvement passes, and raising the bar is a deliberate
`--update-baseline` whose diff is the review point.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BASELINE = Path("eval/baseline/retrieval_memory.json")
DEFAULT_QUESTIONS = Path("eval/retrieval_questions.json")
MODE = "memory"
LATENCY_KEYS = {"p50_ms", "p95_ms"}  # machine-dependent: measured, never gated
FIX = "re-run `python -m ci.eval_gate --update-baseline` and commit the new baseline"

EXIT_OK, EXIT_REGRESSION, EXIT_INVALID = 0, 1, 2


class GateError(Exception):
    """A problem that makes the comparison meaningless (exit 2)."""


def _resolve(path: Path) -> Path:
    return path if path.is_absolute() else ROOT / path


def _display(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def questions_sha256(raw: bytes) -> str:
    """SHA-256 of the questions file with CRLF normalised to LF (same value on Windows and Linux checkouts)."""
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def load_questions(path: Path) -> tuple[list[dict], str]:
    try:
        raw = path.read_bytes()
        questions = json.loads(raw.decode("utf-8"))
    except FileNotFoundError as exc:
        raise GateError(f"questions file not found: {_display(path)}") from exc
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GateError(f"questions file unreadable or invalid JSON: {_display(path)} ({exc})") from exc
    if not isinstance(questions, list) or not questions or not all(isinstance(q, dict) for q in questions):
        raise GateError(f"questions file must be a non-empty JSON list of objects: {_display(path)}")
    return questions, questions_sha256(raw)


def measure(questions: list[dict]) -> dict:
    """Current memory-mode metrics, latency removed. Imported lazily so `--help` stays instant."""
    from orbitra.search.evaluate import run_retrieval

    report = run_retrieval(questions, [MODE], do_calibrate=False)
    metrics = {k: v for k, v in report["retrieval"][MODE].items() if k not in LATENCY_KEYS}
    return {"metrics": metrics, "recall@5_by_category": dict(report["by_category"][MODE])}


def build_baseline(questions_path: Path, questions: list[dict], sha: str, current: dict) -> dict:
    return {
        "mode": MODE,
        "questions_file": _display(questions_path),
        "questions_sha256": sha,
        "n_questions": len(questions),
        "metrics": current["metrics"],
        "recall@5_by_category": current["recall@5_by_category"],
    }


def dump(baseline: dict) -> str:
    return json.dumps(baseline, indent=2, sort_keys=True) + "\n"


def load_baseline(path: Path) -> dict:
    try:
        baseline = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise GateError(f"baseline not found: {_display(path)}; {FIX}") from exc
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GateError(f"baseline unreadable or invalid JSON: {_display(path)} ({exc}); {FIX}") from exc
    ok = (
        isinstance(baseline, dict)
        and baseline.get("mode") == MODE
        and isinstance(baseline.get("questions_sha256"), str)
        and isinstance(baseline.get("metrics"), dict)
        and isinstance(baseline.get("recall@5_by_category"), dict)
    )
    if not ok:
        raise GateError(
            f"baseline has an unexpected shape (needs mode={MODE!r}, questions_sha256, metrics, "
            f"recall@5_by_category): {_display(path)}; {FIX}"
        )
    return baseline


def _flatten(section: dict) -> dict[str, float]:
    flat = {name: value for name, value in section["metrics"].items()}
    flat.update({f"recall@5[{cat}]": value for cat, value in section["recall@5_by_category"].items()})
    return flat


def compare(baseline: dict, current: dict, tolerance: float) -> tuple[list[tuple], list[str]]:
    """Rows (metric, baseline, current, delta, status) and the names of regressed metrics.

    Raises GateError when a metric or category of the baseline is missing from the current run.
    """
    base, cur = _flatten(baseline), _flatten(current)
    missing = sorted(set(base) - set(cur))
    if missing:
        raise GateError(f"gated metric(s) missing from the current run: {', '.join(missing)}; {FIX}")
    rows, regressions = [], []
    for name, b in base.items():
        c = cur[name]
        delta = round(c - b, 4)
        ok = delta >= -tolerance - 1e-9
        rows.append((name, b, c, delta, "OK" if ok else "REGRESSION"))
        if not ok:
            regressions.append(name)
    for name in sorted(set(cur) - set(base)):
        rows.append((name, None, cur[name], None, "NEW"))
    return rows, regressions


def _fmt(value: float | None, signed: bool = False) -> str:
    if value is None:
        return "-"
    return f"{value:+.2f}" if signed else f"{value:.2f}"


def table(rows: list[tuple]) -> str:
    lines = ["| metric | baseline | current | delta | status |", "|---|---|---|---|---|"]
    lines += [f"| {n} | {_fmt(b)} | {_fmt(c)} | {_fmt(d, signed=True)} | {s} |" for n, b, c, d, s in rows]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline retrieval-eval gate (memory mode) against a baseline")
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    parser.add_argument("--tolerance", type=float, default=0.01)
    parser.add_argument("--update-baseline", action="store_true", help="write the baseline from the current run")
    args = parser.parse_args(argv)
    baseline_path, questions_path = _resolve(args.baseline), _resolve(args.questions)

    try:
        questions, sha = load_questions(questions_path)
        if args.update_baseline:
            text = dump(build_baseline(questions_path, questions, sha, measure(questions)))
            baseline_path.parent.mkdir(parents=True, exist_ok=True)
            with baseline_path.open("w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            print(f"baseline written: {_display(baseline_path)}\n{text}", end="")
            return EXIT_OK
        baseline = load_baseline(baseline_path)
        if baseline["questions_sha256"] != sha:
            raise GateError(
                f"question set changed: SHA-256 of {_display(questions_path)} differs from the one in "
                f"{_display(baseline_path)}; {FIX}"
            )
        rows, regressions = compare(baseline, measure(questions), args.tolerance)
    except GateError as exc:
        print(f"eval gate error: {exc}", file=sys.stderr)
        return EXIT_INVALID

    print(f"Retrieval eval gate - mode={MODE}, {len(questions)} questions, tolerance {args.tolerance}\n")
    print(table(rows))
    if regressions:
        print(f"\nREGRESSION in {len(regressions)} metric(s): {', '.join(regressions)}")
        return EXIT_REGRESSION
    print("\nOK: no gated metric below baseline - tolerance")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
