"""
stats_adapter.py — Bridge between the agent and YOUR session-1 module (PROVIDED).

In session 1 (Legacy rescue) you refactored `orbitra/incident_stats.py` and, in
step 5, added:

    mttr_by_service(incidents) -> dict[str, float]     # minutes, resolved incidents only

The agent reuses it as a tool: the model never computes figures itself, it asks
the code you tested. This file finds the pieces:

  * data:  data/incidents.json (yours, from session 1) if present,
           else data/incidents.sample.json (shipped with this kit)
  * code:  orbitra.incident_stats.mttr_by_service (yours) if it exists,
           else a small reference implementation below, so the lab runs anyway.

If your session-1 function raises, the error is NOT hidden: the tool returns it
to the model and you see it in the trace. A silent wrong number is worse than a
visible error (remember the payments MTTR in session 1).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_FILE = PROJECT_ROOT / "data" / "incidents.json"
SAMPLE_FILE = PROJECT_ROOT / "data" / "incidents.sample.json"

_OPENED_KEYS = ("opened_at", "created_at", "started_at", "start")
_RESOLVED_KEYS = ("resolved_at", "closed_at", "ended_at", "end")


def load_incidents() -> tuple[list[dict], str]:
    """Return (incidents, file name used)."""
    path = DATA_FILE if DATA_FILE.is_file() else SAMPLE_FILE
    raw = json.loads(path.read_text(encoding="utf-8"))
    incidents = raw["incidents"] if isinstance(raw, dict) and "incidents" in raw else raw
    return incidents, f"data/{path.name}"


def _first(record: dict, keys: tuple[str, ...]):
    return next((record[k] for k in keys if record.get(k)), None)


def _parse(ts: str) -> datetime:
    dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)  # naive = UTC (session-1 bug!)


def _reference_mttr_by_service(incidents: list[dict]) -> dict[str, float]:
    """Mean time to resolve, in minutes, per service. Open incidents are excluded;
    a service with no resolved incident is absent."""
    durations: dict[str, list[float]] = {}
    now = datetime.now(timezone.utc)
    for record in incidents:
        opened, resolved = _first(record, _OPENED_KEYS), _first(record, _RESOLVED_KEYS)
        if not opened:
            continue
        # Ops request: an incident still open is still hurting us, count it until now.
        end = _parse(resolved) if resolved else now
        minutes = (end - _parse(opened)).total_seconds() / 60
        durations.setdefault(str(record.get("service", "unknown")).lower(), []).append(minutes)
    return {service: round(sum(v) / len(v), 1) for service, v in sorted(durations.items())}


def mttr_by_service() -> tuple[dict[str, float], str]:
    """Return (MTTR per service in minutes, description of the source used)."""
    incidents, data_name = load_incidents()
    try:
        from orbitra.incident_stats import mttr_by_service as session1_impl
    except ImportError:
        return _reference_mttr_by_service(incidents), f"reference implementation on {data_name}"
    return session1_impl(incidents), f"orbitra.incident_stats (your session-1 code) on {data_name}"
