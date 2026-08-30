# Phase 0 — Baseline (pre-architecture evolution)

**Date:** 2026-08-25  
**Scope:** `voice-agent/` runtime only. No business-logic changes in this phase beyond safe P0 logging/debug hardening.

## Current architecture (factual)

```text
Web mic:  chat.html Web Speech → POST /api/dev/chat → GrievanceAgent.turn → speechSynthesis
Twilio:   POST /api/twilio/incoming → WS media-stream
          → try Pipecat → fallback run_media_session
          → VAD → Whisper STT → GrievanceAgent.turn → TTS → μ-law
```

Core turn path inside `GrievanceAgent.turn()`:

```text
safety / repair_stt → extract (heuristic ± optional LLM) → apply_patch
→ plan_next() → compose_response (± maybe_rephrase if nlg_use_llm)
```

| Component | Location | Notes |
|-----------|----------|-------|
| Orchestrator | `app/agent/agent.py` `GrievanceAgent.turn` | Workflow authority |
| Planner | `app/agent/question_planner.py` `plan_next` | Owns next question |
| Phase enum | `app/agent/state.py` `ConversationPhase` | Written; not yet authoritative |
| Session | `app/conversation/session.py` `SESSIONS` | In-process RAM |
| Extract | `app/agent/extraction.py` | Heuristic first |
| NLG | `app/agent/nlg.py` | Templates; `nlg_use_llm=False` default |
| LLM | `app/llm/client.py` | Non-streaming |
| STT | `app/stt/faster_whisper.py` | Telephony only |
| TTS | `app/tts/*` | Edge / espeak / IndicF5 |
| Tools | — | None on voice path |
| Persistence | `data/grievances/{call_id}.json` | On finalize |

**Separate stack (not voice runtime):** `backend/app/agents/{graph,tools}.py`.

## Current endpoints

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/` | Serve `chat.html` |
| GET | `/health` | Health + metrics |
| GET | `/api` | Service info |
| POST | `/api/dev/chat` | Web text/voice chat (unauthenticated) |
| POST | `/api/twilio/incoming` | Twilio voice webhook |
| WS | `/api/twilio/media-stream` | Twilio Media Streams |
| GET | `/debug/session/{call_id}` | Session dump when `DEBUG=true` |

## Current tests (baseline)

Under `voice-agent/tests/`:

- `test_codec.py`
- `test_context_continuity.py`
- `test_conversation_quality.py`
- `test_conversation_state.py`
- `test_extraction.py`
- `test_grievance_schema.py`
- `test_indicf5.py` (may fail if torch/IndicF5 deps missing)
- `test_question_engine.py`
- `test_safety.py`

Baseline run (2026-08-25): **59 passed, 1 failed** (`test_indicf5_synthesize_mocked` — ModuleNotFoundError for optional deps). Not treated as a Phase 0 regression.

## Current dependencies (voice-agent)

Primary runtime: FastAPI, uvicorn, pydantic-settings, faster-whisper (optional), edge-tts, espeak-ng, torch/Silero (optional), OpenAI SDK / httpx for LLM.

No Redis / Postgres / pgvector on the voice-agent path.

## Security findings (Phase 0)

| Risk | Severity | Action in Phase 0 |
|------|----------|-------------------|
| `DEBUG_TRANSCRIPTS=true` default logs raw STT text | High | Default → `false`; always `mask_secrets` on text fields |
| `DEBUG=true` default exposes `/debug/session/{id}` | High | Default → `false`; hard-block in `production` |
| `/api/dev/chat` unauthenticated | Medium | Deferred (would break POC UX) — Phase 14 |
| CORS `allow_origins=["*"]` | Medium | Deferred — Phase 14 |
| In-RAM sessions / grievance JSON on disk | Medium | Deferred — Phase 13 |
| Dual agent (voice vs backend) | Medium | Deferred — Phase 15 |

## P0 security changes applied

1. `debug_transcripts` default `False`
2. `debug` default `False`
3. `log_event` always masks secret patterns in `text` / `transcript` / `content`
4. When transcripts debug is off: truncate text and redact `transcript`
5. `/debug/session/{call_id}` returns 404 when `app_env == production` even if `DEBUG=true`
6. `.env.example` updated to match safe defaults

## Explicitly NOT changed in Phase 0

- `GrievanceAgent.turn` business logic
- `plan_next` / phases / SPECS
- Extraction / NLG / TTS / STT behavior
- Chat or Twilio contracts
- Auth on `/api/dev/chat`
