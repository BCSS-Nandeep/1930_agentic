"""Browser text chat for LAN testing. Same agent as Twilio / CLI."""

from __future__ import annotations

from pydantic import BaseModel

from fastapi import APIRouter, Header, HTTPException

from app.agent.agent import agent
from app.config import get_settings
from app.conversation.manager import SESSION_MANAGER
from app.conversation.session import SESSIONS

router = APIRouter()


class ChatIn(BaseModel):
    session_id: str | None = None
    text: str = ""
    interrupt: bool = False


class ChatOut(BaseModel):
    session_id: str
    reply: str
    done: bool = False
    next_field: str | None = None
    extracted: dict | None = None
    grievance: dict | None = None
    reply_tts: str | None = None
    phase: str | None = None
    interruption_generation: int | None = None
    trace_id: str | None = None
    latency: dict | None = None
    ticket_id: str | None = None


def _check_chat_auth(authorization: str | None) -> None:
    settings = get_settings()
    token = (settings.chat_api_token or "").strip()
    # Production always requires a configured token.
    if settings.app_env.lower() == "production":
        if not token:
            raise HTTPException(status_code=503, detail="Chat auth not configured")
        expected = f"Bearer {token}"
        if (authorization or "").strip() != expected:
            raise HTTPException(status_code=401, detail="Unauthorized")
        return
    # Development: token optional; if set, enforce it.
    if not token:
        return
    expected = f"Bearer {token}"
    if (authorization or "").strip() != expected:
        raise HTTPException(status_code=401, detail="Unauthorized")


def _payload(state, result) -> ChatOut:
    settings = get_settings()
    grievance = None
    if result.done:
        grievance = state.grievance.dump_public()
    extracted = result.debug.get("patch")
    # Avoid leaking extraction patches in production responses.
    if settings.app_env.lower() == "production" and not settings.debug:
        extracted = None
    return ChatOut(
        session_id=str(state.call_id),
        reply=result.reply,
        done=result.done,
        next_field=result.next_field,
        extracted=extracted,
        grievance=grievance,
        reply_tts=result.reply_tts or result.reply,
        phase=state.phase.value,
        interruption_generation=result.interruption_generation,
        trace_id=result.debug.get("trace_id"),
        latency=result.debug.get("latency") if settings.trace_logging_enabled else None,
        ticket_id=state.grievance.ticket_id if result.done else None,
    )


@router.post("/api/dev/chat", response_model=ChatOut)
async def dev_web_chat(
    body: ChatIn,
    authorization: str | None = Header(default=None),
) -> ChatOut:
    _check_chat_auth(authorization)
    state = SESSIONS.get(body.session_id) if body.session_id else None
    if state is None:
        if body.session_id:
            raise HTTPException(status_code=404, detail="Session expired. Start a new chat.")
        state = SESSIONS.create(caller_phone="web-chat")
        greet = await agent.turn(state, "")
        if not body.text.strip():
            return _payload(state, greet)

    if body.interrupt:
        SESSION_MANAGER.bump_interruption(state)

    result = await agent.turn(state, body.text)
    out = _payload(state, result)
    if result.done:
        SESSIONS.drop(str(state.call_id))
    return out
