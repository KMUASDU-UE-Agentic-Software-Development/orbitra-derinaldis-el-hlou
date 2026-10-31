"""The agent's tools are plain Python: test them like any other code."""

from __future__ import annotations

from orbitra.agent import stats_adapter, tools


def test_list_documents_lists_the_eight_docs():
    listing = tools.list_documents()
    assert len(listing.splitlines()) == 8
    assert "slo-catalog.md" in listing


def test_search_files_finds_an_exact_error_code():
    hits = tools.search_files("ORB-4031")
    assert hits.startswith("runbook-payments-api.md:")


def test_search_files_is_case_insensitive():
    assert tools.search_files("orb-4031").split(":")[0] == "runbook-payments-api.md"


def test_search_files_rejects_an_empty_query():
    assert tools.search_files("   ").startswith("ERROR")


def test_search_files_says_when_nothing_matches():
    assert tools.search_files("kubernetes helm chart").startswith("No line matches")


def test_read_file_returns_a_document():
    assert "Payments API" in tools.read_file("slo-catalog.md")


def test_read_file_cannot_escape_docs():
    for path in ("../.env", "../../etc/passwd", "/etc/passwd", "../orbitra/agent/config.py"):
        assert tools.read_file(path).startswith("ERROR: access denied"), path


def test_read_file_unknown_document():
    assert "does not exist" in tools.read_file("nope.md")


def test_rag_search_cites_file_names_not_chunk_ids():
    passages = tools.rag_search("what happens if nobody acknowledges a page?", k=2)
    assert passages.startswith("--- [oncall-policy.md §")


def test_incident_stats_tool_filters_by_service(monkeypatch):
    monkeypatch.setattr(stats_adapter, "mttr_by_service", lambda: ({"payments": 478.0, "search": 120.0}, "fake"))
    out = tools.incident_stats("Payments")
    assert "payments: MTTR 478.0 min" in out
    assert "search" not in out


def test_incident_stats_tool_surfaces_errors(monkeypatch):
    def boom():
        raise ValueError("bad data")

    monkeypatch.setattr(stats_adapter, "mttr_by_service", boom)
    assert tools.incident_stats().startswith("ERROR: incident statistics failed (ValueError")
