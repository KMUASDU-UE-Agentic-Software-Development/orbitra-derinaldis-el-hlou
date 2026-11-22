"""embeddings.py — text to vectors (PROVIDED).

The application computes the vectors and sends them with the documents: Elasticsearch stores
and searches them, the embedding model stays under our control (model, cost, cache).

Three providers, one interface:
    EMBED_PROVIDER=proxy  the course proxy (OpenAI-compatible), EMBED_MODEL, 1536 dims
    EMBED_PROVIDER=local  fastembed BAAI/bge-small-en-v1.5 on your CPU, 384 dims, no network
    EMBED_PROVIDER=none   no vectors: BM25 + rerank only (degraded mode)

Different dimensions = a different index: settings.alias adds a suffix for local vectors.
CachedEmbedder stores every vector by (model, dims, text hash): re-ingesting an unchanged
corpus costs zero tokens, and the teacher can ship a pre-computed cache of the corpus.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .settings import Settings

LOCAL_MODEL = "BAAI/bge-small-en-v1.5"
LOCAL_DIMS = 384


@dataclass
class Embedded:
    vectors: list[list[float]]
    tokens: int  # billed input tokens (0 when everything came from the cache)


class Embedder(Protocol):
    model: str
    dims: int

    def embed(self, texts: list[str]) -> Embedded: ...


class ProxyEmbedder:
    """Any OpenAI-compatible /v1/embeddings endpoint (the course LiteLLM proxy, Azure, Ollama...)."""

    def __init__(self, model: str, dims: int, batch_size: int = 64):
        from openai import OpenAI  # reads OPENAI_BASE_URL and OPENAI_API_KEY, like the agent

        self.client = OpenAI(max_retries=3, timeout=30)
        self.model, self.dims, self.batch_size = model, dims, batch_size

    def embed(self, texts: list[str]) -> Embedded:
        vectors, tokens = [], 0
        for start in range(0, len(texts), self.batch_size):
            response = self.client.embeddings.create(model=self.model, input=texts[start : start + self.batch_size])
            vectors += [d.embedding for d in sorted(response.data, key=lambda d: d.index)]
            tokens += response.usage.prompt_tokens if response.usage else 0
        if vectors and len(vectors[0]) != self.dims:
            raise ValueError(f"{self.model} returned {len(vectors[0])} dims, EMBED_DIMS={self.dims}: fix .env")
        return Embedded(vectors, tokens)


class LocalEmbedder:
    """Offline fallback: a small ONNX model on CPU (about 130 MB, downloaded once)."""

    def __init__(self):
        from fastembed import TextEmbedding

        self.model, self.dims = LOCAL_MODEL, LOCAL_DIMS
        self._model = TextEmbedding(model_name=LOCAL_MODEL)

    def embed(self, texts: list[str]) -> Embedded:
        return Embedded([v.tolist() for v in self._model.embed(texts)], 0)


class FakeEmbedder:
    """Deterministic hashed bag of words, for tests only: it sees shared words, not meaning."""

    def __init__(self, dims: int = 32):
        self.model, self.dims = "fake", dims

    def embed(self, texts: list[str]) -> Embedded:
        out = []
        for text in texts:
            vec = [0.0] * self.dims
            for word in re.findall(r"\w+", text.lower()):
                h = int(hashlib.md5(word.encode()).hexdigest(), 16)  # noqa: S324 - not security
                vec[h % self.dims] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return Embedded(out, sum(len(t.split()) for t in texts))


class CachedEmbedder:
    def __init__(self, inner: Embedder, path: Path):
        self.inner, self.model, self.dims, self.path = inner, inner.model, inner.dims, Path(path)
        self._cache: dict[str, list[float]] = {}
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    self._cache[row["k"]] = row["v"]

    def _key(self, text: str) -> str:
        return hashlib.sha256(f"{self.model}|{self.dims}|{text}".encode()).hexdigest()

    def embed(self, texts: list[str]) -> Embedded:
        keys = [self._key(t) for t in texts]
        missing = sorted({i for i, k in enumerate(keys) if k not in self._cache})
        tokens = 0
        if missing:
            result = self.inner.embed([texts[i] for i in missing])
            tokens = result.tokens
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                for i, vec in zip(missing, result.vectors):
                    self._cache[keys[i]] = vec
                    f.write(json.dumps({"k": keys[i], "v": vec}) + "\n")
        return Embedded([self._cache[k] for k in keys], tokens)


def make_embedder(settings: Settings) -> Embedder | None:
    if settings.embed_provider == "none":
        return None
    inner: Embedder = LocalEmbedder() if settings.embed_provider == "local" else ProxyEmbedder(
        settings.embed_model, settings.embed_dims
    )
    return CachedEmbedder(inner, settings.embed_cache)
