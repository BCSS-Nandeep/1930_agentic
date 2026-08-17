# Voice agent

## Working

- WebSocket call session
- Turn-taking on final utterances
- Interrupt message type
- Windows SAPI TTS
- Browser SpeechRecognition (Chrome) or typed text
- Backend LID + workflow (no direct DB)

## Partial

- Energy/VAD: relies on browser end-of-speech; Silero VAD **not loaded**
- Barge-in: client can send `interrupt`; full-duplex cancellation is limited on SAPI playback
- Latency: measured at runtime; not claimed < 2.5s

## NOT IMPLEMENTED on this host

- LiveKit SIP / PSTN test number
- Pipecat streaming pipeline process
- IndicConformer ASR weights
- IndicF5 / Indic Parler-TTS weights
- IndicLID neural model (heuristic LID is used)
- IndicTrans2

## LiveKit / SIP (when you have a test trunk)

Set `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `LIVEKIT_SIP_TRUNK_ID`, `POC_TEST_SIP_NUMBER`.

Do not use 1930. Provision a disposable DID.

Then run a Pipecat LiveKit transport worker (not bundled until those packages install cleanly on Python 3.12 + this GPU).
