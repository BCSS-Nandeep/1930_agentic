from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.config import get_settings
from app.conversation.session import SESSIONS

router = APIRouter()


@router.get("/debug/session/{call_id}")
async def debug_session(call_id: str):
    """Local debugging only. Hard-disabled in production regardless of DEBUG."""
    settings = get_settings()
    if settings.app_env.lower() == "production" or not settings.debug:
        raise HTTPException(status_code=404, detail="Not found")
    snap = SESSIONS.snapshot(call_id)
    if snap is None:
        raise HTTPException(status_code=404, detail="No session")
    return snap
