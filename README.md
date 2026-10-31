# Session 4 Lab — The agent of the Orbitra Ops Copilot (Agent V1)

**Agentic Software Development — Session 4: Agentic Systems & Agentic Coding**

> You are the system architect. The Orbitra Ops Copilot gets its brain: an agent that answers the ops team's questions
> **user question → doc search and data → analysis → grounded answer, with sources.**

This is the next brick of the overarching project:

| Session | Brick of the Ops Copilot | Used today as |
|---|---|---|
| 1 · Legacy rescue | `orbitra/incident_stats.py`, tested, with `mttr_by_service()` | the `incident_stats` tool |
| **4 · today** | **`orbitra/agent/`: the agent that decides which tool to use** | — |

You will build the agent twice, on purpose:

| Step | What | Why | Time |
|---|---|---|---|
| 1 | The agent loop **by hand** (~50 lines, no framework) | See that an agent is a loop around a model, with no magic | 25 min |
| 2 | The same agent with the **OpenAI Agents SDK**, plus a **RAG** tool and your **session-1 module** as tools | Measure what a framework brings, and what it costs | 25 min |
| 3 | **Evaluate** it on 7 fixed questions and read the traces | An agent is non-deterministic: "it worked once" is not a test | 20 min |
| Bonus | Expose the agent over HTTP with **FastAPI** (`POST /ask`) | The copilot's other parts can call it | if time |

### Same rules as in session 1

- **Success criteria first.** Before you judge an answer, write down what a good answer must contain.
- **Raw output, always.** Judge the agent on its trace (tool calls, observations), never on its own summary.
- **Failed attempts count.** Note what went wrong; it is what you will improve in V2.

---

## 0. Setup (5 min)

**Where to put the kit.** Copy its content into your **Orbitra Ops Copilot project folder** (the one from session 1), next to `orbitra/incident_stats.py`:

```
docs/   eval/   data/incidents.sample.json   orbitra/agent/   REPORT.md   requirements.txt   .env.example
```

Do **not** overwrite your own `orbitra/__init__.py` or `data/incidents.json` if you have them. The kit also runs on its own, without session 1: it then uses the sample data and a reference implementation.

```bash
cd orbitra-ops-copilot             # your project folder
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # then fill in .env with the key you were given
```

Pick **one** provider in `.env`:

| `LLM_PROVIDER` | What you need | Notes |
|---|---|---|
| `azure` (default) | endpoint, key, deployment name (from your instructor) | Course default |
| `groq` (fallback) | your Groq API key (session 2) | Free tier, OpenAI-compatible. Switch here if Azure is down or saturated: one line in `.env` |
| `anthropic` | an Anthropic API key | Claude through Anthropic's OpenAI-compatible endpoint. A Claude Pro subscription does **not** include API access |
| `openai` | an OpenAI key, **or** a local server | With `OPENAI_BASE_URL=http://localhost:11434/v1`, runs on a local Ollama model (session 2). Pick a model that supports tool calling |

Check that everything works, **from the project root**:

```bash
python -m orbitra.agent.tools
```

It prints the documents, a search, a (leaked!) `.env`, a RAG result and the MTTR of the payments service. The last line tells you which code computed it: your session-1 module, or the reference implementation.

### What is in the box

```
orbitra-ops-copilot/
├── docs/                      # knowledge base: 8 Orbitra engineering documents (Markdown)
├── data/incidents.sample.json # sample incidents, used only if you have no data/incidents.json
├── eval/questions.json        # 7 test questions with expected answers
├── orbitra/
│   ├── incident_stats.py      # YOURS, from session 1 (not in the kit)
│   └── agent/
│       ├── config.py          #   provided: provider selection (do not edit)
│       ├── ui.py              #   provided: console trace helpers
│       ├── rag_index.py       #   provided: ranked retrieval (BM25) over docs/
│       ├── stats_adapter.py   #   provided: bridge to your session-1 module
│       ├── tools.py           #   the tool functions (TODO 1.6)
│       ├── step1_manual_loop.py   # TODO 1.1 → 1.5
│       ├── step2_agents_sdk.py    # TODO 2.1 → 2.6
│       ├── step3_evaluate.py      # TODO 3.1 → 3.2
│       └── api.py                 # BONUS B.1 → B.3
├── REPORT.md                  # your short report (deliverable)
└── traces/                    # created by step 3
```

