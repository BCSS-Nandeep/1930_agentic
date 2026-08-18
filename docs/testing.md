# Testing

## Unit (no Twilio, no GPU)

```bash
cd voice-agent
python -m pytest -q
```

Covers schema, extraction, question engine, OTP redaction, corrections, call isolation, μ-law roundtrip.

```bash
cd backend
PYTHONPATH=. pytest -q
```

## Text agent

```bash
cd voice-agent
python -m app.dev_chat
```

```bash
python scripts/e2e_uttarakhand.py
```

## Audio without Twilio

```bash
pip install faster-whisper
python -m app.test_audio /path/to/mono16.wav
```

## Twilio

See `docs/twilio.md`. Then call the DID and walk:

1. "Mere account se pachaas hazaar rupaye chale gaye."
2. "Aaj subah."
3. "UPI."
4. Correct one value.
5. Confirm.
6. Hang up, call again — previous data must not appear.

Latency is logged per turn; do not treat 800–1500 ms as guaranteed until measured on a real call.
