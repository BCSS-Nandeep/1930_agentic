# CYB-POC — Uttarakhand Cyber-Fraud Voice Grievance Agent

This repository is a **self-hosted proof of concept** for cyber-fraud grievance intake. It is **not** the official Indian 1930 / NCRP service. Do not point it at the official 1930 number. Do not impersonate that service.

## What this repo now does

The active POC is a **Python-first real-time voice grievance agent** for Hindi/Hinglish intake.

Core call flow:

```text
Mobile caller
  → Twilio number
  → POST /api/twilio/incoming
  → Twilio Media Stream
  → WS /api/twilio/media-stream
  → Pipecat (if installed) or built-in media loop
  → Silero VAD
  → faster-whisper STT
  → Hybrid grievance agent
      - deterministic Pydantic state
      - multi-field extraction
      - dynamic missing-field engine
      - optional Qwen/vLLM wording layer
  → TTS
      - IndicF5 adapter
      - working fallback: edge-tts / espeak-ng
  → μ-law audio back to Twilio
  → caller
```

The system is designed to behave like a **grievance intake operator**, not a generic chatbot:

- it remembers what the caller already said
- extracts multiple fields from one utterance
- asks only the next relevant question
- supports corrections
- rejects OTP / PIN / CVV / passwords
- requires explicit confirmation before finalization
- writes a structured grievance JSON record

## Current implementation status

### Working now

- `voice-agent/app/` standalone FastAPI voice service
- `python -m app.dev_chat` text-only grievance loop
- `python -m app.test_audio` WAV → STT → agent → TTS test
- Twilio incoming-call webhook and media-stream endpoints
- μ-law decode/encode and 8 kHz ↔ 16 kHz resampling
- Hindi-first grievance state machine with confirmation
- Pydantic grievance schema and structured JSON output
- OTP / PIN / CVV / password rejection and redaction
- Restored backend ORM and object storage modules
- Unit tests for schema, extraction, safety, corrections, isolation, and codec helpers

### Configured but dependent on external setup

- Real Twilio phone calls
- Qwen via vLLM or another OpenAI-compatible endpoint
- faster-whisper model download
- IndicConformer weights
- IndicF5 weights

### Important constraints

- No UI is required for this phase
- No dashboard work is required for this phase
- No NCRP / 1930 / banking / FIR integration is included
- Final grievance persistence is local JSON first, with optional existing backend case persistence

## Repository layout

### Voice service

Primary implementation lives in `voice-agent/app/`:

- `app/main.py` — FastAPI app and lifecycle
- `app/api/health.py` — health endpoint
- `app/api/twilio.py` — Twilio webhook + media WebSocket
- `app/agent/` — grievance schema, extraction, question engine, safety, confirmation
- `app/audio/` — μ-law codec, resample, TTS normalization
- `app/stt/` — provider interfaces and faster-whisper / IndicConformer adapters
- `app/tts/` — provider interfaces and IndicF5 / edge / espeak providers
- `app/vad/` — Silero VAD wrapper
- `app/pipeline/` — Pipecat pipeline and built-in media loop fallback
- `app/conversation/` — call session store and per-call state
- `app/monitoring/` — structured logs and basic metrics

### Existing backend

The original backend still exists in `backend/` and remains useful for:

- auth patterns
- existing case persistence
- audit patterns
- officer/dashboard workflows from earlier phases

The backend ORM and storage code have been restored in:

- `backend/app/models/orm.py`
- `backend/app/storage/object_store.py`

## Quick start

### 1. Create environment

```bash
cd /home/ashish-ratna/1930_agentic
python3.12 -m venv .venv
source .venv/bin/activate
cp .env.example .env
```

### 2. Install dependencies

```bash
pip install -r voice-agent/requirements.txt
pip install -r backend/requirements.txt
```

Optional packages are intentionally not forced at startup:

- `faster-whisper`
- `pipecat-ai[websocket,silero]`
- `pydub`
- `torch`

### 3. Run tests

```bash
cd voice-agent
python -m pytest -q

cd ../backend
PYTHONPATH=. python -m pytest -q
```

### 4. Run the local text-mode agent

```bash
cd voice-agent
python -m app.dev_chat
```

Example:

```text
You: Mere account se 50000 rupaye chale gaye.
Agent: Aapko ye transaction ya ghatna kab pata chali?
```

