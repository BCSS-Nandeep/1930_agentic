from __future__ import annotations

from fastapi import APIRouter

from app.config import get_settings
from app.monitoring.metrics import metrics

router = APIRouter()


@router.get("/health")
async def health():
    s = get_settings()
    twilio = "configured" if s.twilio_configured else "not_configured"
    llm = "ready" if s.llm_configured else "heuristic_fallback"
    tts = s.tts_provider
    if tts == "indicf5":
        tts = f"indicf5 (fallback={s.tts_fallback})"
    return {
        "status": "ok",
        "twilio": twilio,
        "stt": s.stt_provider,
        "llm": llm,
        "tts": tts,
        "vad": "silero",
        "notice": "POC — not official 1930 / NCRP",
        "metrics": metrics.snapshot(),
    }
