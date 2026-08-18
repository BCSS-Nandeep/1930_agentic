from __future__ import annotations

import asyncio
import subprocess
import tempfile
import time
from pathlib import Path

from app.audio.normalization import normalize_for_tts
from app.audio.resampler import resample
from app.monitoring.logging import log_event
from app.monitoring.metrics import metrics
from app.tts.base import TTSProvider


class EspeakTTSProvider(TTSProvider):
    name = "espeak"

    async def synthesize(self, text: str) -> bytes:
        spoken = normalize_for_tts(text)
        t0 = time.perf_counter()
        pcm = await asyncio.to_thread(_espeak, spoken)
        metrics.observe_tts((time.perf_counter() - t0) * 1000)
        log_event("TTS", "first_audio", provider="espeak", bytes=len(pcm))
        return pcm


def _espeak(text: str) -> bytes:
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "out.wav"
        r = subprocess.run(
            ["espeak-ng", "-v", "hi", "-s", "140", "-w", str(wav), text[:800]],
            capture_output=True,
        )
        if r.returncode != 0 or not wav.exists():
            r = subprocess.run(
                ["espeak", "-v", "hi", "-s", "140", "-w", str(wav), text[:800]],
                capture_output=True,
            )
        if not wav.exists():
            raise RuntimeError("espeak-ng not installed")
        import wave

        with wave.open(str(wav), "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            rate = wf.getframerate()
        if rate != 16000:
            frames = resample(frames, rate, 16000)
        return frames
