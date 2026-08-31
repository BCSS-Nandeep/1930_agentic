"""Per-turn LangGraph payload. ConversationState in SESSIONS is the durable session."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.agent.agent import TurnResult
from app.conversation.session import ConversationState


@dataclass
class TurnPayload:
    """Ephemeral graph state for one user turn. Session facts live on `state`."""

    agent: Any
    state: ConversationState
    user_text: str
    text: str = ""
    debug: dict = field(default_factory=dict)
    halt: bool = False
    result: TurnResult | None = None
    route: str = "continue"
    retry: int = 0
    error: str | None = None
    fast: Any = None
    ctx: Any = None
    patch: dict = field(default_factory=dict)
    updates: dict = field(default_factory=dict)
    turn_gen: int = 0
    prev_phase: str = ""
    facts_before: dict = field(default_factory=dict)
    last_field: str | None = None
    decision: Any = None
    duplicate: bool = False
