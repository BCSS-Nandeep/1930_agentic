from __future__ import annotations

from app.stt.base import STTProvider


class IndicConformerProvider(STTProvider):
    name = "indicconformer"

    async def transcribe(self, pcm16_16k: bytes, language: str | None = None) -> str:
        raise RuntimeError(
            "IndicConformer weights are not loaded. Set INDICCONFORMER_ENABLED=true "
            "and INDICCONFORMER_MODEL_PATH after running scripts/download_models.py"
        )
