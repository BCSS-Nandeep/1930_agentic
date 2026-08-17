from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.agents.graph import GIVE_UP, new_state, run_turn
from app.agents.tools import REGISTERED_TOOLS
from app.audit.service import write_audit
from app.auth.security import decode_token, get_current_user
from app.database.session import get_db
from app.models.orm import AIDecision, Call, Transcript, User
from app.schemas.api import AgentTurnIn, CallStartIn
from app.security.sanitize import mask_secrets
from app.services.cases import create_case_from_call, get_case
from app.services.events import publish, subscribe, unsubscribe

router = APIRouter(prefix="/api", tags=["agent"])

SESSIONS: dict[str, dict] = {}


def _ensure_call_session(call_id: str) -> dict:
    if call_id not in SESSIONS:
        SESSIONS[call_id] = new_state(call_id)
    return SESSIONS[call_id]


@router.get("/tools")
async def list_tools(_: User = Depends(get_current_user)):
    return {
        "registered": sorted(REGISTERED_TOOLS),
        "forbidden": ["execute_sql", "execute_shell", "arbitrary_http_request"],
    }


@router.post("/internal/calls")
async def start_call(body: CallStartIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    existing = (await db.execute(select(Call).where(Call.call_id == body.call_id))).scalar_one_or_none()
    if existing is None:
        db.add(Call(call_id=body.call_id, caller_phone=body.caller_phone, language=body.language))
        await db.commit()
    SESSIONS[body.call_id] = new_state(body.call_id)
    return {"call_id": body.call_id, "state": SESSIONS[body.call_id]}


@router.get("/internal/calls/{call_id}")
async def get_call_session(call_id: str, _: User = Depends(get_current_user)):
    state = SESSIONS.get(call_id)
    if state is None:
        raise HTTPException(status_code=404, detail="No active session for this call")
    return {"call_id": call_id, "state": state}


@router.post("/internal/agent/turn")
async def agent_turn(body: AgentTurnIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    state = body.state or _ensure_call_session(body.call_id)
    text = mask_secrets(body.text or "")
    state, reply, debug = run_turn(state, text)
    history = state.setdefault("history", [])
    if text:
        history.append(
            {
                "speaker": "caller",
                "original_text": text,
                "original_language": state.get("language") or "",
            }
        )
    if reply and reply != "__CREATE_CASE__":
        history.append({"speaker": "agent", "original_text": reply, "original_language": "en"})
    SESSIONS[body.call_id] = state
    db.add(
        AIDecision(
            call_id=body.call_id,
            agent_node=state.get("node") or "",
            input_reference=text[:500],
            output=(reply if reply != "__CREATE_CASE__" else "CREATE_CASE")[:1000],
            model=state.get("model") or "workflow-v1",
            confidence=0.8,
            tool_called=",".join(debug.get("tools") or []),
            result=state.get("fraud_type") or "",
        )
    )
    await db.commit()

    if state.get("aborted"):
        SESSIONS.pop(body.call_id, None)
        return {"reply": reply or GIVE_UP, "state": state, "debug": debug, "case": None}

    created = None
    if reply == "__CREATE_CASE__":
        collected = dict(state.get("collected") or {})
        collected["call_id"] = body.call_id
        collected["fraud_type"] = state.get("fraud_type") or "OTHER"
        collected["language"] = state.get("language") or "en"
        collected["phone"] = body.caller_phone
        collected["model"] = state.get("model") or "workflow-v1"
        case = await create_case_from_call(db, collected)
        call = (await db.execute(select(Call).where(Call.call_id == body.call_id))).scalar_one_or_none()
        if call:
            call.case_id = case.id
            call.end_time = datetime.now(timezone.utc)
            call.status = "COMPLETED"
            call.language = collected["language"]
            if call.start_time:
                start = call.start_time
                if start.tzinfo is None:
                    start = start.replace(tzinfo=timezone.utc)
                call.duration_seconds = max(0, int((call.end_time - start).total_seconds()))
            for item in history:
                db.add(
                    Transcript(
                        call_id=call.id,
                        speaker=item.get("speaker", "caller"),
                        original_text=item.get("original_text") or "",
                        translated_text=item.get("translated_text") or "",
                        original_language=item.get("original_language") or collected["language"],
                    )
                )
        await write_audit(db, user, "CREATE_CASE", "case", case.id, "", {"via": "agent"})
        await db.commit()
        loaded = await get_case(db, case.id)
        created = {
            "id": loaded.id,
            "case_number": loaded.case_number,
            "priority": loaded.priority.value,
            "ai_summary": loaded.ai_summary,
            "fraud_type": loaded.fraud_type.value,
        }
        await publish({"type": "case.created", "case_number": loaded.case_number, "id": loaded.id})
        reply = (
            f"Your grievance has been recorded. The case number is {created['case_number']}. "
            "An officer can review it on the dashboard. Thank you. This call will now end."
        )
        history.append({"speaker": "agent", "original_text": reply, "original_language": "en"})
        state["case_number"] = created["case_number"]
        state["done"] = True
        SESSIONS.pop(body.call_id, None)
    return {"reply": reply, "state": state, "debug": debug, "case": created}


@router.get("/events/stream")
async def stream(access_token: str | None = Query(default=None)):
    if not access_token:
        raise HTTPException(status_code=401, detail="Missing token")
    payload = decode_token(access_token)
    user_name = str(payload.get("username") or "officer")
    queue = subscribe()

    async def gen():
        try:
            yield {"event": "ready", "data": user_name}
            while True:
                item = await queue.get()
                yield {"event": item.get("type", "message"), "data": item}
        finally:
            unsubscribe(queue)

    return EventSourceResponse(gen())
