# Architecture report — Uttarakhand voice grievance POC

Inspected 18 Aug 2026. This document is the pre-implementation snapshot, then the target.

## CURRENT ARCHITECTURE

```text
Browser /call console (Chrome STT or typed text)
  → WS /ws/call JSON transcripts  (voice-agent :8100)
  → POST /api/internal/agent/turn  (backend :8000, deterministic step())
  → Windows SAPI WAV
  → browser playback
```

Officer dashboard (Next.js) exists and is **out of scope** this phase.

## CURRENT VOICE COMPONENTS

- `voice-agent/app.py` — FastAPI WebSocket turn loop
- `voice-agent/pipecat_pipeline.py` — stub (`NOT IMPLEMENTED`)
- Browser Web Speech API is the live STT path
- Interrupt JSON message exists; no real barge-in

## CURRENT TELEPHONY COMPONENTS

- **None working.** `POST /sip/livekit/webhook` is a no-op
- No Twilio / Exotel / Asterisk code
- `LIVEKIT_*` env surface only

## CURRENT STT

- Adapter `SpeechRecognitionService` (faster-whisper optional, never called in WS loop)
- IndicConformer raises `NOT IMPLEMENTED`
- Browser STT `en-IN`

## CURRENT TTS

- Windows PowerShell SAPI only (broken on this Linux host)
- IndicF5 / Indic Parler: empty stub classes

## CURRENT LLM

- `backend/app/services/llm.py` — OpenAI-compatible client
- Used **only** for case summaries when `LLM_BASE_URL` is set
- Turn-taking is a Python state machine, not LLM-controlled

## CURRENT AUDIO FORMAT

- Base64 WAV in JSON WebSocket messages
- **No** μ-law, **no** 8 kHz, **no** resample

## CURRENT SERVER

- Backend FastAPI `:8000`
- Voice FastAPI `:8100`
- Frontend `:3001` (not used this phase)

## CURRENT DEPENDENCIES

- Backend: FastAPI, SQLAlchemy, LangGraph (installed, unused as a graph object), OpenAI SDK
- Voice: FastAPI, httpx; pipecat / whisper / silero **commented out**
- Missing from git: `backend/app/models/orm.py`, `backend/app/storage/object_store.py` (`.gitignore` `models/` / `storage/`)

## WHAT CAN BE REUSED

- FastAPI + health + service-token patterns
- OTP/PIN/CVV sanitization ideas (`backend/app/security/sanitize.py`)
- Prompt-injection guard ideas
- Priority recommendation logic
- SQLite case create path (optional; POC writes JSON first)
- Docker compose skeleton, vLLM overlay

## WHAT MUST BE REFACTORED

- Voice I/O: JSON transcripts → Pipecat + Twilio Media Streams
- Agent: English keyword IVR → Hindi/Hinglish hybrid interviewer
- TTS: SAPI → IndicF5 interface + CPU fallback
- Greeting: LLM/workflow wait → static cached greeting

## WHAT MUST BE ADDED

- Pydantic grievance schema + question engine + extraction
- Silero VAD, μ-law codec, resample 8k↔16k
- Twilio TwiML webhook + media-stream WebSocket
- `python -m app.dev_chat` and `python -m app.test_audio`
- IndicConformer / IndicF5 provider adapters
- Structured call logs + grievance JSON files

## TARGET ARCHITECTURE

```text
Victim phone
  → Twilio number
  → POST /api/twilio/incoming (TwiML Stream)
  → WS /api/twilio/media-stream  (μ-law 8 kHz)
  → Pipecat (Silero VAD, barge-in)
  → STT (faster-whisper; IndicConformer optional)
  → Hybrid agent (Pydantic state + Qwen via vLLM if configured)
  → TTS (IndicF5 if weights/GPU; else edge-tts / espeak-ng)
  → μ-law → Twilio → Victim
```

Standalone (no Twilio): `python -m app.dev_chat`

Primary package: `voice-agent/app/`  (`uvicorn app.main:app --port 8000`)
