"""settings.py — every knob of the retrieval pipeline, read from .env (PROVIDED).

An evaluation run is only reproducible if its settings are written next to its results:
`as_dict()` returns them without secrets, and evaluate.py stores them in every trace.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path

from dotenv import load_dotenv

LAB_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(LAB_ROOT / ".env")

MODES = ("bm25", "vector", "hybrid", "hybrid_rerank")


def _get(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


VECTOR_INDEX_TYPES = {"hnsw", "int8_hnsw", "int4_hnsw", "bbq_hnsw"}


@dataclass(frozen=True)
class Settings:
    # --- where the documents are (DOCS_DIR: your own corpus, for teams on a personal topic)
    docs_dir: Path
    # --- Elasticsearch
    es_url: str
    es_username: str
    es_password: str
    es_api_key: str
    es_ca_certs: str
    team: str  # your team id: indices are orbitra-<team>-*
    # --- embeddings: proxy (course LiteLLM proxy) | local (fastembed, offline) | none
    embed_provider: str
    embed_model: str
    embed_dims: int
    embed_cache: Path
    # --- pipeline
    mode: str
    candidates: int  # results per retriever before fusion / rerank
    num_candidates: int  # HNSW candidates per shard
    rrf_k: int
    rerank_model: str
    gate_threshold: float
    # --- prices, USD per 1M tokens (from the proxy price list)
    price_chat_in: float
    price_chat_out: float
    price_embed: float
    # --- telemetry: none | elasticsearch (one trace document per agent run, see telemetry.py)
    telemetry: str = "none"
    # --- index: vector index type (lab 3 decision) and versions kept behind the alias (lab 1 decision)
    vector_index_type: str = "int8_hnsw"
    keep_versions: int = 2

    @property
    def traces_stream(self) -> str:
        """The team's data stream of agent traces (its index template is created by the teacher)."""
        return f"orbitra-{self.team}-traces"

    @property
    def alias(self) -> str:
        """What every reader queries. It points to exactly one versioned index."""
        suffix = "" if self.embed_provider == "proxy" else f"-{self.embed_provider}"
        return f"orbitra-{self.team}-chunks{suffix}"

    def index_name(self, version: int) -> str:
        return f"{self.alias}-v{version}"

    def as_dict(self) -> dict:
        hidden = {"es_password", "es_api_key"}
        return {k: ("***" if k in hidden and v else str(v)) for k, v in asdict(self).items()}


def load_settings(**overrides) -> Settings:
    docs = _get("DOCS_DIR", "docs")
    values = dict(
        docs_dir=(LAB_ROOT / docs).resolve() if not Path(docs).is_absolute() else Path(docs),
        es_url=_get("ES_URL", "https://localhost:9200"),
        es_username=_get("ES_USERNAME"),
        es_password=_get("ES_PASSWORD"),
        es_api_key=_get("ES_API_KEY"),
        es_ca_certs=_get("ES_CA_CERTS"),
        team=_get("ORBITRA_TEAM", "dev").lower(),
        embed_provider=_get("EMBED_PROVIDER", "proxy").lower(),
        embed_model=_get("EMBED_MODEL", "text-embedding-3-small"),
        embed_dims=int(_get("EMBED_DIMS", "1536")),
        embed_cache=LAB_ROOT / _get("EMBED_CACHE", "data/embeddings-cache.jsonl"),
        mode=_get("SEARCH_MODE", "hybrid_rerank"),
        candidates=int(_get("SEARCH_CANDIDATES", "30")),
        num_candidates=int(_get("SEARCH_NUM_CANDIDATES", "100")),
        rrf_k=int(_get("SEARCH_RRF_K", "60")),
        rerank_model=_get("RERANK_MODEL", "Xenova/ms-marco-MiniLM-L-6-v2"),
        gate_threshold=float(_get("GATE_THRESHOLD", "0.0")),
        price_chat_in=float(_get("PRICE_CHAT_IN_PER_1M", "0")),
        price_chat_out=float(_get("PRICE_CHAT_OUT_PER_1M", "0")),
        price_embed=float(_get("PRICE_EMBED_PER_1M", "0")),
        telemetry=_get("TELEMETRY", "none").lower(),
        vector_index_type=_get("VECTOR_INDEX_TYPE", "int8_hnsw"),
        keep_versions=int(_get("INDEX_KEEP_VERSIONS", "2")),
    )
    values.update(overrides)
    settings = Settings(**values)
    if settings.mode not in MODES:
        raise ValueError(f"SEARCH_MODE must be one of {MODES}, got {settings.mode!r}")
    if settings.embed_provider not in ("proxy", "local", "none"):
        raise ValueError("EMBED_PROVIDER must be proxy, local or none")
    if settings.vector_index_type not in VECTOR_INDEX_TYPES:
        raise ValueError(f"VECTOR_INDEX_TYPE must be one of {sorted(VECTOR_INDEX_TYPES)}")
    if settings.keep_versions < 1:
        raise ValueError("INDEX_KEEP_VERSIONS must be at least 1 (the live version)")
    if settings.telemetry not in ("none", "elasticsearch"):
        raise ValueError("TELEMETRY must be none or elasticsearch")
    if settings.num_candidates < settings.candidates:
        raise ValueError("SEARCH_NUM_CANDIDATES must be >= SEARCH_CANDIDATES (kNN needs num_candidates >= k)")
    return settings
