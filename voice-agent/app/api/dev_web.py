"""Browser text chat for LAN testing. Same agent as Twilio / CLI."""

from __future__ import annotations

from pydantic import BaseModel

from fastapi import APIRouter, HTTPException

from app.agent.agent import agent
from app.conversation.session import SESSIONS

router = APIRouter()


class ChatIn(BaseModel):
    session_id: str | None = None
    text: str = ""


class ChatOut(BaseModel):
    session_id: str
    reply: str
    done: bool = False
    next_field: str | None = None
    extracted: dict | None = None
    grievance: dict | None = None


def _payload(state, result) -> ChatOut:
    grievance = None
    if result.done:
        grievance = state.grievance.dump_public()
    return ChatOut(
        session_id=str(state.call_id),
        reply=result.reply,
        done=result.done,
        next_field=result.next_field,
        extracted=result.debug.get("patch"),
        grievance=grievance,
    )


@router.post("/api/dev/chat", response_model=ChatOut)
async def dev_web_chat(body: ChatIn) -> ChatOut:
    state = SESSIONS.get(body.session_id) if body.session_id else None
    if state is None:
        if body.session_id:
            raise HTTPException(status_code=404, detail="Session expired. Start a new chat.")
        state = SESSIONS.create(caller_phone="web-chat")
        greet = await agent.turn(state, "")
        if not body.text.strip():
            return _payload(state, greet)

    result = await agent.turn(state, body.text)
    out = _payload(state, result)
    if result.done:
        SESSIONS.drop(str(state.call_id))
    return out
