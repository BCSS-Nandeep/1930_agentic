# CYB-POC — AI Cyber-Fraud Voice Grievance Agent

This repository is a **self-hosted proof of concept**. It is **not** the official Indian 1930 / NCRP service. Do not point it at the official 1930 number. Do not impersonate that service.

## What this host can run today

Inspected on 17 Aug 2026:

| Item | Value |
| --- | --- |
| OS | Windows 11 (build 26200) |
| CPU | Intel Core Ultra 7 255H (16 cores) |
| RAM | ~15.4 GB |
| GPU | NVIDIA RTX 500 Ada, **4094 MiB VRAM**, CUDA driver 13.2 |
| Docker | **Not installed** |
| PostgreSQL / Redis / Keycloak / MinIO / Ollama / ffmpeg / WSL distro | **Not installed** |
| Python | 3.12 (used) and 3.14 (avoided for ML/web stack) |
| Node | v26.4.0 |

**4 GB VRAM cannot host vLLM + Qwen-7B + IndicConformer + IndicF5 together.** Those adapters exist in code and are marked `NOT IMPLEMENTED` until weights and a larger GPU (or remote OpenAI-compatible endpoint) are available.

## Working path on this machine (no Docker)

1. Citizen uses **Call console** (`/call`) — microphone STT (Chrome) or typed utterances.
2. Voice agent talks to FastAPI through authenticated APIs (no LLM SQL).
3. LangGraph-shaped **stateful grievance workflow** classifies fraud, asks only missing fields, sanitizes secrets, creates a case `CYB-POC-YYYY-NNNNNN`.
4. SQLite stores cases (PostgreSQL-ready URL). Files go to local object storage (MinIO-ready).
5. Officer dashboard shows the case, transcript, priority (recommendation only), and audit events.

## Quick start (Windows)

```powershell
cd "<this-repo>"
copy .env.example .env
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe -m pip install -r voice-agent\requirements.txt
cd frontend; npm install; cd ..

# terminal 1
cd backend
$env:PYTHONPATH = (Get-Location).Path
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# terminal 2
cd voice-agent
..\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8100

# terminal 3
cd frontend
npm run dev
# UI is on http://localhost:3001 if port 3000 is already taken

```

Open:

- Citizen console: http://localhost:3001/call
- Officer login: http://localhost:3001/login
- Seed officer: `officer` / `ChangeMe!Officer123`
- Seed admin: `admin` / `ChangeMe!Admin123`

Demo script: start a call → speak or type *Na account nunchi 50,000 UPI transfer ayyindi.* → answer follow-ups → confirm → case number appears → login as officer → open the case.

## SIP / real PSTN

LiveKit SIP is **wired as a config surface** (`LIVEKIT_URL`, keys, trunk id) but **not connected**: this PC has no Docker, no LiveKit, and no test SIP trunk. See `VOICE_AGENT.md`.

## Documentation

`ARCHITECTURE.md` `DEPLOYMENT.md` `SECURITY.md` `API.md` `VOICE_AGENT.md` `AI_MODELS.md` `DATABASE.md` `TESTING.md` `LICENSES.md` `IMPLEMENTATION_REPORT.md`
