# Voice agent

Primary implementation: `voice-agent/app/` (FastAPI + grievance interviewer + Twilio Media Streams).

```bash
cd voice-agent
uvicorn app.main:app --host 0.0.0.0 --port 8000
python -m app.dev_chat
```

- VAD: Silero (energy fallback)
- STT: faster-whisper (`STT_PROVIDER`)
- TTS: IndicF5 adapter; working default `edge` / `espeak`
- LLM: OpenAI-compatible vLLM when `LLM_BASE_URL` is set
- Telephony: `POST /api/twilio/incoming` + `WS /api/twilio/media-stream`

Pipecat is used when `pipecat-ai` is installed; otherwise `app/pipeline/media_loop.py`.

See `docs/twilio.md`. Never use official 1930.
