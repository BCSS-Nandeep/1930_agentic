# LangGraph voice grievance orchestration (1930)

**Date:** 2026-08-30  
**Live path:** `voice-agent/` (not the separate `backend/` stack)

## Phase 1 — Current architecture audit

| # | Finding |
|---|--------|
| 1 | **What it does:** Uttarakhand **1930 cyber-fraud** intake interviewer (POC). Collects fraud narrative, amounts, UPI/bank details; confirms; saves JSON. **Not** civic streetlight/garbage ticketing. |
| 2 | **Frontend:** Live UI is `voice-agent/app/static/chat.html` (Web Speech + `POST /api/dev/chat`). Repo also has unused Next.js `frontend/` for a different dashboard stack. |
| 3 | **Backend:** FastAPI `voice-agent/app/main.py`. Twilio voice + browser chat. |
| 4 | **Voice flow:** Twilio WS μ-law → VAD → Whisper STT → `GrievanceAgent.turn` → TTS → WS. Browser: Web Speech STT → chat API → optional TTS playback. |
| 5 | **STT:** `faster-whisper` (telephony). Browser uses Web Speech API. |
| 6 | **LLM:** Ollama/OpenAI-compat via `llm/client.py` (default Qwen3 14B). Hybrid B: LLM = language brain only. |
| 7 | **LangChain/LangGraph before:** Not in voice-agent. `backend` lists langgraph unused; handwritten `backend/app/agents/graph.py`. |
| 8 | **Session state:** In-RAM `SESSIONS` + Pydantic `Grievance` / `ConversationState`. |
| 9 | **Grievance storage:** `data/grievances/{call_id}.json` after confirm. No Prisma. |
| 10 | **DB/ORM:** Voice path: none. `backend/` has SQLAlchemy + Postgres (separate). |
| 11 | **WebSockets:** Twilio media stream; barge-in via `interruption_generation`. |
| 12 | **TTS:** edge / espeak / IndicF5. |
| 13 | **Reusable:** extraction, finance, LanguageAgent, planner, SPECS, tools, media_loop, traces. |
| 14 | **Reuse over rewrite:** Keep Hybrid B, JSON filing, existing APIs/env. |
| 15 | **Limitations addressed:** Linear `turn()` → explicit graph nodes + recover; duplicate file guard; ticket IDs in closing. **Not** introducing Prisma/Postgres for civic tickets. |

## What changed

| Change | Why |
|--------|-----|
| `langgraph_runtime.py` + `graph_nodes.py` | Stateful per-turn graph with cycles across session turns |
| `filing.py` | Idempotent `file_grievance` + dynamic ticket closing |
| `GrievanceAgent.turn` → graph | Least-disruptive orchestration of existing nodes |
| `complete_json` retry | Malformed structured output recovery |
| `ticket_id` on schema / ChatOut | Traceable confirmation speech |
| `LANGGRAPH_ENABLED` / retries config | Feature flag + retry bound |
| Health `orchestrator` field | Ops visibility |

## LangGraph design

```text
START → receive → control ─┬─→ END (halt)
                           ├─→ file → END
                           └─→ understand ─→ recover ⇄ understand
                                      └─→ check → amount_confirm | call_tool | confirm_speak | plan_speak | file
                                           └─→ END
```

**State:** `TurnPayload` (ephemeral) + durable `ConversationState` in `SESSIONS`.  
**Domain fields:** 1930 SPECS (description, fraud_category, loss, amount, method, …) — not civic location/landmark.

## Explicitly not done (by design)

- Prisma / PostgreSQL on the voice path  
- Civic streetlight schema  
- Replacing Hybrid B planner with LLM workflow control  
- New STT/TTS providers  

## Env

| Variable | Default |
|----------|---------|
| `LANGGRAPH_ENABLED` | `true` |
| `LANGGRAPH_MAX_EXTRACT_RETRIES` | `1` |

## Run

```bash
cd voice-agent
pip install -r requirements.txt
# from repo root with .venv:
/home/ashish-ratna/1930_agentic/.venv/bin/pip install langgraph==0.3.25 langchain-core==0.3.51
/home/ashish-ratna/1930_agentic/.venv/bin/pytest voice-agent/tests/test_langgraph_runtime.py voice-agent/tests/test_conversation_state.py -q
uvicorn app.main:app --app-dir voice-agent --host 0.0.0.0 --port 8000
# or: bash start_gama.sh
```
