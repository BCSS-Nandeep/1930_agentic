from app.config import get_settings
from app.monitoring.logging import log_event
from app.tts.base import TTSProvider
from app.tts.edge import EdgeTTSProvider
from app.tts.espeak import EspeakTTSProvider
from app.tts.indicf5 import IndicF5Provider

_tts: TTSProvider | None = None


def get_tts() -> TTSProvider:
    global _tts
    if _tts is not None:
        return _tts
    s = get_settings()
    if s.tts_provider == "indicf5":
        try:
            p = IndicF5Provider()
            p.load()
            _tts = p
            return _tts
        except Exception as exc:
            log_event("TTS", "indicf5_unavailable", error=str(exc)[:200], fallback=s.tts_fallback)
    if s.tts_provider == "espeak":
        _tts = EspeakTTSProvider()
    else:
        _tts = EdgeTTSProvider()
    return _tts


async def synthesize(text: str) -> bytes:
    try:
        return await get_tts().synthesize(text)
    except Exception as exc:
        log_event("TTS", "primary_failed", error=str(exc)[:200])
        fallback = s_fallback()
        return await fallback.synthesize(text)


def s_fallback() -> TTSProvider:
    s = get_settings()
    if s.tts_fallback == "edge":
        return EdgeTTSProvider()
    return EspeakTTSProvider()
