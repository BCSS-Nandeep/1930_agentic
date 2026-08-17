# Implementation report

This is a **self-hosted POC**. It is **not** the official 1930 / NCRP service. No official number was used.

## A. What was implemented (working on this host)

- FastAPI grievance API with UUID cases and public numbers `CYB-POC-YYYY-NNNNNN`
- SQLite persistence (PostgreSQL-ready `DATABASE_URL`)
- Local JWT auth + RBAC roles (SUPER_ADMIN through AUDITOR)
- Audit logs and case events
- Stateful grievance workflow (LangGraph installed; turn logic is explicit graph nodes)
- Language ID for English / Hindi / Telugu / Telugu–English mixed (heuristic)
- Fraud classification (UPI, card, phishing, investment, other)
- Dynamic missing-field questions
- OTP/PIN/CVV/password masking and refusal
- Prompt-injection refusal (no cross-case disclosure)
- Priority recommendation + reason + confidence (not a legal class)
- AI summary stored as preliminary
- Transcript original text stored
- Evidence upload with SHA-256 (local filesystem object store)
- Officer dashboard (Next.js) overview, queue, case detail, status/priority patch
- Citizen call console (mic STT in Chrome or typed utterances) + Windows SAPI TTS
- Voice agent WebSocket calling the API with `X-Service-Token` (no direct DB)
- SSE `case.created` + 4s poll
- Docker Compose files for a later Docker install
- Unit/API tests: **12 passed**
- Live e2e on this machine: Telugu–English UPI story → **CYB-POC-2026-000001** in the case queue

## B. Partial

- Live dashboard updates: SSE query-token + polling (not cookie-authenticated SSE)
- Barge-in: interrupt message exists; SAPI playback is not fully duplex
- Latency: measured in logs only; not guaranteed &lt; 2.5s
- Keycloak: realm JSON present; runtime is local JWT
- MinIO/S3: interface; local disk used
- Redis: unused; in-process pub/sub
- GPU auto-detect: documented, not launching vLLM

## C. Mocked / NOT IMPLEMENTED

| Item | Status |
| --- | --- |
| Official 1930 / NCRP | Not integrated (forbidden without authorization) |
| LiveKit SIP / real PSTN test DID | NOT IMPLEMENTED (no Docker, no trunk, no keys) |
| Pipecat streaming pipeline process | NOT IMPLEMENTED (stub `voice-agent/pipecat_pipeline.py`) |
| IndicConformer ASR weights | NOT IMPLEMENTED (adapter + browser STT fallback) |
| IndicF5 / Indic Parler-TTS | NOT IMPLEMENTED (Windows SAPI works) |
| IndicLID neural | NOT IMPLEMENTED (heuristic LID) |
| IndicTrans2 | NOT IMPLEMENTED (original transcript kept) |
| vLLM + Qwen on this GPU | NOT IMPLEMENTED (4 GB VRAM). Set `LLM_BASE_URL` for a remote OpenAI-compatible server |
| PaddleOCR | NOT IMPLEMENTED (uploads still hashed) |
| Silero VAD | NOT IMPLEMENTED (browser end-of-speech) |
| ffmpeg recording transcode | NOT IMPLEMENTED |
| ClamAV malware scan | Placeholder only |
| Docker Compose runtime | Docker not installed on this PC |

## D. Technology versions (this host)

| Component | Version |
| --- | --- |
| OS | Windows 11 10.0.26200 |
| Python (venv) | 3.12 |
| Node | 26.4.0 / npm 11.17.0 |
| FastAPI | 0.115.12 |
| Uvicorn | 0.34.2 |
| SQLAlchemy | 2.0.40 |
| LangGraph | 0.3.25 |
| Next.js | 15.5.23 |
| React | 19.x |
| PostgreSQL / Keycloak / MinIO / Redis / vLLM / Pipecat / LiveKit / IndicConformer / IndicF5 | not running |

## E. Hardware

- CPU: Intel Core Ultra 7 255H, 16 cores
- RAM: ~15.4 GB
- GPU: NVIDIA RTX 500 Ada, **4094 MiB VRAM**
- Disk: ample on C: and D:
- Network: local loopback demo

Too small for local Qwen-7B + Indic ASR + Indic TTS. Use a remote LLM or a larger GPU server for those.

## F. Install

```powershell
cd Desktop\1930
copy .env.example .env
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt -r voice-agent\requirements.txt
cd frontend; npm install
```

## G. Run (three terminals)

```powershell
# 1 API
cd backend
$env:PYTHONPATH = (Get-Location).Path
..\ .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 2 voice
cd voice-agent
..\ .venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8100

# 3 UI (port 3001 because 3000 was already in use on this PC)
cd frontend
npm run dev
```

Currently running on this machine: API `:8000`, voice `:8100`, dashboard `:3001`.

## H. Test call (POC console — not PSTN)

1. Open http://localhost:3001/call
2. Start call (Chrome mic or type)
3. After the consent notice, say/type: `Na account nunchi 50,000 UPI transfer ayyindi.`
4. Answer time, bank, UTR (or unknown), name, suspect, then **yes**
5. Note case `CYB-POC-2026-000001` (or next sequence)
6. Login http://localhost:3001/login as `officer` / `ChangeMe!Officer123`
7. Open the case; change status/priority; events appear

Automated: `python scripts\e2e_upi.py`

## I. API

See `API.md`.

## J. Security findings

See `SECURITY.md`. Highest practical issues: no Docker scans, seed passwords, SSE token in query, Chrome STT vendor path, no HTTPS locally.

## K. Known limitations

- No real telephone call until a **test** SIP trunk + LiveKit exist
- Indian neural ASR/TTS/MT not loaded
- LLM reasoning is the constrained workflow unless `LLM_BASE_URL` is set
- SQLite, not Postgres
- OneDrive path can lock files; prefer a local disk clone for long GPU training

## L. Next phase

1. POC (this repo) → add Docker + Postgres + MinIO + test SIP DID  
2. Pilot → GPU box, IndicConformer/IndicF5, Qwen via vLLM, Keycloak, TLS  
3. Authorized government integration → only with written specs; never impersonate 1930  
4. Production → HA, WAF, secret manager, human fallback, legal recording rules
