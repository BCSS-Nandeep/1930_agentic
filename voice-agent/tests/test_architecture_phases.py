"""Architecture evolution tests — phases 1–10 focused."""

from __future__ import annotations

import pytest

from app.agent.actions import ActionType
from app.agent.agent import GrievanceAgent
from app.agent.context_builder import build_context
from app.agent.dialogue_policy import ConversationAction
from app.agent.intent_router import FastIntent, route_fast_intent
from app.agent.llm_schema import validate_llm_extraction
from app.agent.question_planner import plan_next
from app.agent.response_formatter import format_agent_reply_for_tts, format_identifiers_for_speech
from app.agent.state import ConversationPhase
from app.agent.tools.builtins import register_builtin_tools
from app.agent.tools.executor import EXECUTOR
from app.agent.workflow import action_allowed, infer_phase, sync_phase, transition_allowed
from app.conversation.session import SESSIONS


@pytest.fixture
def agent():
    return GrievanceAgent()


@pytest.fixture
def session():
    s = SESSIONS.create(caller_phone="arch")
    yield s
    SESSIONS.drop(str(s.call_id))


# --- Phase 1: workflow ---


@pytest.mark.asyncio
async def test_opener_then_discovery_after_greeting(agent, session):
    assert session.phase == ConversationPhase.OPENER
    await agent.turn(session, "")
    assert session.phase == ConversationPhase.DISCOVERY


@pytest.mark.asyncio
async def test_phase_progresses_with_money(agent, session):
    await agent.turn(session, "")
    await agent.turn(session, "Mere account se 50000 rupaye UPI se chale gaye aaj.")
    assert session.phase in {
        ConversationPhase.CLASSIFICATION,
        ConversationPhase.DETAIL_COLLECTION,
        ConversationPhase.DISCOVERY,
        ConversationPhase.CONFIRMATION,
    }
    assert session.phase != ConversationPhase.OPENER


def test_invalid_transition_blocked():
    assert not transition_allowed(ConversationPhase.COMPLETION, ConversationPhase.DISCOVERY)
    assert transition_allowed(ConversationPhase.DISCOVERY, ConversationPhase.CLASSIFICATION)


def test_action_allowed_matrix():
    assert action_allowed(ConversationPhase.DISCOVERY, ConversationAction.ASK_FOLLOWUP)
    assert not action_allowed(ConversationPhase.DISCOVERY, ConversationAction.COMPLETE)


# --- Phase 2: actions ---


@pytest.mark.asyncio
async def test_plan_next_returns_typed_action(agent, session):
    await agent.turn(session, "")
    await agent.turn(session, "Phishing link aaya tha.")
    d = plan_next(session)
    action = d.to_agent_action()
    assert action.type in {ActionType.ASK, ActionType.CONFIRM}
    assert d.action in {
        ConversationAction.ASK_NEXT_QUESTION,
        ConversationAction.ASK_FOLLOWUP,
        ConversationAction.CONFIRM_INFORMATION,
    }


# --- Phase 3: context ---


@pytest.mark.asyncio
async def test_context_builder_compact(agent, session):
    await agent.turn(session, "")
    await agent.turn(session, "Mera naam Ravi hai aur 25000 gaye.")
    ctx = build_context(session, "next")
    assert ctx.phase
    assert len(ctx.recent_turns) <= 6
    assert "case_data" in ctx.for_llm_extraction()
    nlg = ctx.for_nlg()
    assert len(nlg) <= 8


# --- Phase 4: fast intent ---


@pytest.mark.asyncio
async def test_fast_repeat(agent, session):
    await agent.turn(session, "")
    r = await agent.turn(session, "Mere 20000 rupaye gaye UPI se.")
    last = r.reply
    again = await agent.turn(session, "Repeat that")
    assert again.reply == last or "repeat" in again.debug.get("node", "") or again.reply == session.last_agent_reply


