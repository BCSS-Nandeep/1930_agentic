# Architecture

## Notice

POC only. Not official 1930. No bank freezes, no guilt findings, no NCRP integration.

## Components

```text
Citizen (PSTN test number — NOT IMPLEMENTED here)
   or Citizen Call Console (WORKING: mic/typed + TTS)
        |
        v
Voice Agent (FastAPI WebSocket :8100)
   SpeechRecognitionService (faster-whisper optional / browser STT working)
   TextToSpeechService (Windows SAPI working; IndicF5/Parler NOT IMPLEMENTED)
        |  HTTPS + X-Service-Token
        v
Grievance API (FastAPI :8000)
   LangGraph-compatible workflow
   Controlled tools only
   PostgreSQL or SQLite
   Local FS or MinIO
        |
        v
Officer Dashboard (Next.js :3000)
   JWT / optional Keycloak
   SSE + poll
```

## Voice flow (working POC)

```text
Browser mic → Web Speech API (or typed utterance)
  → WS /ws/call
  → POST /api/internal/agent/turn
  → VAD/LID/STT metadata + workflow
  → SAPI WAV
  → browser playback
```

Target LiveKit path (when a **test** SIP trunk exists):

```text
Phone → SIP trunk → LiveKit SIP → Pipecat worker → same agent tools → TTS → SIP
```

Pipecat is **not running** on this host (dependency/GPU). The WebSocket loop is the live conversational path, not a full-sentence batch recorder: each final utterance is a turn; interrupt messages are accepted.

## Agent workflow

`CALL_STARTED → CONSENT → INCIDENT_IDENTIFICATION → FRAUD_CLASSIFICATION → dynamic missing fields → SUSPECT → CONFIRM → CREATE_CASE → CALL_COMPLETED`

Tools exposed to the workflow (not to unconstrained LLM HTTP/SQL):

`identify_language, classify_fraud, extract_entities, get_missing_fields, calculate_priority, create_grievance, sanitize, prompt_guard`

## Security boundaries

- Voice process **must not** open PostgreSQL.
- LLM (when configured) only via OpenAI-compatible `LLM_BASE_URL`.
- Each `call_id` has isolated `SESSIONS` state.
- Secrets masked; OTPs never stored as grievance fields.
- RBAC on case read/write; auditors cannot mutate.

## Deployment (future)

```text
LB → voice workers → agent workers → API cluster → PostgreSQL HA → object storage
```

POC does not ship that topology.
