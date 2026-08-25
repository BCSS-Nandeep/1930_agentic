"""Hybrid grievance interviewer: deterministic completeness + optional LLM phrasing."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.agent.confirmation import (
    can_finalize,
    is_affirmative,
    is_correction_request,
    officer_summary,
    spoken_summary,
)
from app.agent.context_builder import build_context
from app.agent.dialogue_policy import ConversationAction
from app.agent.extraction import extract_grievance_information, extract_narrative
from app.agent.facts import FactStatus
from app.agent.intent_router import FastIntent, route_fast_intent
from app.agent.nlg import compose_response, maybe_rephrase
from app.agent.question_engine import get_missing_required_fields, is_grievance_complete
from app.agent.question_planner import commit_planner_phase, plan_next
from app.agent.repair import repair_stt
from app.agent.response_formatter import format_agent_reply_for_tts
from app.agent.safety import INJECTION_REFUSAL_HI, contains_secret, is_injection, mask_secrets, refusal_for
from app.agent.schema import CompletionStatus, Grievance
from app.agent.state import ConversationPhase, TurnDebug
from app.agent.tools import builtins as _tools_builtins  # noqa: F401 — register tools
from app.agent.tools.executor import EXECUTOR
from app.agent.validator import apply_patch
from app.agent.workflow import sync_phase
from app.config import get_settings
from app.conversation.manager import SESSION_MANAGER
from app.conversation.session import ConversationState
from app.conversation.summary import update_conversation_summary
from app.llm.prompts import CLOSING_HI, CORRECTION_PROMPT_HI, GIVE_UP_HI, GREETING_HI, STT_FAIL_HI
from app.monitoring.logging import log_event


@dataclass
class TurnResult:
    reply: str
    done: bool = False
    next_field: str | None = None
    debug: dict = field(default_factory=dict)
    # Presentation form for TTS (identifiers spelled). Stored reply stays human-readable.
    reply_tts: str = ""
    interruption_generation: int = 0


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
    return TurnResult(
        reply=reply,
        done=done,
        next_field=next_field,
        debug=debug or {},
        reply_tts=tts,
        interruption_generation=state.interruption_generation,
    )


class GrievanceAgent:
    async def turn(self, state: ConversationState, user_text: str) -> TurnResult:
        """Main entry. Contract preserved: returns TurnResult(reply, done, next_field, debug)."""
        debug: dict = {"tools": [], "architecture": "phase1-15"}
        settings = get_settings()
        turn_gen = state.interruption_generation
        raw = mask_secrets(user_text or "").strip()
        text = repair_stt(raw)

        if not state.greeted:
            state.greeted = True
            state.phase = ConversationPhase.DISCOVERY
            if not text:
                state.messages.append({"role": "assistant", "content": GREETING_HI})
                log_event("AGENT", "greeting")
                td = TurnDebug(turn=state.turn_index, decision="GREETING", agent=GREETING_HI)
                state.last_debug = td.render()
                return _emit(state, GREETING_HI, debug={"node": "greeting", "trace": state.last_debug, "phase": state.phase.value})

        if not text:
            state.failures += 1
            if state.failures >= settings.max_failures:
                state.grievance.completion_status = CompletionStatus.ABORTED
                return _emit(state, GIVE_UP_HI, done=True, debug={"node": "give_up"})
            return _emit(state, STT_FAIL_HI, debug={"node": "silence"})

        state.turn_index += 1
        state.language = _detect_language(text, state.language)
        state.grievance.language = state.language
        state.grievance.victim.preferred_language = state.language
        sync_phase(state)

        if contains_secret(user_text):
            debug["tools"].append("safety")
            reply = refusal_for(state.language)
            state.messages.append({"role": "user", "content": mask_secrets(user_text)})
            state.messages.append({"role": "assistant", "content": reply})
            return _emit(state, reply, debug=debug)

        if is_injection(text):
            debug["tools"].append("prompt_guard")
            return _emit(state, INJECTION_REFUSAL_HI, debug=debug)

        if len(state.messages) >= settings.max_conversation_turns * 2:
            state.grievance.completion_status = CompletionStatus.ABORTED
            return _emit(state, GIVE_UP_HI, done=True, debug={"node": "max_turns"})

        # Stale turn after barge-in
        if state.interruption_generation != turn_gen:
            return _emit(state, "", debug={"node": "stale_interrupted"})

        state.messages.append({"role": "user", "content": text})
        ctx = build_context(state, text)
        debug["context"] = {
            "phase": ctx.phase.value,
            "missing": ctx.missing_fields[:8],
            "recent_turns": len(ctx.recent_turns),
        }

        # --- Fast intent router (before LLM extract) ---
        fast = route_fast_intent(text, state)
        debug["fast_intent"] = fast.intent.value

        if fast.intent == FastIntent.REPEAT_LAST and fast.decision and fast.decision.template:
            reply = fast.decision.template
            state.messages.append({"role": "assistant", "content": reply})
            return _emit(state, reply, next_field=state.last_question_field, debug={**debug, "node": "repeat"})

        if state.awaiting_confirmation and not state.awaiting_correction:
            if fast.intent == FastIntent.AFFIRM or is_affirmative(text):
                state.grievance.confirmed = True
                state.phase = ConversationPhase.COMPLETION
                return self._finalize(state, debug)
            if fast.intent in {FastIntent.CORRECT, FastIntent.DENY} or (
                is_correction_request(text) and len(text) < 48
            ):
                state.awaiting_correction = True
                state.grievance.confirmed = False
                state.awaiting_confirmation = False
                state.phase = ConversationPhase.CLARIFICATION
                reply = CORRECTION_PROMPT_HI
                state.messages.append({"role": "assistant", "content": reply})
                return _emit(state, reply, next_field="correction", debug={**debug, "node": "correction"})

            if not fast.skip_llm_extract:
                extra = await extract_grievance_information(
                    text, state.grievance.dump_public(), state.grievance.call_started_at, last_field=None
                )
            else:
                extra = {}
            useful = {
                k: v
                for k, v in extra.items()
                if k != "incident.description" and v not in (None, "", [], False)
            }
            if useful and not (is_affirmative(text) and len(text) < 24):
                apply_patch(state.grievance, extra, reason="confirmation_update")
                _commit_facts(state, extra)
                reply = spoken_summary(state.grievance)
                state.messages.append({"role": "assistant", "content": reply})
                return _emit(state, reply, next_field="confirm", debug={**debug, "node": "confirm_updated", "patch": extra})
            reply = "Kya ye sahi hai? Haan ya nahi mein bataiye."
            state.messages.append({"role": "assistant", "content": reply})
            return _emit(state, reply, next_field="confirm", debug={**debug, "node": "confirm_repeat"})

        last_field = state.last_question_field
        cues = extract_narrative(text)
        _merge_narrative(state, cues)

        patch: dict = {}
        if not fast.skip_llm_extract:
            patch = await extract_grievance_information(
                text,
                state.grievance.dump_public(),
                state.grievance.call_started_at,
                last_field=last_field,
                recent_messages=ctx.recent_turns,
            )
            debug["tools"].append("extract")
        debug["patch"] = patch
        reason = "correction" if state.awaiting_correction else "extraction"
        apply_patch(state.grievance, patch, reason=reason)
        updates = _commit_facts(state, patch)
        if state.awaiting_correction:
            state.awaiting_correction = False
        sync_phase(state)

        duplicate = last_field is not None and last_field in state.asked_questions
        decision = plan_next(state)
        if decision.target_field == last_field and state.ask_counts.get(last_field, 0) >= 2:
            duplicate = True
            decision = plan_next(state)

        # Optional read-only tool when planner requests CALL_TOOL
        if decision.action == ConversationAction.CALL_TOOL and decision.tool_name:
            tool_res = await EXECUTOR.execute(
                decision.tool_name,
                decision.tool_args or {},
                phase=state.phase,
                state=state,
                authorized=True,
            )
            debug["tool_result"] = {"ok": tool_res.ok, "error": tool_res.error, "name": tool_res.name}
            if tool_res.ok and tool_res.data.get("message_hi"):
                reply = str(tool_res.data["message_hi"])
                state.messages.append({"role": "assistant", "content": reply})
                commit_planner_phase(state, decision)
                return _emit(state, reply, debug=debug)

        agent_action = decision.to_agent_action()
        debug["action"] = agent_action.debug_dict()

        if decision.action == ConversationAction.CONFIRM_INFORMATION or is_grievance_complete(state.grievance):
            state.awaiting_confirmation = True
            state.phase = ConversationPhase.CONFIRMATION
            state.grievance.completion_status = CompletionStatus.AWAITING_CONFIRMATION
            reply = spoken_summary(state.grievance)
            state.messages.append({"role": "assistant", "content": reply})
            td = TurnDebug(
                turn=state.turn_index,
                user=text,
                extracted=patch,
                state_update=updates,
                fraud_type=state.grievance.incident.fraud_category.value,
                missing_critical=get_missing_required_fields(state.grievance),
                last_questions=state.last_agent_questions[-3:],
                duplicate=duplicate,
                decision=ConversationAction.CONFIRM_INFORMATION.value,
                target="confirm",
                agent=reply,
                reason=decision.reason,
            )
            state.last_debug = td.render()
            debug["trace"] = state.last_debug
            return _emit(state, reply, next_field="confirm", debug=debug)

        spoken = compose_response(decision, state, patch)
        spoken = await maybe_rephrase(spoken, decision, state, text)
        if decision.target_field:
            state.asked_questions.add(decision.target_field)
            state.ask_counts[decision.target_field] = state.ask_counts.get(decision.target_field, 0) + 1
            if state.ask_counts[decision.target_field] > 1:
                duplicate = True
            state.last_question_field = decision.target_field
        commit_planner_phase(state, decision)
        state.last_agent_questions.append(spoken)
        state.messages.append({"role": "assistant", "content": spoken})
        td = TurnDebug(
            turn=state.turn_index,
            user=text,
            extracted=patch,
            state_update=updates,
            fraud_type=state.grievance.incident.fraud_category.value,
            missing_critical=get_missing_required_fields(state.grievance),
            last_questions=state.last_agent_questions[-3:],
            duplicate=duplicate,
            decision=decision.action.value,
            target=decision.target_field,
            agent=spoken,
            reason=decision.reason,
        )
        state.last_debug = td.render()
        debug["trace"] = state.last_debug
        debug["decision"] = decision.action.value
        debug["target"] = decision.target_field
        debug["session"] = SESSION_MANAGER.runtime_dict(state)
        log_event("AGENT", "next_question_selected", field=decision.target_field, call_id=str(state.call_id))
        return _emit(state, spoken, next_field=decision.target_field, debug=debug)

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
        state.phase = ConversationPhase.COMPLETION
        state.messages.append({"role": "assistant", "content": CLOSING_HI})
        log_event("AGENT", "finalized", call_id=str(state.call_id), path=path)
        return _emit(state, CLOSING_HI, done=True, debug=debug)


agent = GrievanceAgent()
