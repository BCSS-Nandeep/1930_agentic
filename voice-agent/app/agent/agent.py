"""Hybrid grievance interviewer: deterministic completeness + optional LLM phrasing."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.agent.confirmation import can_finalize, is_affirmative, is_denial, officer_summary, spoken_summary
from app.agent.extraction import extract_grievance_information
from app.agent.question_engine import get_missing_required_fields, is_grievance_complete, select_next_question
from app.agent.safety import contains_secret, is_injection, mask_secrets, refusal_for
from app.agent.schema import CompletionStatus, Grievance
from app.agent.validator import apply_patch
from app.config import get_settings
from app.conversation.session import ConversationState
from app.llm.client import complete
from app.llm.prompts import (
    CLOSING_HI,
    CORRECTION_PROMPT_HI,
    GIVE_UP_HI,
    GREETING_HI,
    REPHRASE_SYSTEM,
    STT_FAIL_HI,
)
from app.monitoring.logging import log_event
from app.agent.safety import INJECTION_REFUSAL_HI


@dataclass
class TurnResult:
    reply: str
    done: bool = False
    next_field: str | None = None
    debug: dict = field(default_factory=dict)


def _priority(grievance: Grievance) -> tuple[str, str]:
    amount = grievance.financial_loss.amount
    recent = bool(grievance.incident.date and ("just now" in (grievance.incident.time or "") or "recent" in (grievance.incident.time or "")))
    if grievance.financial_loss.occurred is False:
        return "LOW", "AI recommendation only: attempt without confirmed financial loss."
    if (amount is not None and amount >= 50000) or recent:
        return "CRITICAL", "AI recommendation only: large or very recent reported loss."
    if amount is not None and amount >= 10000:
        return "HIGH", "AI recommendation only: moderate-to-high reported loss."
    return "MEDIUM", "AI recommendation only: default pending human review."


def _detect_language(text: str, current: str) -> str:
    hi = sum(1 for ch in text if 0x0900 <= ord(ch) <= 0x097F)
    roman = (
        "mera", "mere", "hua", "hai", "hain", "paisa", "rupaye", "kal", "aaj",
        "upi", "nahi", "haan", "pata", "chale", "hazaar", "baje", "subah",
    )
    hits = sum(1 for t in roman if t in text.lower())
    if hi > 0 or hits >= 2:
        return "hi"
    if (current or "hi").startswith("hi") and hits >= 1:
        return "hi"
    latin = sum(1 for ch in text if "a" <= ch.lower() <= "z")
    if latin > 24 and hits == 0 and hi == 0:
        return "en"
    return current or "hi"


def save_grievance(grievance: Grievance) -> str:
    path = get_settings().grievance_dir() / f"{grievance.call_id}.json"
    path.write_text(json.dumps(grievance.dump_public(), ensure_ascii=False, indent=2), encoding="utf-8")
    log_event("AGENT", "grievance_saved", path=str(path), call_id=str(grievance.call_id))
    return str(path)


class GrievanceAgent:
    async def turn(self, state: ConversationState, user_text: str) -> TurnResult:
        debug: dict = {"tools": []}
        text = mask_secrets(user_text or "").strip()
        settings = get_settings()

        if not state.greeted:
            state.greeted = True
            if not text:
                state.messages.append({"role": "assistant", "content": GREETING_HI})
                log_event("AGENT", "greeting")
                return TurnResult(reply=GREETING_HI, debug={"node": "greeting"})

        if not text:
            state.failures += 1
            if state.failures >= settings.max_failures:
                state.grievance.completion_status = CompletionStatus.ABORTED
                return TurnResult(reply=GIVE_UP_HI, done=True, debug={"node": "give_up"})
            return TurnResult(reply=STT_FAIL_HI, debug={"node": "silence"})

        state.language = _detect_language(text, state.language)
        state.grievance.language = state.language
        state.grievance.victim.preferred_language = state.language

        if contains_secret(user_text):
            debug["tools"].append("safety")
            reply = refusal_for(state.language)
            state.messages.append({"role": "user", "content": mask_secrets(user_text)})
            state.messages.append({"role": "assistant", "content": reply})
            log_event("AGENT", "secret_rejected", call_id=str(state.call_id))
            return TurnResult(reply=reply, debug=debug)

        if is_injection(text):
            debug["tools"].append("prompt_guard")
            reply = INJECTION_REFUSAL_HI
            return TurnResult(reply=reply, debug=debug)

        if len(state.messages) >= settings.max_conversation_turns * 2:
            state.grievance.completion_status = CompletionStatus.ABORTED
            return TurnResult(reply=GIVE_UP_HI, done=True, debug={"node": "max_turns"})

        state.messages.append({"role": "user", "content": text})

        if state.awaiting_confirmation and not state.awaiting_correction:
            if is_affirmative(text):
                state.grievance.confirmed = True
                return self._finalize(state, debug)
            if is_denial(text):
                state.awaiting_correction = True
                state.grievance.confirmed = False
                state.awaiting_confirmation = False
                reply = CORRECTION_PROMPT_HI
                state.messages.append({"role": "assistant", "content": reply})
                return TurnResult(reply=reply, next_field="correction", debug={"node": "correction"})

        patch = await extract_grievance_information(
            text, state.grievance.dump_public(), state.grievance.call_started_at
        )
        debug["tools"].append("extract")
        debug["patch"] = patch
        reason = "correction" if state.awaiting_correction else "extraction"
        apply_patch(state.grievance, patch, reason=reason)
        if state.awaiting_correction:
            state.awaiting_correction = False
        log_event("AGENT", "state_updated", call_id=str(state.call_id), missing=get_missing_required_fields(state.grievance))

        if is_grievance_complete(state.grievance):
            state.awaiting_confirmation = True
            state.grievance.completion_status = CompletionStatus.AWAITING_CONFIRMATION
            reply = spoken_summary(state.grievance)
            state.messages.append({"role": "assistant", "content": reply})
            log_event("AGENT", "confirmation_prompt", call_id=str(state.call_id))
            return TurnResult(reply=reply, next_field="confirm", debug=debug)

        field, question = select_next_question(state.grievance, state.asked_questions, state.language)
        if field is None:
            state.awaiting_confirmation = True
            reply = spoken_summary(state.grievance)
            state.messages.append({"role": "assistant", "content": reply})
            return TurnResult(reply=reply, next_field="confirm", debug=debug)

        if field:
            state.asked_questions.add(field)
            state.last_question_field = field
        spoken = question or STT_FAIL_HI
        if settings.llm_configured:
            rephrased = await complete(
                REPHRASE_SYSTEM,
                json.dumps({"language": state.language, "field": field, "template": question, "known": state.grievance.dump_public()}, ensure_ascii=False),
                max_tokens=80,
            )
            if rephrased:
                spoken = rephrased.split("\n")[0].strip()
            else:
                debug["llm_busy"] = True
        log_event("AGENT", "next_question_selected", field=field, call_id=str(state.call_id))
        state.messages.append({"role": "assistant", "content": spoken})
        return TurnResult(reply=spoken, next_field=field, debug=debug)

    def _finalize(self, state: ConversationState, debug: dict) -> TurnResult:
        g = state.grievance
        g.ai_summary = officer_summary(g)
        g.priority_recommendation, g.priority_reason = _priority(g)
        g.completion_status = CompletionStatus.COMPLETED
        g.confirmed = True
        path = save_grievance(g)
        debug["saved"] = path
        debug["complete"] = can_finalize(g)
        state.end_time = datetime.now(timezone.utc).isoformat()
        state.messages.append({"role": "assistant", "content": CLOSING_HI})
        log_event("AGENT", "finalized", call_id=str(state.call_id), path=path)
        return TurnResult(reply=CLOSING_HI, done=True, debug=debug)


agent = GrievanceAgent()
