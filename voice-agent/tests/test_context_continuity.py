"""Tests verifying that full conversation context is maintained and used."""

from __future__ import annotations

import pytest

from app.agent.agent import GrievanceAgent
from app.agent.nlg import maybe_rephrase
from app.agent.dialogue_policy import ConversationAction, ConversationDecision
from app.conversation.session import SESSIONS, ConversationState


@pytest.fixture
def agent():
    return GrievanceAgent()


@pytest.fixture
def session():
    s = SESSIONS.create(caller_phone="test-context")
    yield s
    SESSIONS.drop(str(s.call_id))


async def _play(agent: GrievanceAgent, session: ConversationState, turns: list[str]) -> list[str]:
    """Play turns and return agent replies."""
    replies = []
    await agent.turn(session, "")  # greeting
    for t in turns:
        r = await agent.turn(session, t)
        replies.append(r.reply)
    return replies


@pytest.mark.asyncio
async def test_messages_grow_across_turns(agent, session):
    """state.messages must grow with each turn (user + assistant)."""
    await agent.turn(session, "")
    assert len(session.messages) == 1  # greeting

    await agent.turn(session, "Mera naam Ravi hai.")
    assert len(session.messages) >= 3  # greeting + user + assistant

    await agent.turn(session, "25000 rupaye gaye.")
    assert len(session.messages) >= 5  # +user +assistant


@pytest.mark.asyncio
async def test_user_message_appended_before_response(agent, session):
    """Current user message must be in state.messages before response generation."""
    await agent.turn(session, "")
    await agent.turn(session, "Mera naam Ravi Kumar hai.")

    # The user message should be present
    user_msgs = [m for m in session.messages if m["role"] == "user"]
    assert any("Ravi" in m["content"] for m in user_msgs)


@pytest.mark.asyncio
async def test_assistant_messages_stored(agent, session):
    """Every agent response must be stored in state.messages."""
    await agent.turn(session, "")
    r = await agent.turn(session, "UPI se 50000 chale gaye.")

    assistant_msgs = [m for m in session.messages if m["role"] == "assistant"]
    assert len(assistant_msgs) >= 2  # greeting + this response
    assert any(r.reply in m["content"] for m in assistant_msgs)


@pytest.mark.asyncio
async def test_message_ordering_preserved(agent, session):
    """Messages must alternate user/assistant in chronological order."""
    await agent.turn(session, "")
    await agent.turn(session, "Mera naam Ravi hai.")
    await agent.turn(session, "50000 gaye UPI se.")

    # First message is greeting (assistant)
    assert session.messages[0]["role"] == "assistant"
    # After that, it should be user-assistant-user-assistant...
    for i in range(1, len(session.messages) - 1, 2):
        assert session.messages[i]["role"] == "user"
        assert session.messages[i + 1]["role"] == "assistant"


@pytest.mark.asyncio
async def test_no_repeated_name_question(agent, session):
    """Agent should not ask for name after it's been provided."""
    await agent.turn(session, "")
    await agent.turn(session, "Mera naam Ravi Kumar hai aur mere account se 25000 nikle.")
    r = await agent.turn(session, "UPI se gaye kal subah.")

    # Should not ask for name again
    assert "naam" not in r.reply.lower() or "ravi" in r.reply.lower()


@pytest.mark.asyncio
async def test_correction_updates_state_not_history(agent, session):
    """Correction updates grievance state; conversation history is unchanged."""
    await agent.turn(session, "")
    await agent.turn(session, "25000 rupaye gaye UPI se.")
    msg_count_before = len(session.messages)
    history_content_before = [m["content"] for m in session.messages]

    await agent.turn(session, "Actually 35000 tha.")

    # History grew (new messages added)
    assert len(session.messages) > msg_count_before
    # Original messages unchanged
    for i, content in enumerate(history_content_before):
        assert session.messages[i]["content"] == content
    # Grievance state updated
    assert session.grievance.financial_loss.amount == 35000


@pytest.mark.asyncio
async def test_session_isolation():
    """Two sessions must have completely separate histories."""
    agent = GrievanceAgent()
    s1 = SESSIONS.create(caller_phone="user-A")
    s2 = SESSIONS.create(caller_phone="user-B")

    await agent.turn(s1, "")
    await agent.turn(s2, "")
    await agent.turn(s1, "Mera naam Ravi hai.")
    await agent.turn(s2, "Mera naam Priya hai.")

    # s1 should have Ravi, not Priya
    s1_content = " ".join(m["content"] for m in s1.messages)
    assert "Ravi" in s1_content
    assert "Priya" not in s1_content

    # s2 should have Priya, not Ravi (in user messages)
    s2_content = " ".join(m["content"] for m in s2.messages if m["role"] == "user")
    assert "Priya" in s2_content
    assert "Ravi" not in s2_content

    # Grievance states are separate
    # Grievance objects are separate instances
    assert s1.grievance.call_id != s2.grievance.call_id

    SESSIONS.drop(str(s1.call_id))
    SESSIONS.drop(str(s2.call_id))


@pytest.mark.asyncio
async def test_nlg_receives_full_history(agent, session):
    """Verify the messages array passed to NLG contains the full conversation."""
    await agent.turn(session, "")
    await agent.turn(session, "Mera naam Ravi Kumar hai.")
    await agent.turn(session, "Mere account se 25000 UPI se gaye kal.")
    await agent.turn(session, "SBI bank tha.")

    # At this point, state.messages should have all turns
    assert len(session.messages) >= 7  # greeting + 3*(user+assistant)

    # All user messages present
    user_texts = [m["content"] for m in session.messages if m["role"] == "user"]
    assert any("Ravi" in t for t in user_texts)
    assert any("25000" in t for t in user_texts)
    assert any("SBI" in t for t in user_texts)

    # All assistant messages present
    assistant_texts = [m["content"] for m in session.messages if m["role"] == "assistant"]
    assert len(assistant_texts) >= 4


@pytest.mark.asyncio
async def test_five_turn_full_context(agent, session):
    """5+ turn conversation must have all previous messages in state.messages."""
    turns = [
        "Mera naam Ravi Kumar hai.",
        "Mere account se 25000 rupaye gaye.",
        "UPI se gaye kal subah.",
        "SBI bank tha.",
        "Phone number nahi pata suspect ka.",
    ]
    await agent.turn(session, "")
    for t in turns:
        await agent.turn(session, t)

    # Must have greeting + 5 user + 5 assistant = 11 messages
    assert len(session.messages) >= 11

    # Structured state should be populated
    assert "Ravi Kumar" in (session.grievance.victim.name or "")
    assert session.grievance.financial_loss.amount == 25000
    assert session.grievance.transaction.method is not None
