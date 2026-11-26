"""chunking.py — from Markdown files to chunks (PROVIDED).

Same cut as the in-memory baseline (one chunk per '##' section), so the comparison
memory BM25 vs Elasticsearch measures the search, not the chunking. Three additions:

- sanitize(): HTML comments are removed before indexing. A human reading the rendered page
  never sees them, so nothing in them is documentation; they are a classic hiding place for
  injected instructions (Q6, docs/vendor-notes.md).
- a deterministic chunk_id (file + section position): re-ingesting overwrites, never duplicates.
- a contextual header (document title > section) prepended to the text that is embedded.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    source: str  # file name: the agent cites file names, never chunk ids
    title: str
    section: str
    text: str

    @property
    def embed_text(self) -> str:
        return f"{self.title} > {self.section}\n\n{self.text}"

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.embed_text.encode("utf-8")).hexdigest()


def sanitize(markdown: str) -> str:
    """Remove what a human reader would not see."""
    return HTML_COMMENT.sub("", markdown)


def chunk_markdown(source: str, markdown: str) -> list[Chunk]:
    title, section, buf, raw = source, "Introduction", [], []
    for line in sanitize(markdown).splitlines():
        if line.startswith("# ") and title == source:
            title = line[2:].strip()
        elif line.startswith("## "):
            raw.append((section, "\n".join(buf).strip()))
            section, buf = line[3:].strip(), []
        else:
            buf.append(line)
    raw.append((section, "\n".join(buf).strip()))
    chunks = []
    for position, (sec, text) in enumerate(raw):
        if not text:
            continue
        chunk_id = hashlib.sha1(f"{source}|{position}".encode(), usedforsecurity=False).hexdigest()[:16]
        chunks.append(Chunk(chunk_id, source, title, sec, text))
    return chunks


def load_corpus(docs_dir: Path) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(Path(docs_dir).glob("*.md")):
        chunks.extend(chunk_markdown(path.name, path.read_text(encoding="utf-8")))
    return chunks
