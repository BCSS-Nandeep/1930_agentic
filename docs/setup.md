# Setup

POC only. Not official 1930 / NCRP.

## 1. Requirements

- Python 3.12
- ffmpeg + espeak-ng (Linux TTS fallback)
- Optional: NVIDIA GPU + vLLM for Qwen
- Optional: Twilio number + public HTTPS URL (ngrok)

## 2–4. Virtualenv and dependencies

```bash
cd /path/to/1930_agentic
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r voice-agent/requirements.txt
pip install -r backend/requirements.txt
cp .env.example .env
```

## 5. Model installation

See `docs/models.md`. Do not download on `uvicorn` startup.

```bash
python scripts/download_models.py
# optional CPU whisper:
pip install faster-whisper
python scripts/download_models.py --whisper small
```

## 6. LLM setup

### Ollama on your network

If you want to use the provided Ollama host:

```env
LLM_PROVIDER=ollama
LLM_BASE_URL=http://172.16.218.135:11434
LLM_MODEL=qwen2.5:7b
```

The voice agent will call Ollama's `POST /api/chat`.

### vLLM (optional GPU)

```bash
python -m vllm.entrypoints.openai.api_server \
  --model Qwen/Qwen2.5-7B-Instruct \
  --max-model-len "${VLLM_MAX_MODEL_LEN:-4096}" \
  --gpu-memory-utilization "${VLLM_GPU_MEMORY_UTILIZATION:-0.85}"
```

Set:

```env
LLM_PROVIDER=vllm
LLM_BASE_URL=http://127.0.0.1:8001/v1
LLM_MODEL=Qwen/Qwen2.5-7B-Instruct
```

Without vLLM the agent uses heuristic extraction + template questions.

## 7. Environment

See `.env.example`. Never commit secrets.

## 8. Start Python server

```bash
cd voice-agent
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Health: `curl http://127.0.0.1:8000/health`

## 9–11. Twilio

See `docs/twilio.md`.

## 12. Debugging

```bash
cd voice-agent
python -m app.dev_chat
python -m app.test_audio /path/to/file.wav
```

`DEBUG=true` enables `GET /debug/session/{call_id}`.
