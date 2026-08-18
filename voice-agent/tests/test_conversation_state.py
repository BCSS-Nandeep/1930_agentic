import pytest

from app.agent.agent import GrievanceAgent
from app.conversation.session import SESSIONS


@pytest.mark.asyncio
async def test_correction_50000_to_45000():
    agent = GrievanceAgent()
    s = SESSIONS.create(caller_phone="999")
    await agent.turn(s, "")
    await agent.turn(s, "Mere account se 50000 rupaye UPI se chale gaye aaj subah SBI se.")
    assert s.grievance.financial_loss.amount == 50000
    await agent.turn(s, "Actually amount 45,000 tha.")
    assert s.grievance.financial_loss.amount == 45000
    assert any(c.field == "financial_loss.amount" for c in s.grievance.corrections)
    SESSIONS.drop(str(s.call_id))


@pytest.mark.asyncio
async def test_otp_not_stored_in_grievance():
    agent = GrievanceAgent()
    s = SESSIONS.create()
    await agent.turn(s, "")
    result = await agent.turn(s, "Mera OTP 123456 hai")
    assert "OTP" in result.reply or "otp" in result.reply.lower() or "share na" in result.reply.lower()
    dumped = s.grievance.dump_public()
    blob = str(dumped)
    assert "123456" not in blob
    SESSIONS.drop(str(s.call_id))


@pytest.mark.asyncio
async def test_new_call_isolation():
    agent = GrievanceAgent()
    a = SESSIONS.create()
    b = SESSIONS.create()
    await agent.turn(a, "")
    await agent.turn(a, "Mere account se pachaas hazaar UPI se chale gaye.")
    await agent.turn(b, "")
    assert b.grievance.financial_loss.amount is None
    assert str(a.call_id) != str(b.call_id)
    SESSIONS.drop(str(a.call_id))
    SESSIONS.drop(str(b.call_id))


@pytest.mark.asyncio
async def test_incomplete_cannot_finalize_without_confirm():
    agent = GrievanceAgent()
    s = SESSIONS.create()
    await agent.turn(s, "")
    r = await agent.turn(s, "Mere account se 50000 UPI se chale gaye.")
    assert r.done is False
    assert s.grievance.confirmed is False
    SESSIONS.drop(str(s.call_id))


@pytest.mark.asyncio
async def test_web_chat_greeting_and_turn():
    from app.api.dev_web import ChatIn, dev_web_chat

    greet = await dev_web_chat(ChatIn(text=""))
    assert greet.session_id
    assert "Namaste" in greet.reply or "grievance" in greet.reply.lower()
    turn = await dev_web_chat(ChatIn(session_id=greet.session_id, text="Mere account se 50000 rupaye chale gaye."))
    assert turn.done is False
    assert turn.reply
    SESSIONS.drop(greet.session_id)
