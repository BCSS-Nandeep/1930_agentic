from __future__ import annotations

import asyncio
import io
import time
import wave

from app.audio.normalization import normalize_for_tts
from app.audio.resampler import resample
from app.config import get_settings
from app.monitoring.logging import log_event
from app.monitoring.metrics import metrics
from app.tts.base import TTSProvider


class EdgeTTSProvider(TTSProvider):
    name = "edge"

    async def synthesize(self, text: str) -> bytes:
        import edge_tts

        s = get_settings()
        spoken = normalize_for_tts(text)
        t0 = time.perf_counter()
        communicate = edge_tts.Communicate(spoken, s.tts_voice)
        mp3 = io.BytesIO()
        try:
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    mp3.write(chunk["data"])
        except Exception as exc:
            metrics.tts_errors += 1
            log_event("TTS", "edge_error", error=str(exc)[:200])
            raise
        pcm = await asyncio.to_thread(_mp3_to_pcm16, mp3.getvalue())
        metrics.observe_tts((time.perf_counter() - t0) * 1000)
        log_event("TTS", "first_audio", provider="edge", ms=int((time.perf_counter() - t0) * 1000), bytes=len(pcm))
        return pcm


def _mp3_to_pcm16(mp3: bytes) -> bytes:
    try:
        from pydub import AudioSegment
    except ImportError:
        return _ffmpeg_pcm(mp3)
    seg = AudioSegment.from_file(io.BytesIO(mp3), format="mp3")
    seg = seg.set_channels(1).set_frame_rate(16000).set_sample_width(2)
    return seg.raw_data


def _ffmpeg_pcm(mp3: bytes) -> bytes:
    import subprocess
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "in.mp3"
        dst = Path(td) / "out.wav"
        src.write_bytes(mp3)
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(src), "-ac", "1", "-ar", "16000", "-f", "wav", str(dst)],
            check=True,
            capture_output=True,
        )
        with wave.open(str(dst), "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            rate = wf.getframerate()
        if rate != 16000:
            frames = resample(frames, rate, 16000)
        return frames
