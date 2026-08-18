"""IndicF5 provider. Loads only when TTS_PROVIDER=indicf5 and weights exist."""

from __future__ import annotations

from pathlib import Path

from app.config import get_settings
from app.tts.base import TTSProvider


class IndicF5Provider(TTSProvider):
    name = "indicf5"

    def __init__(self) -> None:
        self._ready = False
        self._error = "IndicF5 not loaded"

    def load(self) -> None:
        s = get_settings()
        path = s.indicf5_model_path
        if path and not Path(path).exists():
            self._error = f"IndicF5 path missing: {path}"
            raise RuntimeError(self._error)
        try:
            import torch  # noqa: F401
        except ImportError as exc:
            self._error = "IndicF5 requires torch. Install GPU stack or use TTS_PROVIDER=edge."
            raise RuntimeError(self._error) from exc
        self._error = (
            "IndicF5 checkpoint is not bundled. Download via scripts/download_models.py "
            "and set INDICF5_MODEL_PATH. Until then use TTS_PROVIDER=edge."
        )
        raise RuntimeError(self._error)

    async def synthesize(self, text: str) -> bytes:
        self.load()
        return b""
