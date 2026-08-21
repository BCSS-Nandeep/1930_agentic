"""IndicF5 open-source Indian TTS provider (AI4Bharat).

Requires optional deps: torch, transformers, soundfile, huggingface_hub.
Returns PCM s16le mono 16 kHz for the voice pipeline.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import numpy as np

from app.audio.normalization import normalize_for_tts
from app.audio.resampler import resample
from app.config import get_settings
from app.monitoring.logging import log_event
from app.monitoring.metrics import metrics
from app.tts.base import TTSProvider

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CACHE_DIR = ROOT / "data" / "models" / "indicf5"


class IndicF5Provider(TTSProvider):
    name = "indicf5"

    def __init__(self) -> None:
        self._ready = False
        self._error = "IndicF5 not loaded"
        self._model = None
        self._ref_audio: str = ""
        self._ref_text: str = ""
        self._sample_rate = 24000
        self._device = "cpu"

    def load(self) -> None:
        if self._ready:
            return
        s = get_settings()
        try:
            import torch  # noqa: F401
            from transformers import AutoModel
        except ImportError as exc:
            self._error = (
                "IndicF5 requires torch + transformers. "
                "Install optional GPU stack or keep TTS_PROVIDER=edge."
            )
            raise RuntimeError(self._error) from exc

        model_id = (s.indicf5_model_path or s.indicf5_repo_id or "ai4bharat/IndicF5").strip()
        if s.indicf5_model_path:
            path = Path(s.indicf5_model_path)
            if not path.exists():
                self._error = f"IndicF5 path missing: {path}"
                raise RuntimeError(self._error)
            model_id = str(path)

        self._device = self._resolve_device(s.tts_device)
        self._sample_rate = int(s.indicf5_sample_rate or 24000)
        self._ref_text = (s.indicf5_ref_text or "").strip()
        self._ref_audio = self._resolve_ref_audio(s)

        log_event(
            "TTS",
            "indicf5_loading",
            model=model_id,
            device=self._device,
            ref=Path(self._ref_audio).name,
        )
        try:
            model = AutoModel.from_pretrained(model_id, trust_remote_code=True)
            if hasattr(model, "to"):
                model = model.to(self._device)
            if hasattr(model, "eval"):
                model.eval()
            self._model = model
        except Exception as exc:
            self._error = f"IndicF5 load failed: {exc}"[:300]
            raise RuntimeError(self._error) from exc

        self._ready = True
        self._error = ""
        log_event("TTS", "indicf5_ready", device=self._device)

    def _resolve_device(self, configured: str) -> str:
        requested = (configured or "cpu").lower().strip()
        try:
            import torch
        except ImportError:
            return "cpu"
        if requested.startswith("cuda") and torch.cuda.is_available():
            return "cuda"
        return "cpu"

    def _resolve_ref_audio(self, s) -> str:
        if s.indicf5_ref_audio:
            path = Path(s.indicf5_ref_audio)
            if not path.exists():
                raise RuntimeError(f"INDICF5_REF_AUDIO missing: {path}")
            return str(path)

        cache_dir = DEFAULT_CACHE_DIR
        cache_dir.mkdir(parents=True, exist_ok=True)
        prompt_rel = (s.indicf5_ref_prompt_file or "prompts/PAN_F_HAPPY_00001.wav").lstrip("/")
        local = cache_dir / Path(prompt_rel).name
        if local.exists() and local.stat().st_size > 1000:
            return str(local)

        # Download bundled prompt from the HF model repo (same as IndicF5 README).
        try:
            from huggingface_hub import hf_hub_download
        except ImportError as exc:
            raise RuntimeError(
                "Set INDICF5_REF_AUDIO to a local WAV, or install huggingface_hub "
                "to auto-download the default IndicF5 prompt."
            ) from exc

        repo = (s.indicf5_repo_id or "ai4bharat/IndicF5").strip()
        downloaded = hf_hub_download(
            repo_id=repo,
            filename=prompt_rel,
            local_dir=str(cache_dir),
            local_dir_use_symlinks=False,
        )
        return str(downloaded)

    def _synthesize_sync(self, text: str) -> bytes:
        assert self._model is not None
        spoken = normalize_for_tts(text)[:800]
        if not spoken:
            spoken = "।"

        audio = self._model(
            spoken,
            ref_audio_path=self._ref_audio,
            ref_text=self._ref_text,
        )
        pcm = _to_pcm16(audio, src_rate=self._sample_rate, dst_rate=16000)
        return pcm

    async def synthesize(self, text: str) -> bytes:
        if not self._ready:
            self.load()
        t0 = time.perf_counter()
        pcm = await asyncio.to_thread(self._synthesize_sync, text)
        metrics.observe_tts((time.perf_counter() - t0) * 1000)
        log_event(
            "TTS",
            "first_audio",
            provider="indicf5",
            ms=int((time.perf_counter() - t0) * 1000),
            bytes=len(pcm),
        )
        return pcm


def _to_pcm16(audio, src_rate: int, dst_rate: int) -> bytes:
    arr = np.asarray(audio)
    if arr.ndim > 1:
        arr = arr.reshape(-1)
    if arr.dtype == np.int16:
        pcm = arr.tobytes()
    else:
        arr = arr.astype(np.float32)
        peak = float(np.max(np.abs(arr))) if arr.size else 0.0
        if peak > 1.0:
            arr = arr / peak
        arr = np.clip(arr, -1.0, 1.0)
        pcm = (arr * 32767.0).astype(np.int16).tobytes()
    if src_rate != dst_rate:
        pcm = resample(pcm, src_rate, dst_rate)
    return pcm
