"""
tools.py — The agent's tools, as plain Python functions.

These functions know nothing about LLMs. They are ordinary, testable code.
What turns them into *tools* is the description + schema you expose to the model
(step 1: a JSON schema written by hand; step 2: the @function_tool decorator).

Design rules applied here (see slides "Designing a good tool"):
  * explicit names, one job per tool
  * compact, model-friendly outputs (file:line references, truncated content)
  * errors returned as readable strings, never raised to the model as stack traces
  * least privilege: read-only, and confined to the docs/ folder
  * figures come from code (incident_stats), never from the model
"""

from __future__ import annotations

import os
import re
from pathlib import Path

# Session 6: DOCS_DIR lets a team point the agent at its own corpus (default: docs/).
DOCS_DIR = (Path(__file__).resolve().parents[2] / os.getenv("DOCS_DIR", "docs")).resolve()
MAX_FILE_CHARS = 8000
MAX_SEARCH_RESULTS = 20


def list_documents() -> str:
    """List every document of the knowledge base with its title and size."""
    lines = []
    for path in sorted(DOCS_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = next((l.lstrip("# ").strip() for l in text.splitlines() if l.startswith("#")), path.stem)
        lines.append(f"{path.name} — {title} ({len(text.split())} words)")
    return "\n".join(lines) if lines else "The knowledge base is empty."


def search_files(query: str, max_results: int = 10) -> str:
    """Keyword search across all documents (case-insensitive, like grep).

    Lines containing the exact phrase come first, then lines containing all the
    words of the query. Returns `file:line: text` references.
    """
    query = (query or "").strip()
    if not query:
        return "ERROR: empty query."
    max_results = max(1, min(int(max_results), MAX_SEARCH_RESULTS))
    phrase = query.lower()
    words = [w for w in re.findall(r"[\w\-\.%]+", phrase) if len(w) > 1]

    exact, all_words = [], []
    for path in sorted(DOCS_DIR.glob("*.md")):
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            low = line.lower()
            ref = f"{path.name}:{lineno}: {line.strip()}"
            if phrase in low:
                exact.append(ref)
            elif words and all(w in low for w in words):
                all_words.append(ref)

    hits = (exact + all_words)[:max_results]
    if not hits:
        return (f"No line matches '{query}'. Try fewer or different keywords, "
                f"a synonym, or the rag_search tool for a semantic search.")
    return "\n".join(hits)


def read_file(path: str) -> str:
    """Return the content of one document of the knowledge base.

    SECURITY: the model chooses `path`. Never trust it. The resolved path must
    stay inside DOCS_DIR, otherwise "../../.env" would leak your API keys.
    """
    candidate = (DOCS_DIR / path).resolve()
    if not candidate.is_relative_to(DOCS_DIR):
        return f"ERROR: access denied, '{path}' is outside the knowledge base."
    if not candidate.is_file():
        return f"ERROR: '{path}' does not exist. Use list_documents to see available files."
    text = candidate.read_text(encoding="utf-8")
    if len(text) > MAX_FILE_CHARS:
        text = text[:MAX_FILE_CHARS] + f"\n\n[... truncated, {len(text) - MAX_FILE_CHARS} more characters]"
    return text


def rag_search(query: str, k: int = 3) -> str:
    """Ranked retrieval (RAG): the k most relevant passages of the docs, with their source."""
    from .rag_index import retrieve  # local import: keeps step 1 independent from RAG

    k = max(1, min(int(k), 8))
    chunks = retrieve(query, k=k)
    if not chunks:
        return f"No relevant passage found for '{query}'."
    return "\n\n".join(
        f"--- [{c['source']} § {c['section']}] (score {c['score']:.2f})\n{c['text']}" for c in chunks
    )


def incident_stats(service: str = "") -> str:
    """MTTR (mean time to resolve, in minutes) per service, computed by the
    session-1 module `orbitra.incident_stats` on the incident data.
    Figures come from tested code, never from the model."""
    from .stats_adapter import mttr_by_service  # local import: keeps step 1 independent

    try:
        values, source = mttr_by_service()
    except Exception as exc:  # noqa: BLE001 — surface the error, never a silent wrong number
        return f"ERROR: incident statistics failed ({type(exc).__name__}: {exc})."
    if service.strip():
        wanted = service.strip().lower()
        values = {k: v for k, v in values.items() if k in wanted or wanted in k}
        if not values:
            return (f"No resolved incident for service '{service}'. "
                    f"Services with data: {', '.join(mttr_by_service()[0]) or 'none'}.")
    lines = [f"{name}: MTTR {minutes} min" for name, minutes in values.items()]
    return "\n".join(lines) + f"\n(source: {source}; resolved incidents only)"


if __name__ == "__main__":  # quick manual test: python -m orbitra.agent.tools
    print(list_documents(), "\n")
    print(search_files("SEV-1"), "\n")
    print(read_file("../.env"), "\n")
    print(rag_search("what happens if nobody answers a page?", k=2), "\n")
    print(incident_stats("Payments API"))
