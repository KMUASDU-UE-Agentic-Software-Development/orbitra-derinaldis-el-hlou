"""MTTR: the figure the agent must take from code, never compute itself.

These tests target the reference implementation in stats_adapter.py, on the sample data
shipped with the kit, so they do not depend on your own session-1 module.
"""

from __future__ import annotations

import json

from orbitra.agent import stats_adapter


def _reference():
    incidents = json.loads(stats_adapter.SAMPLE_FILE.read_text(encoding="utf-8"))["incidents"]
    return stats_adapter._reference_mttr_by_service(incidents)


def test_payments_mttr_matches_session_1():
    # 330 + 520 + 584 minutes over 3 resolved incidents (see session 1)
    assert _reference()["payments"] == 478.0


def test_open_incidents_are_excluded():
    one_open = [{"service": "x", "opened_at": "2026-09-01T10:00:00Z", "resolved_at": None}]
    one_closed = [{"service": "x", "opened_at": "2026-09-01T10:00:00Z", "resolved_at": "2026-09-01T11:00:00Z"}]
    assert stats_adapter._reference_mttr_by_service(one_open + one_closed) == {"x": 60.0}


def test_service_without_resolved_incident_is_absent():
    assert "notifications" not in _reference()


def test_service_names_are_normalised():
    data = [{"service": "Payments", "opened_at": "2026-09-01T10:00:00Z", "resolved_at": "2026-09-01T10:30:00Z"}]
    assert stats_adapter._reference_mttr_by_service(data) == {"payments": 30.0}