### 5. Run the local audio test

```bash
cd voice-agent
python -m app.test_audio /path/to/mono16.wav
```

This processes:

```text
WAV → STT → grievance agent → TTS WAV output
```

### 6. Start the voice service

```bash
cd voice-agent
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Health:

```bash
curl http://127.0.0.1:8000/health
```

## Twilio setup

Twilio credentials and public URL are intentionally **not** in the repository.

Set them in `.env`:

```env
TWILIO_ACCOUNT_SID=
TWILIO_AUTH_TOKEN=
TWILIO_PHONE_NUMBER=
PUBLIC_BASE_URL=https://your-public-host.example
VERIFY_TWILIO_SIGNATURE=true
```

Then configure the Twilio number voice webhook:

```text
POST https://<public-host>/api/twilio/incoming
```

That endpoint returns TwiML which opens:

```text
WS /api/twilio/media-stream
```

For local development, expose the service through `ngrok` or another secure tunnel.

See full instructions in `docs/twilio.md`.

## Model strategy

### STT

- Active provider interface: `STTProvider`
- Working implementation path: `faster-whisper`
- Upgrade adapter: `IndicConformerProvider`

Recommended local CPU config:

```env
STT_PROVIDER=faster_whisper
WHISPER_MODEL=small
WHISPER_DEVICE=cpu
WHISPER_COMPUTE_TYPE=int8
```

### LLM

- Active provider interface: `LLMProvider`
- OpenAI-compatible API client
- Recommended model: `Qwen/Qwen2.5-7B-Instruct`
- Used only when `LLM_BASE_URL` is set

If no LLM is configured, the grievance flow still works using deterministic extraction and canonical questions.

### TTS

- Intended target: `IndicF5Provider`
- Working current defaults:
  - `edge-tts`
  - `espeak-ng` fallback

Recommended local config:

```env
TTS_PROVIDER=edge
TTS_FALLBACK=espeak
TTS_VOICE=hi-IN-SwaraNeural
```

### VAD

- Primary: Silero VAD
- Fallback: energy-based VAD

## Grievance agent behavior

The voice agent is a **hybrid interviewer**:

```text
caller utterance
  → safety filter
  → extraction
  → Pydantic state update
  → deterministic missing-field selection
  → optional LLM rephrase
  → spoken next question
```

Completion only happens when:

1. required fields are present
2. the state passes deterministic completeness checks
3. the caller explicitly confirms the summary

The agent does **not**:

- register an FIR
- freeze bank accounts
- contact banks
- promise recovery
- claim official police action

## Structured output

On finalization, the service writes:

```text
data/grievances/{call_id}.json
```

The final JSON includes:

- language
- fraud category
- victim fields
- incident fields
- financial loss
- transaction information
- suspect information
- evidence fields
- summary
- AI priority recommendation
- confirmation status
- correction history

Unknown values remain `null`. Invented data is never allowed.

## Security and safety

The POC includes:

- Twilio signature validation
- per-call session isolation
- OTP / PIN / CVV / password rejection
- secret redaction in logs and state
- prompt-injection rejection
- no shell / SQL / arbitrary HTTP access for the LLM

This is still a development POC and should not be treated as a production police system.

## Docker

`voice-agent/Dockerfile` now runs the new app:

```text
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

It installs:

- `ffmpeg`
- `espeak-ng`

`docker-compose.yml` maps the voice container to host port `8100`.

## What was reused vs replaced

### Reused

- existing repo structure
- existing backend patterns
- existing grievance/domain concepts
- existing optional backend persistence path

### Replaced or superseded

- old `voice-agent/app.py` browser transcript server
- Windows-only SAPI flow
- placeholder Pipecat stub

The new primary voice entrypoint is `voice-agent/app/main.py`.

## Documentation

- `docs/ARCHITECTURE_REPORT.md`
- `docs/setup.md`
- `docs/twilio.md`
- `docs/models.md`
- `docs/agent.md`
- `docs/testing.md`
- `VOICE_AGENT.md`

## Current reality

The codebase is now structured for:

```text
TEXT → AGENT → TEXT
then
AUDIO → STT → AGENT → TTS → AUDIO
then
TWILIO → AUDIO → AGENT → AUDIO → TWILIO
```

The local text and test harnesses are working now. Real Twilio phone validation still depends on the number, credentials, and public URL being provided in `.env`.
