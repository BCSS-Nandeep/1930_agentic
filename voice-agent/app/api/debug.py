"""Internal architecture X-ray endpoints (disabled in production unless TRACE_DEBUG_API)."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException

from app.config import get_settings
from app.conversation.session import SESSIONS
from app.monitoring.metrics import metrics
from app.monitoring.trace import TRACE_STORE

router = APIRouter()


def _trace_api_allowed(authorization: str | None) -> None:
    settings = get_settings()
    # Production: require chat token + explicit allow (or DEBUG).
    if settings.app_env.lower() == "production":
        if not settings.debug and not getattr(settings, "trace_debug_api", False):
            raise HTTPException(status_code=404, detail="Not found")
        token = (settings.chat_api_token or "").strip()
        if not token or (authorization or "").strip() != f"Bearer {token}":
            raise HTTPException(status_code=401, detail="Unauthorized")
        return
    # Dev: optional token if configured
    token = (settings.chat_api_token or "").strip()
    if token and (authorization or "").strip() != f"Bearer {token}":
        raise HTTPException(status_code=401, detail="Unauthorized")


@router.get("/debug/session/{call_id}")
async def debug_session(call_id: str, authorization: str | None = Header(default=None)):
    """Local debugging only. Hard-disabled in production unless TRACE_DEBUG_API."""
    settings = get_settings()
    if settings.app_env.lower() == "production" and not settings.debug and not getattr(settings, "trace_debug_api", False):
        raise HTTPException(status_code=404, detail="Not found")
    if settings.app_env.lower() == "production":
        _trace_api_allowed(authorization)
    elif not settings.debug and not settings.trace_logging_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    snap = SESSIONS.snapshot(call_id)
    if snap is None:
        raise HTTPException(status_code=404, detail="No session")
    return snap


@router.get("/api/dev/trace/{trace_id}")
async def get_trace(trace_id: str, authorization: str | None = Header(default=None)):
    """Reconstruct one turn's architecture X-ray from in-memory store."""
    _trace_api_allowed(authorization)
    tr = TRACE_STORE.get(trace_id)
    if tr is None:
        raise HTTPException(status_code=404, detail="Trace not found (evicted or never stored)")
    return tr.to_dict()


@router.get("/api/dev/trace/{trace_id}/timeline")
async def get_trace_timeline(trace_id: str, authorization: str | None = Header(default=None)):
    _trace_api_allowed(authorization)
    tr = TRACE_STORE.get(trace_id)
    if tr is None:
        raise HTTPException(status_code=404, detail="Trace not found")
    return {"trace_id": trace_id, "timeline": tr.timeline_text(), "latency": tr.latency_breakdown()}


@router.get("/api/dev/trace/session/{session_id}")
async def get_session_traces(session_id: str, authorization: str | None = Header(default=None)):
    _trace_api_allowed(authorization)
    traces = TRACE_STORE.for_session(session_id)
    return {
        "session_id": session_id,
        "turns": [
            {
                "trace_id": t.trace_id,
                "turn_id": t.turn_id,
                "action": t.agent_action,
                "phase": t.current_phase,
                "latency": t.latency_breakdown(),
                "finance": t.facts_after,
                "reply": t.final_reply_summary,
            }
            for t in traces
        ],
        "timelines": [t.timeline_text() for t in traces],
    }


@router.get("/api/dev/metrics/latency")
async def latency_metrics(authorization: str | None = Header(default=None)):
    _trace_api_allowed(authorization)
    return metrics.snapshot()
