"""Session manager facade over in-process SESSIONS (Phase 13).

Preserves ConversationManager.end used by media_loop.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.conversation.session import ConversationState, SESSIONS


@dataclass
class SessionView:
    session_id: str
    call_id: str
    conversation_id: str
    current_phase: str
    current_turn: int
    agent_speaking: bool
    last_response: str
    interruption_generation: int
    started_at: str
    ended_at: str | None


class SessionManager:
    """Thin durable-ready API; storage remains process-local until Redis is justified."""

    def create(self, caller_phone: str = "", stream_sid: str = "") -> ConversationState:
        return SESSIONS.create(caller_phone=caller_phone, stream_sid=stream_sid)

    def get(self, session_id: str) -> ConversationState | None:
        return SESSIONS.get(session_id)

    def drop(self, session_id: str) -> None:
        SESSIONS.drop(session_id)

    def end(self, call_id: str, reason: str = "") -> None:
        st = SESSIONS.get(call_id)
        if st is not None:
            st.end_time = datetime.now(timezone.utc).isoformat()
            st.disconnect_reason = reason or st.disconnect_reason
            st.agent_speaking = False
        SESSIONS.drop(call_id)

    def bump_interruption(self, state: ConversationState) -> int:
        state.interruption_generation += 1
        state.agent_speaking = False
        return state.interruption_generation

    def mark_speaking(self, state: ConversationState, speaking: bool) -> None:
        state.agent_speaking = speaking

    def view(self, state: ConversationState) -> SessionView:
        return SessionView(
            session_id=str(state.call_id),
            call_id=str(state.call_id),
            conversation_id=str(state.call_id),
            current_phase=state.phase.value,
            current_turn=state.turn_index,
            agent_speaking=state.agent_speaking,
            last_response=state.last_agent_reply,
            interruption_generation=state.interruption_generation,
            started_at=state.start_time,
            ended_at=state.end_time,
        )

    def runtime_dict(self, state: ConversationState) -> dict[str, Any]:
        v = self.view(state)
        return {
            "session_id": v.session_id,
            "call_id": v.call_id,
            "conversation_id": v.conversation_id,
            "current_phase": v.current_phase,
            "current_turn": v.current_turn,
            "agent_speaking": v.agent_speaking,
            "last_response": v.last_response,
            "interruption_state": {
                "generation": v.interruption_generation,
                "speaking": v.agent_speaking,
            },
            "timestamps": {
                "started_at": v.started_at,
                "ended_at": v.ended_at,
                "now": datetime.now(timezone.utc).isoformat(),
            },
        }


# Backward-compatible alias used by media_loop.
class ConversationManager(SessionManager):
    pass


SESSION_MANAGER = SessionManager()
