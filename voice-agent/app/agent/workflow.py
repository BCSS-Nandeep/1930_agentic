"""Authoritative ConversationPhase transitions for the grievance intake workflow.

LLM must never mutate phase. Only workflow helpers + GrievanceAgent may.
"""

from __future__ import annotations

from app.agent.actions import ActionType
from app.agent.dialogue_policy import ConversationAction
from app.agent.question_engine import is_grievance_complete
from app.agent.state import ConversationPhase
from app.conversation.session import ConversationState

# Actions allowed while in each phase (deterministic policy).
ALLOWED_ACTIONS: dict[ConversationPhase, frozenset[ConversationAction]] = {
    ConversationPhase.OPENER: frozenset(),
    ConversationPhase.DISCOVERY: frozenset(
        {ConversationAction.ASK_FOLLOWUP, ConversationAction.ASK_NEXT_QUESTION}
    ),
    # ASK_FOLLOWUP: invite an open account when the story is still too thin to
    # justify a slot question.
    ConversationPhase.CLASSIFICATION: frozenset(
        {ConversationAction.ASK_NEXT_QUESTION, ConversationAction.ASK_FOLLOWUP}
    ),
    ConversationPhase.DETAIL_COLLECTION: frozenset(
        {ConversationAction.ASK_NEXT_QUESTION, ConversationAction.ASK_FOLLOWUP}
    ),
    ConversationPhase.CLARIFICATION: frozenset(
        {ConversationAction.ASK_CLARIFICATION, ConversationAction.ASK_NEXT_QUESTION}
    ),
    ConversationPhase.CONFIRMATION: frozenset({ConversationAction.CONFIRM_INFORMATION}),
    ConversationPhase.COMPLETION: frozenset({ConversationAction.COMPLETE}),
}

ALLOWED_ACTION_TYPES: dict[ConversationPhase, frozenset[ActionType]] = {
    ConversationPhase.OPENER: frozenset({ActionType.ANSWER}),
    ConversationPhase.DISCOVERY: frozenset({ActionType.ASK, ActionType.REPEAT, ActionType.ANSWER}),
    ConversationPhase.CLASSIFICATION: frozenset({ActionType.ASK, ActionType.REPEAT, ActionType.ANSWER}),
    ConversationPhase.DETAIL_COLLECTION: frozenset(
        {ActionType.ASK, ActionType.REPEAT, ActionType.ANSWER, ActionType.TOOL}
    ),
    ConversationPhase.CLARIFICATION: frozenset({ActionType.ASK, ActionType.ANSWER, ActionType.REPEAT}),
    ConversationPhase.CONFIRMATION: frozenset(
        {ActionType.CONFIRM, ActionType.REPEAT, ActionType.ANSWER, ActionType.ASK}
    ),
    ConversationPhase.COMPLETION: frozenset({ActionType.END}),
}

# Valid forward transitions (self-loops allowed for asking more in same phase).
VALID_TRANSITIONS: dict[ConversationPhase, frozenset[ConversationPhase]] = {
    ConversationPhase.OPENER: frozenset({ConversationPhase.OPENER, ConversationPhase.DISCOVERY}),
    ConversationPhase.DISCOVERY: frozenset(
        {
            ConversationPhase.DISCOVERY,
            ConversationPhase.CLASSIFICATION,
            ConversationPhase.DETAIL_COLLECTION,
            ConversationPhase.CONFIRMATION,
        }
    ),
    ConversationPhase.CLASSIFICATION: frozenset(
        {
            ConversationPhase.CLASSIFICATION,
            ConversationPhase.DETAIL_COLLECTION,
            ConversationPhase.DISCOVERY,
            ConversationPhase.CONFIRMATION,
        }
    ),
    ConversationPhase.DETAIL_COLLECTION: frozenset(
        {
            ConversationPhase.DETAIL_COLLECTION,
            ConversationPhase.CONFIRMATION,
            ConversationPhase.CLARIFICATION,
        }
    ),
    ConversationPhase.CLARIFICATION: frozenset(
        {ConversationPhase.CLARIFICATION, ConversationPhase.DETAIL_COLLECTION, ConversationPhase.CONFIRMATION}
    ),
    ConversationPhase.CONFIRMATION: frozenset(
        {
            ConversationPhase.CONFIRMATION,
            ConversationPhase.DETAIL_COLLECTION,
            ConversationPhase.CLARIFICATION,
            ConversationPhase.COMPLETION,
        }
    ),
    ConversationPhase.COMPLETION: frozenset({ConversationPhase.COMPLETION}),
}


def infer_phase(state: ConversationState) -> ConversationPhase:
    """Derive the authoritative phase from trusted state (never from LLM)."""
    if not state.greeted:
        return ConversationPhase.OPENER
    if state.phase == ConversationPhase.COMPLETION or state.grievance.completion_status.value == "completed":
        return ConversationPhase.COMPLETION
    if state.awaiting_confirmation:
        return ConversationPhase.CONFIRMATION
    if state.awaiting_correction:
        return ConversationPhase.CLARIFICATION
    g = state.grievance
    if is_grievance_complete(g, state.ask_counts, state.unavailable_fields):
        return ConversationPhase.CONFIRMATION
    if g.financial_loss.occurred is None and not state.narrative.money_mentioned:
        return ConversationPhase.DISCOVERY
    if g.incident.fraud_category.value == "UNKNOWN":
        return ConversationPhase.CLASSIFICATION
    return ConversationPhase.DETAIL_COLLECTION


def sync_phase(state: ConversationState) -> ConversationPhase:
    """Write inferred phase onto state if transition is valid; never skip guards."""
    target = infer_phase(state)
    current = state.phase
    if target == current:
        return current
    allowed = VALID_TRANSITIONS.get(current, frozenset())
    if target in allowed:
        state.phase = target
        return target
    # Soft recovery: OPENER → DISCOVERY always allowed once greeted.
    if current == ConversationPhase.OPENER and state.greeted:
        state.phase = ConversationPhase.DISCOVERY
        return sync_phase(state)
    return current


def action_allowed(phase: ConversationPhase, action: ConversationAction) -> bool:
    allowed = ALLOWED_ACTIONS.get(phase, frozenset())
    if not allowed:
        return False
    return action in allowed


def action_type_allowed(phase: ConversationPhase, action_type: ActionType) -> bool:
    return action_type in ALLOWED_ACTION_TYPES.get(phase, frozenset())


def transition_allowed(current: ConversationPhase, nxt: ConversationPhase) -> bool:
    return nxt in VALID_TRANSITIONS.get(current, frozenset())


def apply_next_phase(state: ConversationState, next_phase: ConversationPhase | None) -> None:
    if next_phase is None:
        sync_phase(state)
        return
    if transition_allowed(state.phase, next_phase):
        state.phase = next_phase
    else:
        sync_phase(state)
