# Orbitra Ops Copilot

The assistant of Orbitra's ops and SRE teams: an agent that answers questions from the
engineering docs (`docs/`) and the incident data, with its sources. One brick per session:

| Session | Brick | Where |
|---|---|---|
| 1 · Legacy rescue | `incident_stats.py`, tested, with `mttr_by_service()` | `orbitra/incident_stats.py` (yours) |
| 4 · Agentic systems | The agent: tools, RAG, evaluation, `POST /ask` | `orbitra/agent/` · guide: `labs/session4.md` |
| 5 · AI-assisted development | Production-ready API, team workflow (skills, MCP), not-found measure | guide: `labs/session5.md` |
| **6 · RAG in production** | **Elasticsearch behind `retrieve()`: hybrid search, rerank, not-found gate, traces, cost** | **`orbitra/search/` · guide: the shared lab page (outside the repo)** |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                    # course proxy (default) or groq
pytest                                                  # offline: never calls a model
python -m orbitra.agent.step2_agents_sdk "What is the MTTR of the Payments API?"
uvicorn orbitra.agent.api:app --reload                  # http://127.0.0.1:8000/docs
```

All commands run from the project root, with `python -m orbitra.agent.<module>`.

## Layout

```
docs/            knowledge base: 18 Orbitra documents (everything here is indexed by the agent)
data/            incident data (sample)
eval/            evaluation questions
orbitra/agent/   the agent, its tools and its API
orbitra/search/  production retrieval with Elasticsearch (session 6)
tests/           offline test suite (pytest)
specs/           feature specs (session 5)
sessions/        exported Claude Code sessions (session 5 evidence)
.claude/         Claude Code project settings and skills
```
