from __future__ import annotations

import json
import os
import subprocess
import tempfile
import uuid
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

API = os.getenv("GRIEVANCE_API_URL", "http://127.0.0.1:8000")
SERVICE_TOKEN = os.getenv("SERVICE_TOKEN", "change-me-service-token")
TTS_PROVIDER = os.getenv("TTS_PROVIDER", "sapi")
ASR_PROVIDER = os.getenv("ASR_PROVIDER", "browser_or_faster_whisper")
LIVEKIT_URL = os.getenv("LIVEKIT_URL", "")

app = FastAPI(title="CYB-POC Voice Agent")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:3001"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

HEADERS = {"X-Service-Token": SERVICE_TOKEN, "Content-Type": "application/json"}


class SpeechRecognitionService:
    def __init__(self) -> None:
        self.provider = ASR_PROVIDER
        self._whisper = None
        if self.provider in {"faster_whisper", "indicconformer"}:
            try:
                from faster_whisper import WhisperModel  # type: ignore

                self._whisper = WhisperModel(os.getenv("ASR_MODEL", "base"), device="cpu")
                self.provider = "faster_whisper"
            except Exception:
                self._whisper = None
                self.provider = "browser_stt_fallback"

    def transcribe(self, wav_path: str, language: str | None = None) -> str:
        if self.provider == "indicconformer":
            # IndicConformer weights are not bundled in this POC environment.
            raise RuntimeError("IndicConformer ASR: NOT IMPLEMENTED (model weights not installed)")
        if self._whisper is None:
            return ""
        segments, _ = self._whisper.transcribe(wav_path, language=language)
        return " ".join(s.text for s in segments).strip()


class TextToSpeechService:
    def synthesize(self, text: str) -> bytes:
        if TTS_PROVIDER in {"indicf5", "indicparler"}:
            # Model inference path exists as a stub until GPU weights are loaded.
            pass
        return _sapi_wav(text)


class IndicF5TTS(TextToSpeechService):
    """Adapter. NOT IMPLEMENTED until IndicF5 checkpoint is downloaded."""


class IndicParlerTTS(TextToSpeechService):
    """Adapter. NOT IMPLEMENTED until Indic Parler-TTS checkpoint is downloaded."""


def _sapi_wav(text: str) -> bytes:
    safe = text.replace("'", " ").replace('"', " ")[:800]
    out = Path(tempfile.gettempdir()) / f"cyb-tts-{uuid.uuid4()}.wav"
    ps = f"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.Rate = 0
$s.SetOutputToWaveFile('{out.as_posix()}')
$s.Speak('{safe}')
$s.Dispose()
"""
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        check=False,
        capture_output=True,
        timeout=30,
    )
    if out.exists():
        data = out.read_bytes()
        out.unlink(missing_ok=True)
        return data
    return b""


asr = SpeechRecognitionService()
tts = TextToSpeechService()


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "asr_provider": asr.provider,
        "tts_provider": TTS_PROVIDER if Path else "sapi",
        "indicconformer": "NOT IMPLEMENTED",
        "indicf5": "NOT IMPLEMENTED",
        "indiclid": "heuristic on backend",
        "livekit_sip": "configured" if LIVEKIT_URL else "NOT IMPLEMENTED — set LIVEKIT_* and a test SIP trunk",
        "not_official_1930": True,
    }


@app.post("/sip/livekit/webhook")
async def livekit_webhook():
    if not LIVEKIT_URL:
        return {"status": "NOT IMPLEMENTED", "reason": "LIVEKIT_URL empty; use /call console WebSocket"}
    return {"status": "accepted"}


@app.websocket("/ws/call")
async def call_socket(ws: WebSocket):
    await ws.accept()
    call_id = str(uuid.uuid4())
    state = None
    async with httpx.AsyncClient(timeout=30.0) as client:
        await client.post(f"{API}/api/internal/calls", headers=HEADERS, json={"call_id": call_id, "caller_phone": "poc-console"})
        first = await client.post(
            f"{API}/api/internal/agent/turn",
            headers=HEADERS,
            json={"call_id": call_id, "text": ""},
        )
        first.raise_for_status()
        payload = first.json()
        state = payload["state"]
        await _speak(ws, payload["reply"], state, asr.provider)
        try:
            while True:
                message = await ws.receive_text()
                data = json.loads(message)
                mtype = data.get("type")
                if mtype == "end":
                    await ws.send_text(json.dumps({"type": "session_end", "call_id": call_id}))
                    break
                if mtype == "interrupt":
                    await ws.send_text(json.dumps({"type": "interrupted"}))
                    continue
                text = ""
                if mtype == "transcript":
                    text = data.get("text") or ""
                elif mtype == "audio_b64":
                    # Optional server ASR path
                    text = ""
                if not text.strip():
                    continue
                turn = await client.post(
                    f"{API}/api/internal/agent/turn",
                    headers=HEADERS,
                    json={"call_id": call_id, "text": text, "state": state, "caller_phone": data.get("caller_phone") or "poc-console"},
                )
                turn.raise_for_status()
                payload = turn.json()
                state = payload["state"]
                await _speak(ws, payload["reply"], state, asr.provider, payload.get("case"), payload.get("debug"))
                if state.get("done"):
                    await ws.send_text(json.dumps({"type": "session_end", "call_id": call_id, "case": payload.get("case")}))
                    break
        except WebSocketDisconnect:
            return


async def _speak(ws: WebSocket, text: str, state: dict, asr_provider: str, case=None, debug=None) -> None:
    audio = tts.synthesize(text)
    await ws.send_text(
        json.dumps(
            {
                "type": "agent_turn",
                "text": text,
                "node": state.get("node"),
                "language": state.get("language"),
                "fraud_type": state.get("fraud_type"),
                "asr_provider": asr_provider,
                "tts_provider": "windows_sapi",
                "audio_b64": __import__("base64").b64encode(audio).decode("ascii") if audio else "",
                "audio_mime": "audio/wav",
                "case": case,
                "debug": debug,
            }
        )
    )


@app.get("/")
async def root():
    return {"service": "voice-agent", "ws": "/ws/call"}
