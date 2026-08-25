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
    provider = (s.tts_provider or "edge").lower().strip()
    if provider == "indicf5":
        try:
            p = IndicF5Provider()
            p.load()
            _tts = p
            return _tts
        except Exception as exc:
            log_event("TTS", "indicf5_unavailable", error=str(exc)[:200], fallback=s.tts_fallback)
            _tts = _make_fallback(s.tts_fallback)
            return _tts
    if provider == "espeak":
        _tts = EspeakTTSProvider()
    else:
        _tts = EdgeTTSProvider()
    return _tts


def reset_tts() -> None:
    """Clear cached provider (tests / runtime config changes)."""
    global _tts
    _tts = None


async def synthesize(text: str) -> bytes:
    from app.agent.response_formatter import format_agent_reply_for_tts

    spoken = format_agent_reply_for_tts(text)
    try:
        return await get_tts().synthesize(spoken)
    except Exception as exc:
        log_event("TTS", "primary_failed", error=str(exc)[:200])
        fallback = _make_fallback(get_settings().tts_fallback)
        return await fallback.synthesize(spoken)


def _make_fallback(name: str | None) -> TTSProvider:
    if (name or "").lower().strip() == "edge":
        return EdgeTTSProvider()
    return EspeakTTSProvider()


def s_fallback() -> TTSProvider:
    return _make_fallback(get_settings().tts_fallback)