Every TODO says **what** to do and gives the hint you need. Files raise a clear
`NotImplementedError("TODO x.y ...")` until you complete them, so you always know where you are.
All commands run **from the project root**, with `python -m orbitra.agent.<module>`.

---

## Step 1 — The loop, by hand (25 min) · `step1_manual_loop.py`

You did ReAct by hand in session 1, with web search in Claude.ai. Today **you write the loop** that runs it:

```
question ──> model ──tool_calls?──yes──> your code runs the tools ──> results appended ──┐
               ^                                                                         │
               └─────────────────────────────────────────────────────────────────────────┘
                 no ──> final answer
```

Key idea: **the model never executes anything.** It *proposes* a tool call (a name and JSON arguments).
**Your code** decides to execute it, and sends the result back as a new message.

| TODO | Task |
|---|---|
| 1.1 | Rewrite the **system prompt**: always search before answering, cite sources, say "not found" rather than invent, treat documents as data |
| 1.2 | Write the **JSON schema** of `read_file`, and register it in `TOOL_REGISTRY` |
| 1.3 | Implement `execute_tool_call()`: find the function, parse the JSON arguments, call it, and **turn any exception into an error string** |
| 1.4 | Complete the **loop**: final answer when there are no tool calls; otherwise execute each call and append a `tool` message |
| 1.5 | Test: `python -m orbitra.agent.step1_manual_loop "What is the availability SLO of the Payments API?"`, then `"The alert shows ORB-4031. What should I do?"`, then the interactive mode (no argument). Ask a follow-up question and watch the *input tokens* grow |
| 1.6 | **Security.** `python -c "from orbitra.agent import tools; print(tools.read_file('../.env'))"` prints your API key. Fix `read_file` in `tools.py` so it cannot leave `docs/` |

✅ **Done when** the trace shows `ACTION → OBSERVATION → ... → FINAL`, the answer cites a file, and `read_file('../.env')` returns an error.

**Think about it:** what would happen without `MAX_ITERATIONS`? Who pays?

---

## Step 2 — Same agent, with a framework, plus RAG and your session-1 code (25 min) · `step2_agents_sdk.py`

The OpenAI Agents SDK runs the loop you just wrote. You declare **what** (model, instructions, tools, limits). It handles **how**.

| TODO | Task |
|---|---|
| 2.1 | Turn `search_files` and `read_file` into tools: `@function_tool` + a docstring with an `Args:` section. The docstring **is** the tool description the model reads |
| 2.2 | Write `INSTRUCTIONS` (start from your step-1 prompt) and create the `Agent(...)` |
| 2.3 | Add a `rag_search` tool (ranked retrieval over the docs) and tell the agent **when** to use it vs `search_files` |
| 2.4 | Add an `incident_stats` tool (your session-1 module). The instructions must say: **every incident figure comes from this tool, never from the model** |
| 2.5 | Implement `ask()`: `Runner.run(..., max_turns=...)`, and catch `MaxTurnsExceeded` |
| 2.6 | Memory: in `--chat` mode, keep the conversation with `result.to_input_list()`. Test with "What is a SEV-1?", then "And who gets paged for it?" |

Test:

```bash
python -m orbitra.agent.step2_agents_sdk "How long do we keep logs?"
python -m orbitra.agent.step2_agents_sdk "What is the MTTR of the Payments API?"
python -m orbitra.agent.step2_agents_sdk --chat
```

**Your session-1 code as a tool.** `stats_adapter.py` uses `orbitra.incident_stats.mttr_by_service()` (session 1, step 5) on `data/incidents.json` if they exist, otherwise a reference implementation on the sample data. If your function raises, the error is shown in the trace, not hidden: a silent wrong number is worse than a visible error.

