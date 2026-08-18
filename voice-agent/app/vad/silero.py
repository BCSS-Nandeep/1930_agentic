"""Silero VAD wrapper. Falls back to energy VAD if torch/silero unavailable."""

from __future__ import annotations

from app.audio.preprocessing import is_speech_energy
from app.config import get_settings
from app.monitoring.logging import log_event


class SileroVAD:
    def __init__(self) -> None:
        self._model = None
        self._use_energy = False
        s = get_settings()
        self.threshold = s.vad_threshold
        self.min_speech_ms = s.vad_min_speech_ms
        self.min_silence_ms = s.vad_min_silence_ms
        try:
            import torch

            self._model, _utils = torch.hub.load(repo_or_dir="snakers4/silero-vad", model="silero_vad", trust_repo=True)
            self._get_speech_timestamps = _utils[0]
            log_event("VAD", "silero_ready")
        except Exception as exc:
            self._use_energy = True
            log_event("VAD", "silero_fallback_energy", error=str(exc)[:160])

    def speech_in_chunk(self, pcm16_16k: bytes) -> bool:
        if self._use_energy or self._model is None:
            return is_speech_energy(pcm16_16k, threshold=int(self.threshold * 800))
        import torch

        import array

        samples = array.array("h")
        samples.frombytes(pcm16_16k)
        tensor = torch.tensor(samples, dtype=torch.float32) / 32768.0
        if tensor.numel() < 512:
            return False
        with torch.no_grad():
            prob = self._model(tensor, 16000).item()
        return prob >= self.threshold


def pipecat_vad_params():
    s = get_settings()
    try:
        from pipecat.audio.vad.vad_analyzer import VADParams

        return VADParams(
            confidence=s.vad_threshold,
            start_secs=max(s.vad_min_speech_ms / 1000.0, 0.1),
            stop_secs=max(s.vad_min_silence_ms / 1000.0, 0.3),
        )
    except Exception:
        return None
