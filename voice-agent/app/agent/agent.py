"""Hybrid grievance interviewer: deterministic completeness + optional LLM phrasing."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.agent.confirmation import (
    can_finalize,
    is_affirmative,
    is_correction_request,
    is_denial,
    officer_summary,
)
from app.agent.facts import FactStatus
from app.agent.intent_router import FastIntent
from app.agent.language_agent import TurnIntent, language_agent
from app.agent.nlg import (
    build_response_context,
    maybe_rephrase,
    story_facts_from_state,
)
from app.agent.response_formatter import format_agent_reply_for_tts
from app.agent.schema import CompletionStatus, Grievance
from app.agent.state import ConversationPhase
from app.agent.tools import builtins as _tools_builtins  # noqa: F401 — register tools
from app.config import get_settings
from app.conversation.session import ConversationState
from app.conversation.summary import update_conversation_summary
from app.monitoring.logging import log_event
from app.monitoring.trace import current_trace, end_turn


@dataclass
class TurnResult:
    reply: str
    done: bool = False
    next_field: str | None = None
    debug: dict = field(default_factory=dict)
    # Presentation form for TTS (identifiers spelled). Stored reply stays human-readable.
    reply_tts: str = ""
    interruption_generation: int = 0


def _looks_incomplete_fragment(text: str) -> bool:
    """STT often emits one word ('मेरा') before the rest of the story."""
    t = (text or "").strip()
    if not t:
        return False
    if is_affirmative(t) or is_denial(t) or is_correction_request(t):
        return False
    from app.agent.finance import is_count_only_utterance, parse_transaction_count
    from app.agent.timeref import has_relative_date

    if is_count_only_utterance(t) or parse_transaction_count(t):
        return False
    # Short date answers are complete ("kal hua", "आज", "parson").
    if has_relative_date(t):
        return False
    # Short payment-method / channel answers are complete ("UPI से", "card").
    if re.search(
        r"\b(upi|neft|imps|rtgs|card|debit|credit|cash|gpay|phonepe|paytm|bhim|"
        r"net\s*banking|wallet|bank|account|बैंक|अकाउंट|खात)\b",
        t,
        re.I,
    ):
        return False
    # Pure amount answers are complete.
    digits = re.sub(r"[^\d]", "", t)
    if digits.isdigit() and 100 <= int(digits) <= 100_000_000 and len(t) < 24:
        return False
    compact = re.sub(r"\s+", "", t)
    if len(compact) <= 8 and len(t.split()) <= 2:
        return True
    return False


def _priority(grievance: Grievance) -> tuple[str, str]:
    amount = grievance.financial_loss.amount
    recent = bool(
        grievance.incident.date
        and ("just now" in (grievance.incident.time or "") or "recent" in (grievance.incident.time or ""))
    )
    if grievance.financial_loss.occurred is False:
        return "LOW", "AI recommendation only: attempt without confirmed financial loss."
    if (amount is not None and amount >= 50000) or recent:
        return "CRITICAL", "AI recommendation only: large or very recent reported loss."
    if amount is not None and amount >= 10000:
        return "HIGH", "AI recommendation only: moderate-to-high reported loss."
    return "MEDIUM", "AI recommendation only: default pending human review."


async def _resolve_confirm_intent(
    text: str,
    state: ConversationState,
    fast: object,
) -> TurnIntent:
    """LLM-first yes/no/correct for confirmation turns; thin heuristics as offline fallback."""
    settings = get_settings()
    awaiting = bool(state.awaiting_confirmation or state.awaiting_amount_confirm)

    if settings.is_agentic_language and settings.llm_configured and awaiting:
        intent, conf = await language_agent.classify_intent(
            text,
            awaiting_confirm=True,
            last_agent_reply=state.last_agent_reply or "",
        )
        if intent != TurnIntent.UNCLEAR and conf >= 0.35:
            return intent
        # Still prefer LLM guess over regex when agentic, even at low conf for short replies.
        if intent != TurnIntent.UNCLEAR and len(text.strip()) < 24:
            return intent

    fi = getattr(fast, "intent", FastIntent.NONE)
    if fi == FastIntent.AFFIRM or (is_affirmative(text) and len(text) < 48):
        return TurnIntent.AFFIRM
    if fi in {FastIntent.CORRECT, FastIntent.DENY} or (
        is_correction_request(text) and len(text) < 48
    ):
        return TurnIntent.CORRECT if fi == FastIntent.CORRECT or is_correction_request(text) else TurnIntent.DENY
    if is_denial(text) and len(text) < 48:
        return TurnIntent.DENY
    return TurnIntent.UNCLEAR


async def _speak_turn(
    *,
    draft: str,
    decision: object,
    state: ConversationState,
    user_text: str,
    facts: dict | None = None,
    confirmation_target: str | None = None,
) -> str:
    """Dynamic speak: LanguageAgent primary, NLG rephrase fallback, draft last resort."""
    rctx = build_response_context(
        decision,  # type: ignore[arg-type]
        state,
        draft=draft,
        facts=facts,
        confirmation_target=confirmation_target,
        user_text=user_text,
    )
    settings = get_settings()
    if settings.is_agentic_language and settings.llm_configured and settings.nlg_use_llm:
        spoken = await language_agent.speak(
            must_ask_field=getattr(decision, "target_field", None),
            trusted_finance=rctx.facts,
            trusted_story=rctx.story or story_facts_from_state(state),
            user_text=user_text,
            situation_summary=state.last_situation_summary or "",
            language=rctx.language,
            fallback_draft=draft,
            phase=state.phase.value,
        )
        if spoken and spoken.strip():
            return spoken
    return await maybe_rephrase(draft, decision, state, user_text, response_ctx=rctx)  # type: ignore[arg-type]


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
    """Persist once per call_id via idempotent filing helper."""
    from app.agent.filing import file_grievance

    ticket_id, path, _created = file_grievance(grievance)
    log_event("AGENT", "grievance_saved", path=path, call_id=str(grievance.call_id), ticket_id=ticket_id)
    return path


def _merge_narrative(state: ConversationState, cues: dict) -> None:
    n = state.narrative
    if cues.get("website_mentioned"):
        n.website_mentioned = True
    if cues.get("link_mentioned"):
        n.link_mentioned = True
    if cues.get("link_clicked"):
        n.link_clicked = True
    if cues.get("money_mentioned"):
        n.money_mentioned = True
    if cues.get("affected_person"):
        n.affected_person = cues["affected_person"]


def _commit_facts(state: ConversationState, patch: dict) -> dict:
    updates = {}
    for key, value in patch.items():
        if not key or key.startswith("_"):
            continue
        prev = state.facts.get(key)
        status = FactStatus.PROVIDED
        if key.endswith("unknown") and value is True:
            status = FactStatus.NOT_AVAILABLE
        if prev.value not in (None, "", False) and prev.value != value and prev.status != FactStatus.UNKNOWN:
            status = FactStatus.CORRECTED
        conf = 0.7 if state.grievance.financial_loss.approximate and "amount" in key else 0.92
        if key in {"financial_loss.amount_min", "financial_loss.amount_max"}:
            conf = 0.7
            status = FactStatus.INFERRED if status == FactStatus.PROVIDED else status
        state.facts.commit(key, value, status=status, confidence=conf)
        updates[key] = value
    return updates


def _emit(state: ConversationState, reply: str, *, done: bool = False, next_field: str | None = None, debug: dict | None = None) -> TurnResult:
    state.last_agent_reply = reply
    state.agent_speaking = True
    update_conversation_summary(state)
    tts = format_agent_reply_for_tts(reply)
    dbg = dict(debug or {})
    tr = current_trace()
    if tr:
        action = dbg.get("node") or dbg.get("decision") or tr.agent_action
        end_turn(
            tr,
            reply=reply,
            phase=state.phase.value,
            action=str(action) if action else None,
            facts_after=state.grievance.dump_public(),
        )
        dbg["trace_id"] = tr.trace_id
        dbg["latency"] = tr.latency_breakdown()
        if get_settings().debug or get_settings().trace_logging_enabled:
            dbg["trace_timeline"] = tr.timeline_text()
    return TurnResult(
        reply=reply,
        done=done,
        next_field=next_field,
        debug=dbg,
        reply_tts=tts,
        interruption_generation=state.interruption_generation,
    )


class GrievanceAgent:
    async def turn(self, state: ConversationState, user_text: str) -> TurnResult:
        """Main entry. LangGraph orchestrates existing Hybrid B nodes when enabled."""
        from app.agent.langgraph_runtime import run_grievance_turn

        return await run_grievance_turn(self, state, user_text)

    def _finalize(self, state: ConversationState, debug: dict) -> TurnResult:
        from app.agent.filing import already_filed, closing_with_ticket, file_grievance

        g = state.grievance
        if already_filed(g) and g.ticket_id:
            msg = closing_with_ticket(g.ticket_id, state.language)
            debug["saved"] = str(get_settings().grievance_dir() / f"{g.call_id}.json")
            debug["complete"] = True
            debug["duplicate_file"] = True
            state.phase = ConversationPhase.COMPLETION
            if not state.messages or state.messages[-1].get("content") != msg:
                state.messages.append({"role": "assistant", "content": msg})
            log_event("AGENT", "finalized_duplicate", call_id=str(state.call_id), ticket_id=g.ticket_id)
            return _emit(state, msg, done=True, debug=debug)

        from app.agent.case_summary import build_case_description

        # Filed description is composed from facts; the caller's own words stay
        # in incident.victim_statement.
        g.incident.description = build_case_description(g)
        g.ai_summary = officer_summary(g)
        g.priority_recommendation, g.priority_reason = _priority(g)
        g.confirmed = True
        prev_status = g.completion_status
        g.completion_status = CompletionStatus.COMPLETED
        try:
            ticket_id, path, created = file_grievance(g)
        except OSError:
            g.completion_status = prev_status
            raise
        debug["saved"] = path
        debug["complete"] = can_finalize(g)
        debug["ticket_id"] = ticket_id
        debug["file_created"] = created
        state.end_time = datetime.now(timezone.utc).isoformat()
        state.phase = ConversationPhase.COMPLETION
        msg = closing_with_ticket(ticket_id, state.language)
        state.messages.append({"role": "assistant", "content": msg})
        log_event("AGENT", "finalized", call_id=str(state.call_id), path=path, ticket_id=ticket_id)
        return _emit(state, msg, done=True, debug=debug)


agent = GrievanceAgent()
