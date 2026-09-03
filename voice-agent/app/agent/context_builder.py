"""Compact AgentContext built from ConversationState — never trusts LLM case data."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.agent.question_engine import get_missing_required_fields, is_grievance_complete
from app.agent.state import ConversationPhase
from app.conversation.session import ConversationState

RECENT_TURN_LIMIT = 6


@dataclass
class AgentContext:
    phase: ConversationPhase
    current_input: str
    required_fields: list[str]
    completed_fields: list[str]
    missing_fields: list[str]
    recent_turns: list[dict[str, str]]
    case_data: dict[str, Any]
    last_response: str
    conversation_summary: str = ""
    complete: bool = False
    last_question_field: str | None = None
    language: str = "hi"
    extras: dict[str, Any] = field(default_factory=dict)

    def for_llm_extraction(self) -> dict[str, Any]:
        """Compact payload for optional LLM extract — no full history dump."""
        return {
            "phase": self.phase.value,
            "transcript": self.current_input,
            "missing_fields": self.missing_fields[:12],
            "case_data": self.case_data,
            "recent_turns": self.recent_turns,
            "summary": self.conversation_summary or None,
            "last_question_field": self.last_question_field,
        }

    def for_nlg(self) -> list[dict[str, str]]:
        """Recent turns only (+ optional summary as system note)."""
        messages: list[dict[str, str]] = []
        if self.conversation_summary:
            messages.append(
                {
                    "role": "system",
                    "content": f"Conversation summary so far: {self.conversation_summary}",
                }
            )
        messages.extend(self.recent_turns)
        return messages


def _completed_fields(state: ConversationState) -> list[str]:
    g = state.grievance.dump_public()
    out: list[str] = []
    incident = g.get("incident") or {}
    loss = g.get("financial_loss") or {}
    txn = g.get("transaction") or {}
    if incident.get("description") or incident.get("victim_statement"):
        out.append("incident.description")
    if incident.get("date"):
        out.append("incident.date")
    if incident.get("discovered_date"):
        out.append("incident.discovered_date")
    if incident.get("fraud_category") and incident.get("fraud_category") != "UNKNOWN":
        out.append("incident.fraud_category")
    if loss.get("occurred") is not None:
        out.append("financial_loss.occurred")
    if loss.get("amount") is not None:
        out.append("financial_loss.amount")
    if txn.get("method"):
        out.append("transaction.method")
    if txn.get("utr"):
        out.append("transaction.utr")
    if txn.get("upi_id"):
        out.append("transaction.upi_id")
    if txn.get("bank"):
        out.append("transaction.bank")
    return out


def build_context(state: ConversationState, current_input: str = "") -> AgentContext:
    missing = get_missing_required_fields(state.grievance, state.ask_counts, state.unavailable_fields)
    recent = state.messages[-RECENT_TURN_LIMIT:]
    case = state.grievance.dump_public()
    # Strip bulky narrative from LLM case view if huge
    if isinstance(case.get("incident"), dict) and case["incident"].get("description"):
        desc = case["incident"]["description"]
        if len(desc) > 400:
            case = dict(case)
            case["incident"] = dict(case["incident"])
            case["incident"]["description"] = desc[:400] + "…"
    return AgentContext(
        phase=state.phase,
        current_input=current_input,
        required_fields=list(missing),
        completed_fields=_completed_fields(state),
        missing_fields=list(missing),
        recent_turns=list(recent),
        case_data=case,
        last_response=state.last_agent_reply or (state.messages[-1]["content"] if state.messages else ""),
        conversation_summary=state.conversation_summary,
        complete=is_grievance_complete(state.grievance, state.ask_counts, state.unavailable_fields),
        last_question_field=state.last_question_field,
        language=state.language,
    )
