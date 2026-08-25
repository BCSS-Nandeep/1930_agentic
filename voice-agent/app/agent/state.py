"""Conversation-layer state: phases, narrative cues, last-turn debug."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ConversationPhase(str, Enum):
    OPENER = "opener"
    DISCOVERY = "discovery"
    CLASSIFICATION = "classification"
    DETAIL_COLLECTION = "detail_collection"
    CLARIFICATION = "clarification"
    CONFIRMATION = "confirmation"
    COMPLETION = "completion"


@dataclass
class NarrativeCues:
    website_mentioned: bool = False
    link_mentioned: bool = False
    link_clicked: bool | None = None
    money_mentioned: bool = False
    affected_person: str | None = None
    story_fragments: list[str] = field(default_factory=list)


@dataclass
class TurnDebug:
    turn: int = 0
    user: str = ""
    extracted: dict[str, Any] = field(default_factory=dict)
    state_update: dict[str, Any] = field(default_factory=dict)
    fraud_type: str = "UNKNOWN"
    missing_critical: list[str] = field(default_factory=list)
    last_questions: list[str] = field(default_factory=list)
    duplicate: bool = False
    decision: str = ""
    target: str | None = None
    agent: str = ""
    reason: str = ""

    def render(self) -> str:
        lines = [
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            f"TURN {self.turn:02d}",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            "",
            "USER:",
            self.user or "[start]",
            "",
            "EXTRACTED:",
        ]
        if self.extracted:
            for k, v in self.extracted.items():
                lines.append(f"{k} = {v}")
        else:
            lines.append("(none)")
        lines += ["", "STATE UPDATE:"]
        if self.state_update:
            for k, v in self.state_update.items():
                lines.append(f"{k} = {v}")
        else:
            lines.append("(none)")
        lines += [
            "",
            "FRAUD TYPE:",
            self.fraud_type,
            "",
            "MISSING CRITICAL:",
            ", ".join(self.missing_critical) or "(none)",
            "",
            "LAST QUESTIONS:",
        ]
        if self.last_questions:
            for i, q in enumerate(self.last_questions, 1):
                lines.append(f"{i}. {q}")
        else:
            lines.append("(none)")
        lines += [
            "",
            "DUPLICATE CHECK:",
            "Yes — blocked" if self.duplicate else "No",
            "",
            "DECISION:",
            self.decision,
            "",
            "TARGET:",
            self.target or "(none)",
            "",
            "AGENT:",
            self.agent,
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        ]
        return "\n".join(lines)
