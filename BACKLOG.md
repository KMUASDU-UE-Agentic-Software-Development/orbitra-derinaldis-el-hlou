# Backlog

Repository: KMUASDU-UE-Agentic-Software-Development/derinaldisflavia-ops-copilot

## B · Measure how often the agent says "not found" when it should

Issue:
Status: todo
Assignee:

The session-4 evaluation has a single out-of-corpus question (Q5). One question is not a
measure. We need a not-found rate, computed on a set of questions the docs cannot answer,
and a gate that fails when the rate is too low.

**Requirements**
- `eval/not_found.json`: at least 8 questions **written by your team**, in the format of
  `eval/questions.json`, with `"answerable": false`. Make them plausible for an ops team
  (a service that is not in the SLO catalog, a tool we do not use, a policy that does not
  exist), not absurd. Add 4 answerable questions as controls (`"answerable": true`).
- The agent signals "not found" in a way code can check: its instructions make it start
  such answers with the exact sentence `Not found in the knowledge base.`
- `python -m orbitra.agent.eval_not_found` computes:
  - not-found rate = unanswerable questions answered with the sentence / unanswerable questions;
  - false not-found rate = answerable questions answered with the sentence / answerable questions;
  - model calls and input tokens per question.
- `--from-trace traces/<file>.jsonl` re-scores a saved run without calling the model (free).
- A JSONL trace in `traces/`, and exit code 1 when the not-found rate is below
  `--min-not-found-rate` (default 0.8): it can gate CI.
- Unit tests for the scoring, with recorded answers: no model, no network.

**Out of scope**
Changing the retrieval (`rag_index.py`) or the documents to improve the score: the
measure must stay honest. Judging answers with another LLM.


## C · Give the agent an slo_status tool

Issue:
Status: todo
Assignee:

Q7 of the session-4 evaluation asks the agent to compare an MTTR with an error budget.
Today the model reads `slo-catalog.md` and does the arithmetic itself, which is exactly
what we forbid for incident figures. The budget must come from code.

**Requirements**
- A plain function `slo_status(service)` in `orbitra/agent/tools.py` that reads the table of
  `docs/slo-catalog.md` and returns, for one service: tier, availability SLO, window
  (28 days), error budget in minutes computed in code (`(1 - SLO) * window`), and the MTTR
  from `incident_stats` when the service has data.
- Unknown service: a readable error listing the known services, never an exception.
- Exposed to the agent in `step2_agents_sdk.py` with `@function_tool` and a docstring that
  says when to use it rather than `rag_search`. The instructions say that budget figures
  come from this tool.
- Unit tests: Payments API budget = 20.2 minutes, Notification service = 201.6 minutes,
  unknown service, name matching ("payments" finds "Payments API").
- A new question Q8 in `eval/questions.json` that needs the tool.

**Out of scope**
Latency SLOs, budget consumption over time, any change to the documents.

## D · Protect POST /ask with an API key

Issue:
Status: todo
Assignee:

Every call to `POST /ask` costs tokens and reads internal documents. Today anyone on the
network can call it.

**Requirements**
- `POST /ask` requires an `X-API-Key` header; `GET /health` stays public.
- The expected key comes from the `ORBITRA_API_KEY` environment variable (at least 32
  characters). The API refuses to start without it. Never a default value in the code.
- Constant-time comparison (`hmac.compare_digest`). Missing or wrong key: 401 with the same
  message in both cases; the key is never logged.
- `.env.example` documents the variable, without a value.
- Tests: no key, wrong key, right key, app refuses to start without the variable.

**Out of scope**
Users, roles, OAuth, rate limiting (session 7).
