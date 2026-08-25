"""Deterministic dialogue policy. LLM does not choose workflow."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from app.agent.actions import ActionType, AgentAction
from app.agent.state import ConversationPhase


class ConversationAction(str, Enum):
    ACKNOWLEDGE_AND_CONTINUE = "ACKNOWLEDGE_AND_CONTINUE"
    ASK_CLARIFICATION = "ASK_CLARIFICATION"
    ASK_NEXT_QUESTION = "ASK_NEXT_QUESTION"
    ASK_FOLLOWUP = "ASK_FOLLOWUP"
    CONFIRM_INFORMATION = "CONFIRM_INFORMATION"
    COMPLETE = "COMPLETE"
    REPEAT_LAST = "REPEAT_LAST"
    ANSWER_FACT = "ANSWER_FACT"
    CALL_TOOL = "CALL_TOOL"
    ESCALATE = "ESCALATE"


_ACTION_TYPE_MAP = {
    ConversationAction.ASK_NEXT_QUESTION: ActionType.ASK,
    ConversationAction.ASK_FOLLOWUP: ActionType.ASK,
    ConversationAction.ASK_CLARIFICATION: ActionType.ASK,
    ConversationAction.CONFIRM_INFORMATION: ActionType.CONFIRM,
    ConversationAction.COMPLETE: ActionType.END,
    ConversationAction.REPEAT_LAST: ActionType.REPEAT,
    ConversationAction.ANSWER_FACT: ActionType.ANSWER,
    ConversationAction.CALL_TOOL: ActionType.TOOL,
    ConversationAction.ESCALATE: ActionType.ESCALATE,
    ConversationAction.ACKNOWLEDGE_AND_CONTINUE: ActionType.ANSWER,
}


@dataclass
class ConversationDecision:
    action: ConversationAction
    target_field: str | None
    template: str
    reason: str
    acknowledge: str = ""
    next_phase: ConversationPhase | None = None
    tool_name: str | None = None
    tool_args: dict | None = None

    def to_agent_action(self) -> AgentAction:
        return AgentAction(
            type=_ACTION_TYPE_MAP.get(self.action, ActionType.ASK),
            field=self.target_field,
            template=self.template,
            reason=self.reason,
            acknowledge=self.acknowledge,
            next_phase=self.next_phase,
            tool_name=self.tool_name,
            tool_args=dict(self.tool_args or {}),
        )
