"""Deterministic dialogue policy. LLM does not choose workflow."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ConversationAction(str, Enum):
    ACKNOWLEDGE_AND_CONTINUE = "ACKNOWLEDGE_AND_CONTINUE"
    ASK_CLARIFICATION = "ASK_CLARIFICATION"
    ASK_NEXT_QUESTION = "ASK_NEXT_QUESTION"
    ASK_FOLLOWUP = "ASK_FOLLOWUP"
    CONFIRM_INFORMATION = "CONFIRM_INFORMATION"
    COMPLETE = "COMPLETE"


@dataclass
class ConversationDecision:
    action: ConversationAction
    target_field: str | None
    template: str
    reason: str
    acknowledge: str = ""