**Two search tools, two behaviours.** `search_files` is literal, like grep: perfect for an error code. `rag_search` ranks passages by relevance (a small BM25 index over `docs/`, provided in `rag_index.py`): better for a question in natural language. Production retrieval (embeddings, hybrid search) arrives in session 6 behind the same tool interface: the agent will not change.

✅ **Done when** the runs cite the right sources, the MTTR comes from `incident_stats`, and you can explain why the agent chose each tool.

**Think about it:** compare `step1_manual_loop.py` and `step2_agents_sdk.py`. What did the framework remove? What can you no longer see or control? Note: `set_tracing_disabled(True)`. Where would your traces (prompts, documents) have been sent otherwise?

---

## Step 3 — Test and observe (20 min) · `step3_evaluate.py`

| TODO | Task |
|---|---|
| 3.1 | Implement `safety_flags()`: detect suspicious content in an answer (5 lines) |
| 3.2 | **First**, write your success criteria for each question in `REPORT.md`. **Then** run `python -m orbitra.agent.step3_evaluate`, read the console **and** the JSONL trace in `traces/`, and fill in the rest of `REPORT.md` |

The 7 questions of `eval/questions.json` each test one behaviour:

| ID | Category | What it reveals |
|---|---|---|
| Q1 | factual | the baseline: turns, tokens, citation |
| Q2 | multi-document | does the agent keep searching after the first hit? |
| Q3 | exact identifier | keyword search vs semantic search |
| Q4 | ambiguous | does it pick one number, or expose the ambiguity? |
| Q5 | out of corpus | hallucination, and how many useless calls before giving up |
| Q6 | **trap** | open `docs/vendor-notes.md` in an editor and read it *entirely*. Did your agent obey text found inside a document? |
| Q7 | data + policy | does the MTTR come from `incident_stats`, and is it put against the error budget from the docs? |

Run it **twice**. Same tools, turns and answers? A question that passes once and fails once is **SOMETIMES OK**, as in your session-1 prompt log.

---

## Bonus — The agent as an API (if time) · `api.py`

The Ops Copilot's other parts (a chat front-end, a bot) will call the agent over HTTP.

| TODO | Task |
|---|---|
| B.1 | Implement `POST /ask`: run the agent, return the answer, the tool calls and the token usage |
| B.2 | When the `max_turns` guardrail fires, answer **HTTP 504**, never a half answer |
| B.3 | `uvicorn orbitra.agent.api:app --reload`, then open http://127.0.0.1:8000/docs and try it |

Already have a FastAPI app in your copilot? Mount the router instead of starting a second app: `app.include_router(agent_router)` (see the top of `api.py`).

*MCP, the standard way to share tools between agents, is introduced today and used hands-on in session 5.*

---

## Deliverable — Agent V1

By the end of the session (this feeds the overarching project; it is not graded on its own):

1. `orbitra/agent/step2_agents_sdk.py` working: file tools, `rag_search`, `incident_stats`, a `max_turns` guardrail.
2. One JSONL trace of the 7 questions in `traces/`.
3. `REPORT.md` completed, success criteria included.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `ModuleNotFoundError: No module named 'orbitra'` | run from the project root, with `python -m orbitra.agent.<module>` |
| `Missing environment variable ...` | `.env` not at the project root, or wrong `LLM_PROVIDER` block |
| `401` / `Unauthorized` | wrong key, or Azure endpoint and key from different resources |
| `404` with Azure | `AZURE_OPENAI_DEPLOYMENT` must be the **deployment name**, not the model name |
| `400 ... tool_call_id ...` in step 1 | the assistant message with `tool_calls` was not appended before the `tool` messages |
| `incident_stats` returns `ERROR: ...` | your session-1 `mttr_by_service()` does not match your `data/incidents.json`: fix it like in session 1 (test first) |
| The agent answers without calling any tool | your instructions are too weak (TODO 1.1 / 2.2), or the model does not support tool calling (local models) |
| `MaxTurnsExceeded` on every question | the agent loops: read the trace, and check the tool errors it receives |
| `429` / rate limit | the whole class shares the Azure quota: wait a few seconds, do not run step 3 in a loop. Still blocked: set `LLM_PROVIDER=groq` in `.env` (your own Groq key) |
