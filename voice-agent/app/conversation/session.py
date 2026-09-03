"""Per-call conversation state. Never shared across call_id."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID, uuid4

from app.agent.schema import Grievance
from app.agent.facts import FactMemory
from app.agent.state import ConversationPhase, NarrativeCues
from app.config import get_settings


@dataclass
class ConversationState:
    call_id: UUID
    caller_phone: str = ""
    stream_sid: str = ""
    language: str = "hi"
    grievance: Grievance = field(default_factory=Grievance)
    messages: list[dict[str, str]] = field(default_factory=list)
    asked_questions: set[str] = field(default_factory=set)
    confirmed_fields: set[str] = field(default_factory=set)
    # Fields the caller has explicitly said they cannot provide — never re-asked.
    unavailable_fields: set[str] = field(default_factory=set)
    # Facts already spoken back to the caller, so acknowledgements do not repeat.
    acknowledged_facts: set[str] = field(default_factory=set)
    greeted: bool = False
    awaiting_confirmation: bool = False
    awaiting_correction: bool = False
    awaiting_amount_confirm: bool = False
    failures: int = 0
    last_question_field: str | None = None
    generation: int = 0
    start_time: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    end_time: str | None = None
    disconnect_reason: str = ""
    phase: ConversationPhase = ConversationPhase.OPENER
    narrative: NarrativeCues = field(default_factory=NarrativeCues)
    facts: FactMemory = field(default_factory=FactMemory)
    last_agent_questions: list[str] = field(default_factory=list)
    ask_counts: dict[str, int] = field(default_factory=dict)
    turn_index: int = 0
    last_debug: str = ""
    conversation_summary: str = ""
    interruption_generation: int = 0
    last_agent_reply: str = ""
    agent_speaking: bool = False
    last_situation_summary: str = ""

    def __post_init__(self) -> None:
        self.grievance.call_id = self.call_id
        self.grievance.language = self.language
        self.grievance.victim.phone = self.caller_phone or None
        self.grievance.victim.preferred_language = self.language
        self.grievance.call_started_at = self.start_time


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, ConversationState] = {}

    def create(self, caller_phone: str = "", stream_sid: str = "") -> ConversationState:
        settings = get_settings()
        cid = uuid4()
        state = ConversationState(
            call_id=cid,
            caller_phone=caller_phone,
            stream_sid=stream_sid,
            language=settings.default_language,
        )
        self._sessions[str(cid)] = state
        return state

    def get(self, call_id: str) -> ConversationState | None:
        return self._sessions.get(call_id)

    def drop(self, call_id: str) -> None:
        self._sessions.pop(call_id, None)

    def adopt(self, placeholder: ConversationState, real_id: str) -> ConversationState:
        existing = self.get(real_id)
        if existing is None:
            return placeholder
        self.drop(str(placeholder.call_id))
        return existing

    def snapshot(self, call_id: str) -> dict | None:
        st = self.get(call_id)
        if st is None:
            return None
        return {
            "call_id": str(st.call_id),
            "language": st.language,
            "greeted": st.greeted,
            "awaiting_confirmation": st.awaiting_confirmation,
            "phase": st.phase.value,
            "asked_questions": sorted(st.asked_questions),
            "unavailable_fields": sorted(st.unavailable_fields),
            "facts": st.facts.dump(),
            "grievance": st.grievance.dump_public(),
            "turns": len(st.messages),
            "summary": st.conversation_summary,
            "interruption_generation": st.interruption_generation,
        }


SESSIONS = SessionStore()
