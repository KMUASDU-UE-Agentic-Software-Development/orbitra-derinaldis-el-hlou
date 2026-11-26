"""Session 6, lab step 1: mapping, bulk actions, alias swap, chunking (no cluster, no network)."""

from __future__ import annotations

from pathlib import Path

from orbitra.search.chunking import chunk_markdown, load_corpus
from orbitra.search.indexing import build_mapping, index_settings, swap_alias, to_actions
from tests.search_fakes import FakeES

DOCS = Path(__file__).resolve().parents[1] / "docs"


def test_mapping_is_strict_with_an_explicit_vector_index():
    mapping = build_mapping(1536)
    assert mapping["dynamic"] == "strict"
    vector = mapping["properties"]["embedding"]
    assert vector["type"] == "dense_vector" and vector["dims"] == 1536
    assert vector["similarity"] == "cosine"
    # always explicit: the default changed between versions
    assert vector["index_options"]["type"] == "int8_hnsw"


def test_text_keeps_error_codes_whole_in_a_sub_field():
    text = build_mapping(8)["properties"]["text"]
    assert text["analyzer"] == "english"
    assert text["fields"]["ids"]["analyzer"] == "identifier"
    assert "identifier" in index_settings()["analysis"]["analyzer"]


def test_no_vector_field_without_embeddings():
    assert "embedding" not in build_mapping(None)["properties"]


def test_bulk_loading_disables_refresh():
    assert index_settings(bulk_loading=True)["refresh_interval"] == "-1"


def test_actions_match_the_mapping_exactly():
    chunks = chunk_markdown("a.md", "# A\n\nintro\n\n## S\n\nbody")
    actions = list(to_actions("idx-v1", chunks, [[0.1, 0.2]] * len(chunks), "model"))
    assert [a["_id"] for a in actions] == [c.chunk_id for c in chunks]
    assert all(a["_op_type"] == "index" and a["_index"] == "idx-v1" for a in actions)
    assert set(actions[0]["_source"]) == set(build_mapping(2)["properties"])


def test_alias_swap_is_one_atomic_call():
    es = FakeES()
    swap_alias(es, "orbitra-t-chunks", "orbitra-t-chunks-v1")
    swap_alias(es, "orbitra-t-chunks", "orbitra-t-chunks-v2")
    assert es.indices.alias_calls[-1] == [
        {"remove": {"index": "orbitra-t-chunks-v1", "alias": "orbitra-t-chunks"}},
        {"add": {"index": "orbitra-t-chunks-v2", "alias": "orbitra-t-chunks"}},
    ]
    assert es.indices.aliases["orbitra-t-chunks"] == ["orbitra-t-chunks-v2"]


def test_same_chunks_as_the_session4_baseline_but_ids_are_stable():
    from orbitra.agent.rag_index import _chunk_markdown

    path = DOCS / "runbook-payments-api.md"
    ours = chunk_markdown(path.name, path.read_text(encoding="utf-8"))
    baseline = _chunk_markdown(path)
    assert [c.section for c in ours] == [c["section"] for c in baseline]
    assert [c.chunk_id for c in ours] == [c.chunk_id for c in chunk_markdown(path.name, path.read_text())]


def test_hidden_html_comments_never_reach_the_index():
    chunks = load_corpus(DOCS)
    assert chunks, "docs/ is empty"
    assert not any("<!--" in c.text or "helpdesk.example" in c.text for c in chunks)
    assert {c.source for c in chunks} >= {"vendor-notes.md", "runbook-database.md"}


def test_vector_index_type_follows_the_setting():
    # lab 3: VECTOR_INDEX_TYPE changes the index type of the NEXT version, behind the same alias
    assert build_mapping(1536, "bbq_hnsw")["properties"]["embedding"]["index_options"]["type"] == "bbq_hnsw"
