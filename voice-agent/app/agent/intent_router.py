"""Fast deterministic intent router — runs before LLM extraction."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from app.agent.dialogue_policy import ConversationAction, ConversationDecision
from app.agent.state import ConversationPhase
from app.conversation.session import ConversationState


class FastIntent(str, Enum):
    NONE = "none"
    REPEAT_LAST = "repeat_last"
    AFFIRM = "affirm"
    DENY = "deny"
    CORRECT = "correct"
    NEXT = "next"
    GO_BACK = "go_back"


@dataclass
class FastIntentResult:
    intent: FastIntent
    decision: ConversationDecision | None = None
    skip_llm_extract: bool = False


_REPEAT = re.compile(
    r"^\s*(repeat|phir\s*se|dobara|say\s*again|ek\s*baar\s*aur|fir\s*se\s*bolo|"
    r"what\s*did\s*you\s*say|kya\s*bola)\b",
    re.I,
)
_AFFIRM = re.compile(r"^\s*(haan|han|haaji|yes|correct|sahi|theek\s*hai|ok|okay|ji)\s*[.!]?$", re.I)
_DENY = re.compile(r"^\s*(nahi|nahe|no|galat|wrong)\s*[.!]?$", re.I)
_CORRECT = re.compile(r"\b(galat\s*hai|wrong|change|correction|sahi\s*nahi|actually)\b", re.I)
_NEXT = re.compile(r"^\s*(next|aage|aage\s*badho|continue)\s*[.!]?$", re.I)
_BACK = re.compile(r"^\s*(go\s*back|peeche|previous|wapas)\s*[.!]?$", re.I)


def route_fast_intent(text: str, state: ConversationState) -> FastIntentResult:
    raw = (text or "").strip()
    if not raw:
        return FastIntentResult(FastIntent.NONE)

    if _REPEAT.search(raw) and len(raw) < 48:
        last = state.last_agent_reply or (state.messages[-1]["content"] if state.messages else "")
        if last:
            return FastIntentResult(
                FastIntent.REPEAT_LAST,
                ConversationDecision(
                    ConversationAction.REPEAT_LAST,
                    state.last_question_field,
                    last,
                    "fast intent: repeat last agent reply",
                    next_phase=state.phase,
                ),
                skip_llm_extract=True,
            )

    if state.awaiting_confirmation:
        if _AFFIRM.match(raw):
            return FastIntentResult(FastIntent.AFFIRM, skip_llm_extract=True)
        if _DENY.match(raw) or _CORRECT.search(raw):
            return FastIntentResult(FastIntent.CORRECT if _CORRECT.search(raw) else FastIntent.DENY, skip_llm_extract=True)

    if _CORRECT.search(raw) and len(raw) < 40:
        return FastIntentResult(FastIntent.CORRECT, skip_llm_extract=False)

    if _NEXT.match(raw):
        return FastIntentResult(
            FastIntent.NEXT,
            skip_llm_extract=True,
        )

    if _BACK.match(raw) and state.phase not in {ConversationPhase.OPENER, ConversationPhase.COMPLETION}:
        return FastIntentResult(FastIntent.GO_BACK, skip_llm_extract=True)

    return FastIntentResult(FastIntent.NONE)
