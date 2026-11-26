"""ingest.py — build a new index version from DOCS_DIR and move the alias to it (PROVIDED CLI).

    python -m orbitra.search.ingest --dry-run     # chunks per document, nothing written
    python -m orbitra.search.ingest               # orbitra-<team>-chunks-vN, then alias swap
    python -m orbitra.search.ingest --rollback    # alias back to the previous version
"""

from __future__ import annotations

import argparse
from collections import Counter

from .chunking import load_corpus
from .embeddings import make_embedder
from .es_client import cluster_info, make_es
from .indexing import ingest, rollback
from .settings import load_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Index DOCS_DIR into Elasticsearch")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args(argv)

    settings = load_settings()
    chunks = load_corpus(settings.docs_dir)
    per_doc = Counter(c.source for c in chunks)
    print(f"{len(chunks)} chunks from {len(per_doc)} documents in {settings.docs_dir}")
    for name, n in sorted(per_doc.items()):
        print(f"  {n:3d}  {name}")
    if args.dry_run:
        return 0

    es = make_es(settings)
    print("Cluster:", cluster_info(es), "| alias:", settings.alias)
    if args.rollback:
        print("Alias now on", rollback(es, settings.alias))
        return 0
    report = ingest(es, chunks, make_embedder(settings), settings.alias,
                    keep=settings.keep_versions, index_type=settings.vector_index_type)
    print(f"Vector index type: {settings.vector_index_type} | versions kept: {settings.keep_versions}")
    print(f"Done: {report['chunks']} chunks in {report['index']}, {report['embed_tokens']} embedding tokens billed")
    if report["deleted"]:
        print("Deleted old versions:", ", ".join(report["deleted"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
