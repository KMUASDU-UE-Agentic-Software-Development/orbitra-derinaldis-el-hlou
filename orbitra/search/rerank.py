"""rerank.py — second stage: read the question and each candidate together (LAB STEP 4).

Retrievers score the question and a chunk separately. A cross-encoder reads them together:
far more accurate, far more expensive, so it only sees the top candidates. Here: a small ONNX
model on CPU (fastembed), called from Python.
Its score is a logit (higher = more relevant), not a probability: it is the score the
not-found gate is calibrated on.
"""

from __future__ import annotations

import re


class CrossEncoderReranker:
    def __init__(self, model_name: str):
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.model_name = model_name
        self._encoder = TextCrossEncoder(model_name=model_name)

    def rerank(self, question: str, hits: list[dict], top_n: int) -> list[dict]:
        if not hits:
            return []
        documents = [f"{h['section']}\n{h['text']}" for h in hits]
        scores = [float(s) for s in self._encoder.rerank(question, documents)]
        out = [
            {**h, "score": s, "scores": {**h.get("scores", {}), "rerank": s}}
            for h, s in zip(hits, scores, strict=True)
        ]
        return sorted(out, key=lambda h: h["score"], reverse=True)[:top_n]


class FakeReranker:
    """For tests: share of the question's words found in the candidate (0..1)."""

    def rerank(self, question: str, hits: list[dict], top_n: int) -> list[dict]:
        q = set(re.findall(r"\w+", question.lower()))
        out = []
        for h in hits:
            words = set(re.findall(r"\w+", f"{h['section']} {h['text']}".lower()))
            s = len(q & words) / (len(q) or 1)
            out.append({**h, "score": s, "scores": {**h.get("scores", {}), "rerank": s}})
        return sorted(out, key=lambda h: h["score"], reverse=True)[:top_n]
