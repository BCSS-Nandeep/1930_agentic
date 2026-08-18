from __future__ import annotations

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from app.config import get_settings
from app.conversation.session import SESSIONS
from app.monitoring.logging import log_event
from app.pipeline.media_loop import run_media_session
from app.pipeline.pipecat_pipeline import run_pipecat_session
from app.telephony.twilio import TwilioTelephony

router = APIRouter()
telephony = TwilioTelephony()


@router.post("/api/twilio/incoming")
async def twilio_incoming(request: Request):
    s = get_settings()
    form = dict((await request.form()).items())
    if s.verify_twilio_signature and s.twilio_auth_token:
        try:
            from twilio.request_validator import RequestValidator

            signature = request.headers.get("X-Twilio-Signature", "")
            url = (s.public_base_url.rstrip("/") + "/api/twilio/incoming") if s.public_base_url else str(request.url)
            ok = RequestValidator(s.twilio_auth_token).validate(url, form, signature)
            if not ok:
                log_event("CALL", "twilio_signature_failed")
                return Response(content="invalid signature", status_code=403)
        except ImportError:
            pass
    caller = str(form.get("From") or "")
    call_sid = str(form.get("CallSid") or "")
    state = SESSIONS.create(caller_phone=caller, stream_sid=call_sid)
    log_event("CALL", "incoming", call_id=str(state.call_id), from_number=caller[-4:] if caller else "")
    xml = telephony.incoming_twiml(s.public_stream_url(call_id=str(state.call_id)), call_id=str(state.call_id))
    return Response(content=xml, media_type="application/xml")


@router.websocket("/api/twilio/media-stream")
async def twilio_media(ws: WebSocket, call_id: str | None = None):
    await ws.accept()
    state = SESSIONS.get(call_id) if call_id else None
    if state is None:
        state = SESSIONS.create(caller_phone="", stream_sid="")
    log_event("CALL", "media_stream_open", call_id=str(state.call_id))
    try:
        await run_pipecat_session(ws, state)
    except WebSocketDisconnect:
        log_event("CALL", "ended", call_id=str(state.call_id), reason="websocket")
    except Exception as exc:
        log_event("PIPECAT", "failed_fallback_media_loop", error=str(exc)[:240])
        try:
            await run_media_session(ws, state)
        except Exception as exc2:
            log_event("CALL", "media_loop_failed", error=str(exc2)[:240])