def test_route_fast_intent_yes_in_confirm(session):
    """In heuristic mode, haan is a fast affirm; agentic defers to LanguageAgent."""
    from app.config import get_settings

    session.awaiting_confirmation = True
    session.greeted = True
    session.phase = ConversationPhase.CONFIRMATION
    res = route_fast_intent("haan", session)
    if get_settings().is_agentic_language:
        assert res.intent == FastIntent.NONE
    else:
        assert res.intent == FastIntent.AFFIRM
        assert res.skip_llm_extract


# --- Phase 5: LLM schema ---


def test_validate_llm_rejects_unknown_keys():
    out = validate_llm_extraction({"hack": "x", "financial_loss.amount": 1000})
    assert "hack" not in out
    assert out["financial_loss.amount"] == 1000


def test_validate_llm_low_confidence():
    assert validate_llm_extraction({"confidence": 0.1, "victim.name": "A"}) == {}


def test_validate_llm_nested_entities():
    out = validate_llm_extraction(
        {"intent": "provide_amount", "confidence": 0.9, "entities": {"financial_loss.amount": 5000}}
    )
    assert out.get("financial_loss.amount") == 5000


# --- Phases 6–8: tools ---


@pytest.mark.asyncio
async def test_tool_executor_read_only(agent, session):
    register_builtin_tools()
    await agent.turn(session, "")
    await agent.turn(session, "50000 UPI fraud hua.")
    res = await EXECUTOR.execute(
        "get_case_details",
        {},
        phase=ConversationPhase.DETAIL_COLLECTION,
        state=session,
    )
    assert res.ok
    assert "call_id" in res.data


@pytest.mark.asyncio
async def test_tool_rejects_wrong_phase(agent, session):
    register_builtin_tools()
    await agent.turn(session, "")
    res = await EXECUTOR.execute(
        "get_case_details",
        {},
        phase=ConversationPhase.OPENER,
        state=session,
    )
    assert not res.ok
    assert res.error == "phase_not_allowed"


@pytest.mark.asyncio
async def test_tool_rejects_unknown():
    res = await EXECUTOR.execute(
        "drop_database",
        {},
        phase=ConversationPhase.DETAIL_COLLECTION,
        state=SESSIONS.create(),
    )
    assert not res.ok
    assert res.error == "unknown_tool"


# --- Phase 9: formatter ---


def test_format_upi_and_phone():
    text = format_identifiers_for_speech("paise gaye user123@oksbi pe 9876543210")
    assert "U P I" in text or "at oksbi" in text
    assert "nine eight seven" in text or "nine" in text
    tts = format_agent_reply_for_tts("₹50000 UPI fraud")
    assert "rupaye" in tts.lower() or "pachaas" in tts.lower() or "UPI" not in tts


# --- Phase 10: summary ---


@pytest.mark.asyncio
async def test_summary_updated(agent, session):
    await agent.turn(session, "")
    await agent.turn(session, "UPI se 12000 chale gaye.")
    assert session.conversation_summary
    assert "phase=" in session.conversation_summary or "loss" in session.conversation_summary


# --- Integration: confirmation still works ---


@pytest.mark.asyncio
async def test_confirm_finalize_still_works(agent, session):
    await agent.turn(session, "")
    await agent.turn(
        session,
        "Mere SBI account se aaj subah PhonePe UPI se 15000 rupaye kisi unknown@oksbi par chale gaye. "
        "Phishing SMS aaya tha. UTR nahi pata.",
    )
    # Drive toward confirmation with short answers
    for _ in range(12):
        if session.awaiting_confirmation:
            break
        field = session.last_question_field or ""
        if "fraud" in field or "category" in field:
            ans = "UPI fraud"
        elif "amount" in field:
            ans = "15000"
        elif "date" in field:
            ans = "aaj subah"
        elif "method" in field:
            ans = "UPI"
        elif "utr" in field:
            ans = "nahi pata"
        elif "bank" in field:
            ans = "SBI"
        elif "name" in field:
            ans = "mera naam Test User hai"
        elif "contact" in field:
            ans = "SMS se"
        else:
            ans = "haan theek hai"
        r = await agent.turn(session, ans)
        if r.done:
            break
    if session.awaiting_confirmation:
        r = await agent.turn(session, "haan")
        assert r.done is True
