"""Typed agent actions. Workflow owns actions; LLM never selects them."""

from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from enum import Enum
from typing import Any

from app.agent.state import ConversationPhase


class ActionType(str, Enum):
    ASK = "ASK"
    ANSWER = "ANSWER"
    REPEAT = "REPEAT"
    CONFIRM = "CONFIRM"
    TOOL = "TOOL"
    ESCALATE = "ESCALATE"
    END = "END"


@dataclass
class AgentAction:
    type: ActionType
    field: str | None = None
    template: str = ""
    reason: str = ""
    acknowledge: str = ""
    next_phase: ConversationPhase | None = None
    tool_name: str | None = None
    tool_args: dict[str, Any] = dc_field(default_factory=dict)
    # Trusted structured facts for NLG — never reconstructed from raw chat text.
    facts: dict[str, Any] = dc_field(default_factory=dict)

    def debug_dict(self) -> dict[str, Any]:
        return {
            "action_type": self.type.value,
            "field": self.field,
            "reason": self.reason,
            "next_phase": self.next_phase.value if self.next_phase else None,
            "tool_name": self.tool_name,
            "facts": self.facts or None,
        }
