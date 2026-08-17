from __future__ import annotations

import asyncio

import httpx
from fastapi import APIRouter, Depends

from app.auth.security import get_current_user
from app.config import get_settings
from app.models.orm import User
from app.services.llm import ping as llm_ping

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


@router.get("/status")
async def integration_status(_: User = Depends(get_current_user)):
    s = get_settings()
    llm = await asyncio.to_thread(llm_ping)
    livekit = {"ok": False, "url": s.livekit_url, "error": "not probed"}
    http_url = s.livekit_url.replace("ws://", "http://").replace("wss://", "https://").rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            r = await client.get(http_url + "/")
            livekit = {"ok": r.status_code < 500, "url": s.livekit_url, "http_status": r.status_code}
    except Exception as exc:
        livekit = {"ok": False, "url": s.livekit_url, "error": str(exc)}

    return {
        "llm": llm,
        "livekit": livekit,
        "database": {
            "ok": True,
            "engine": "sqlite" if s.resolved_database_url.startswith("sqlite") else "postgres",
            "url_scheme": s.resolved_database_url.split(":")[0],
        },
        "notice": "LiveKit SIP is not required for API functional tests. Use /api/internal/agent/turn.",
    }
