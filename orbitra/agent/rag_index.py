"""
rag_index.py — Ranked retrieval over docs/ (PROVIDED, nothing to change).

Session 6: this in-memory BM25 is now the BASELINE. With RETRIEVAL_BACKEND=elasticsearch in
.env, retrieve() is served by orbitra.search (BM25 + kNN + RRF + rerank + not-found gate),
behind the very same interface: the agent, its tools and its instructions do not change.

The agent only needs ONE function:

    retrieve(query: str, k: int) -> list[dict(source, section, text, score)]

Behind it: a small BM25 index over the Markdown documents of docs/, one chunk
per "##" section, pure Python. No embeddings, no external service. Lexical
ranking is a strong baseline; production RAG (embeddings, hybrid search) comes
in session 6 with Elasticsearch, behind the same interface.
"""

from __future__ import annotations

import math
import os
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

_LAB_ROOT = Path(__file__).resolve().parents[2]
# DOCS_DIR: another corpus for teams working on their own topic (default: docs/)
DOCS_DIR = (_LAB_ROOT / os.getenv("DOCS_DIR", "docs")).resolve()
_TOKEN = re.compile(r"[a-z0-9]+(?:[-\.][a-z0-9]+)*")
_STOPWORDS = set(
    "a an and are as at be by can do does for from has have how i if in is it its of on or our "
    "should that the their them then there this to up us was we what when where which who why "
    "will with within you your".split()
)


def _tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOPWORDS]


def _chunk_markdown(path: Path) -> list[dict]:
    """One chunk per '##' section (the title section keeps the intro)."""
    chunks, section, buf = [], "Introduction", []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            if "".join(buf).strip():
                chunks.append({"source": path.name, "section": section, "text": "\n".join(buf).strip()})
            section, buf = line[3:].strip(), []
        else:
            buf.append(line)
    if "".join(buf).strip():
        chunks.append({"source": path.name, "section": section, "text": "\n".join(buf).strip()})
    return chunks


@lru_cache(maxsize=1)
def _index():
    chunks = [c for p in sorted(DOCS_DIR.glob("*.md")) for c in _chunk_markdown(p)]
    tokenized = [_tokenize(f"{c['section']} {c['text']}") for c in chunks]
    df = Counter(t for toks in tokenized for t in set(toks))
    avgdl = sum(map(len, tokenized)) / max(1, len(tokenized))
    return chunks, tokenized, df, avgdl


def _bm25_retrieve(query: str, k: int, k1: float = 1.5, b: float = 0.75) -> list[dict]:
    chunks, tokenized, df, avgdl = _index()
    n = len(chunks)
    q = _tokenize(query)
    scored = []
    for chunk, toks in zip(chunks, tokenized):
        tf = Counter(toks)
        score = 0.0
        for term in q:
            if term not in tf:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            score += idf * tf[term] * (k1 + 1) / (tf[term] + k1 * (1 - b + b * len(toks) / avgdl))
        if score > 0:
            scored.append({**chunk, "score": score})
    return sorted(scored, key=lambda c: c["score"], reverse=True)[:k]


def retrieve(query: str, k: int = 3) -> list[dict]:
    if os.getenv("RETRIEVAL_BACKEND", "memory").strip().lower() == "elasticsearch":
        from orbitra.search import retrieve as production_retrieve

        return production_retrieve(query, k)
    return _bm25_retrieve(query, k)
