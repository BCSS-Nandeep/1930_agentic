"""Regression: Devanagari money-loss phrases must set financial_loss.occurred."""

from __future__ import annotations

import pytest

from app.agent.agent import GrievanceAgent
from app.agent.extraction import LOSS_RE, extract_narrative, heuristic_extract
from app.agent.intent_router import FastIntent, route_fast_intent
from app.agent.question_planner import plan_next
from app.agent.state import ConversationPhase
from app.conversation.session import SESSIONS

LOSS_PHRASES = [
    "मेरा पैसा दो बार कट हुआ",
    "मेरा पैसा कट गया",
    "पैसे कट गए",
    "पैसा कट हुआ",
    "रकम कट गई",
    "मेरे खाते से पैसा चला गया",
    "मेरे अकाउंट से दो बार पैसे कटे",
]


@pytest.mark.parametrize("text", LOSS_PHRASES)
def test_loss_re_matches_devanagari_variants(text: str):
    assert LOSS_RE.search(text), text


@pytest.mark.parametrize("text", LOSS_PHRASES)
def test_heuristic_sets_financial_loss_occurred(text: str):
    patch = heuristic_extract(text, "2026-08-25T00:00:00+00:00")
    assert patch.get("financial_loss.occurred") is True, (text, patch)
    assert extract_narrative(text).get("money_mentioned") is True


def test_fast_intent_none_for_loss_sentence():
    s = SESSIONS.create()
    s.greeted = True
    s.phase = ConversationPhase.DISCOVERY
    s.last_question_field = "financial_loss.occurred"
    res = route_fast_intent("मेरा पैसा दो बार कट हुआ", s)
    assert res.intent == FastIntent.NONE
    assert res.skip_llm_extract is False
    SESSIONS.drop(str(s.call_id))


@pytest.mark.asyncio
async def test_agent_does_not_repeat_paisa_gaya_question():
    agent = GrievanceAgent()
    s = SESSIONS.create()
    await agent.turn(s, "")
    # Force the exact failing slot.
    s.last_question_field = "financial_loss.occurred"
    s.phase = ConversationPhase.DISCOVERY
    r = await agent.turn(s, "मेरा पैसा दो बार कट हुआ")
    assert s.grievance.financial_loss.occurred is True
    assert "paisa gaya" not in r.reply.lower()
    assert "koshish" not in r.reply.lower()
    decision = plan_next(s)
    assert decision.target_field != "financial_loss.occurred"
    SESSIONS.drop(str(s.call_id))
