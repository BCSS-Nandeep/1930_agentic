from __future__ import annotations

import asyncio
import io
import time
import wave

from app.config import get_settings
from app.monitoring.logging import log_event
from app.monitoring.metrics import metrics
from app.stt.base import STTProvider


class FasterWhisperProvider(STTProvider):
    name = "faster_whisper"

    def __init__(self) -> None:
        self._model = None

    def _load(self):
        if self._model is not None:
            return self._model
        s = get_settings()
        from faster_whisper import WhisperModel

        self._model = WhisperModel(s.whisper_model, device=s.whisper_device, compute_type=s.whisper_compute_type)
        log_event("STT", "whisper_loaded", model=s.whisper_model, device=s.whisper_device)
        return self._model

    async def transcribe(self, pcm16_16k: bytes, language: str | None = None) -> str:
        if not pcm16_16k:
            return ""
        t0 = time.perf_counter()
        try:
            text = await asyncio.to_thread(self._transcribe_sync, pcm16_16k, language)
        except Exception as exc:
            metrics.stt_errors += 1
            log_event("STT", "error", error=str(exc)[:200])
            return ""
        metrics.observe_stt((time.perf_counter() - t0) * 1000)
        log_event("STT", "transcript_ready", ms=int((time.perf_counter() - t0) * 1000), text=text[:120])
        return text

    def _transcribe_sync(self, pcm16_16k: bytes, language: str | None) -> str:
        model = self._load()
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(pcm16_16k)
        lang = None if language in (None, "hi", "hi-en") else language
        if language and language.startswith("hi"):
            lang = "hi"
        elif language and language.startswith("en"):
            lang = "en"
        segments, _ = model.transcribe(io.BytesIO(buf.getvalue()), language=lang, vad_filter=True)
        return " ".join(seg.text for seg in segments).strip()
