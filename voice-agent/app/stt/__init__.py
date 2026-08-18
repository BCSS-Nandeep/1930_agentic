from app.config import get_settings
from app.stt.base import STTProvider
from app.stt.faster_whisper import FasterWhisperProvider
from app.stt.indicconformer import IndicConformerProvider


def get_stt() -> STTProvider:
    s = get_settings()
    if s.stt_provider == "indicconformer" and s.indicconformer_enabled:
        return IndicConformerProvider()
    return FasterWhisperProvider()
