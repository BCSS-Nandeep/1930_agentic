# Twilio Media Streams

The number is **not** in this repository. Fill `.env` when procured.

```env
TWILIO_ACCOUNT_SID=
TWILIO_AUTH_TOKEN=
TWILIO_PHONE_NUMBER=
PUBLIC_BASE_URL=https://YOUR-NGROK.ngrok.io
VERIFY_TWILIO_SIGNATURE=true
```

`PUBLIC_WSS_URL` is optional; if empty it is derived as `wss://<host>/api/twilio/media-stream?call_id=...`.

## Console

1. Buy/assign a Twilio voice number (not 1930).
2. Voice webhook: `POST https://YOUR-NGROK.ngrok.io/api/twilio/incoming`
3. Method POST. Enable a media stream capable account.

## Local tunnel

```bash
cd voice-agent
uvicorn app.main:app --host 0.0.0.0 --port 8000
ngrok http 8000
```

Set `PUBLIC_BASE_URL` to the ngrok https URL (no trailing path).

## Call flow

```text
Mobile → Twilio DID → POST /api/twilio/incoming (TwiML <Stream>)
      → WS /api/twilio/media-stream  (μ-law 8 kHz)
      → Pipecat if installed, else media_loop
      → Silero/energy VAD → faster-whisper → grievance agent → TTS → μ-law
```

Signature validation uses `X-Twilio-Signature` when `TWILIO_AUTH_TOKEN` is set.
