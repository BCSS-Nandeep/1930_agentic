"""LangGraph turn nodes for the 1930 cyber-fraud voice agent.

Each user utterance is one graph invoke. ConversationState lives in SESSIONS
(cycles across turns). Nodes reuse Hybrid B helpers — LLM never owns workflow.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.agent.confirmation import (
    is_affirmative,
    is_correction_request,
    is_denial,
    spoken_summary,
)
from app.agent.context_builder import build_context
from app.agent.dialogue_policy import ConversationAction, ConversationDecision
from app.agent.extraction import extract_grievance_information, extract_narrative
from app.agent.finance import financial_confirm_needed, spoken_financial_confirm
from app.agent.intent_router import FastIntent, route_fast_intent
from app.agent.language_agent import TurnIntent
from app.agent.nlg import compose_response, financial_facts_from_grievance
from app.agent.question_engine import get_missing_required_fields, is_grievance_complete
from app.agent.question_planner import commit_planner_phase, plan_next
from app.agent.repair import repair_stt
from app.agent.safety import INJECTION_REFUSAL_HI, contains_secret, is_injection, mask_secrets, refusal_for
from app.agent.schema import CompletionStatus
from app.agent.state import ConversationPhase, TurnDebug
from app.agent.tools.executor import EXECUTOR
from app.agent.validator import apply_patch, changed_fields
from app.agent.workflow import sync_phase
from app.config import get_settings
from app.conversation.manager import SESSION_MANAGER
from app.conversation.session import ConversationState
from app.llm.prompts import CORRECTION_PROMPT_HI, GIVE_UP_HI, GREETING_HI, STT_FAIL_HI
from app.monitoring.logging import log_event
from app.monitoring.trace import StageEvent, begin_turn, current_trace, financial_xray_summary


@dataclass
class TurnPayload:
    """Ephemeral per-turn bag. ConversationState is the durable session object."""

    agent: Any
    state: ConversationState
    user_text: str
    text: str = ""
    debug: dict = field(default_factory=dict)
    halt: bool = False
    result: Any = None  # TurnResult | None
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
    trace: Any = None  # TurnTrace — rebound across LangGraph node tasks


def _mark(payload: TurnPayload, node: str, **extra: Any) -> None:
    payload.debug.setdefault("graph_path", []).append(node)
    payload.debug["orchestrator"] = "langgraph"
    log_event(
        "LANGGRAPH",
        "node",
        node=node,
        session_id=str(payload.state.call_id),
        route=payload.route,
        halt=payload.halt,
        **{k: v for k, v in extra.items() if v is not None},
    )
    tr = current_trace()
    if tr:
        tr.emit(
            StageEvent(
                component="langgraph",
                event="node",
                decision=node,
                phase=payload.state.phase.value,
                output_summary={"route": payload.route, "halt": payload.halt},
            )
        )


def _looks_incomplete_fragment(text: str) -> bool:
    from app.agent.agent import _looks_incomplete_fragment as _impl

    return _impl(text)


async def node_receive(payload: TurnPayload) -> TurnPayload:
    """Greeting, silence, safety, barge-in stale, incomplete STT scrap."""
    from app.agent.agent import TurnResult, _detect_language, _emit

    _mark(payload, "receive")
    state = payload.state
    settings = get_settings()
    payload.debug.setdefault("tools", [])
    payload.debug.setdefault("architecture", "phase1-15+langgraph")
    payload.turn_gen = state.interruption_generation
    raw = mask_secrets(payload.user_text or "").strip()
    payload.text = repair_stt(raw)
    payload.prev_phase = state.phase.value
    payload.facts_before = state.grievance.dump_public()
    text = payload.text

    if not state.greeted:
        state.greeted = True
        state.phase = ConversationPhase.DISCOVERY
        if not text:
            state.messages.append({"role": "assistant", "content": GREETING_HI})
            log_event("AGENT", "greeting")
            td = TurnDebug(turn=state.turn_index, decision="GREETING", agent=GREETING_HI)
            state.last_debug = td.render()
            tr = begin_turn(
                session_id=str(state.call_id),
                call_id=str(state.call_id),
                turn_id=state.turn_index,
                phase=state.phase.value,
                previous_phase=payload.prev_phase,
                user_text="",
                facts_before=payload.facts_before,
            )
            tr.agent_action = "GREETING"
            payload.trace = tr
            payload.result = _emit(
                state,
                GREETING_HI,
                debug={**payload.debug, "node": "greeting", "trace": state.last_debug, "phase": state.phase.value},
            )
            payload.halt = True
            return payload

    if not text:
        state.failures += 1
        payload.trace = begin_turn(
            session_id=str(state.call_id),
            call_id=str(state.call_id),
            turn_id=state.turn_index,
            phase=state.phase.value,
            previous_phase=payload.prev_phase,
            user_text="",
            facts_before=payload.facts_before,
        )
        if state.failures >= settings.max_failures:
            state.grievance.completion_status = CompletionStatus.ABORTED
            payload.result = _emit(state, GIVE_UP_HI, done=True, debug={**payload.debug, "node": "give_up"})
            payload.halt = True
            return payload
        payload.result = _emit(state, STT_FAIL_HI, debug={**payload.debug, "node": "silence"})
        payload.halt = True
        return payload

    state.turn_index += 1
    state.language = _detect_language(text, state.language)
    state.grievance.language = state.language
    state.grievance.victim.preferred_language = state.language
    sync_phase(state)

    tr = begin_turn(
        session_id=str(state.call_id),
        call_id=str(state.call_id),
        turn_id=state.turn_index,
        phase=state.phase.value,
        previous_phase=payload.prev_phase,
        user_text=text,
        facts_before=payload.facts_before,
    )
    tr.current_phase = state.phase.value
    payload.trace = tr

    if contains_secret(payload.user_text):
        payload.debug["tools"].append("safety")
        reply = refusal_for(state.language)
        state.messages.append({"role": "user", "content": mask_secrets(payload.user_text)})
        state.messages.append({"role": "assistant", "content": reply})
        payload.result = _emit(state, reply, debug=payload.debug)
        payload.halt = True
        return payload

    if is_injection(text):
        payload.debug["tools"].append("prompt_guard")
        payload.result = _emit(state, INJECTION_REFUSAL_HI, debug=payload.debug)
        payload.halt = True
        return payload

    if len(state.messages) >= settings.max_conversation_turns * 2:
        state.grievance.completion_status = CompletionStatus.ABORTED
        payload.result = _emit(state, GIVE_UP_HI, done=True, debug={**payload.debug, "node": "max_turns"})
        payload.halt = True
        return payload

    if state.interruption_generation != payload.turn_gen:
        payload.result = _emit(state, "", debug={**payload.debug, "node": "stale_interrupted"})
        payload.halt = True
        return payload

    state.messages.append({"role": "user", "content": text})
    payload.ctx = build_context(state, text)
    payload.debug["context"] = {
        "phase": payload.ctx.phase.value,
        "missing": payload.ctx.missing_fields[:8],
        "recent_turns": len(payload.ctx.recent_turns),
    }

    if (
        _looks_incomplete_fragment(text)
        and not state.awaiting_confirmation
        and not state.awaiting_amount_confirm
        and not state.awaiting_correction
    ):
        reply = (
            "Ji, aage batayiye — main sun raha hoon."
            if not state.language.startswith("en")
            else "Go ahead — I'm listening. Please continue."
        )
        state.messages.append({"role": "assistant", "content": reply})
        payload.result = _emit(
            state,
            reply,
            next_field=state.last_question_field,
            debug={**payload.debug, "node": "incomplete_fragment"},
        )
        payload.halt = True
        return payload

    payload.route = "control"
    return payload


async def node_control(payload: TurnPayload) -> TurnPayload:
    """Fast intent, amount confirm, final confirm → file route."""
    from app.agent.agent import _emit, _resolve_confirm_intent, _speak_turn, _commit_facts
    from app.monitoring.trace import current_trace

    _mark(payload, "control")
    state = payload.state
    text = payload.text
    debug = payload.debug
    tr = payload.trace or current_trace()
    if tr is None:
        # Should not happen after receive; create a minimal trace for stages.
        tr = begin_turn(
            session_id=str(state.call_id),
            call_id=str(state.call_id),
            turn_id=state.turn_index,
            phase=state.phase.value,
            previous_phase=payload.prev_phase,
            user_text=text,
            facts_before=payload.facts_before,
        )
        payload.trace = tr

    with tr.stage("control_router", input_summary={"text": text[:80]}, phase=state.phase.value) as bag:
        fast = route_fast_intent(text, state)
        bag["decision"] = fast.intent.value
        bag["output_summary"] = {"skip_llm_extract": fast.skip_llm_extract}
    payload.fast = fast
    debug["fast_intent"] = fast.intent.value

    if fast.intent == FastIntent.REPEAT_LAST and fast.decision and fast.decision.template:
        reply = fast.decision.template
        state.messages.append({"role": "assistant", "content": reply})
        payload.result = _emit(
            state, reply, next_field=state.last_question_field, debug={**debug, "node": "repeat"}
        )
        payload.halt = True
        return payload

    if state.awaiting_amount_confirm and not state.awaiting_confirmation:
        confirm_intent = await _resolve_confirm_intent(text, state, fast)
        debug["lang_intent"] = confirm_intent.value
        if confirm_intent == TurnIntent.REPEAT:
            last = state.last_agent_reply or (state.messages[-1]["content"] if state.messages else "")
            if last:
                state.messages.append({"role": "assistant", "content": last})
                payload.result = _emit(
                    state,
                    last,
                    next_field="financial_loss.amount",
                    debug={**debug, "node": "amount_confirm_repeat"},
                )
                payload.halt = True
                return payload
        if confirm_intent == TurnIntent.AFFIRM:
            state.grievance.financial_loss.amount_confirmed = True
            state.awaiting_amount_confirm = False
            sync_phase(state)
            decision = plan_next(state)
            agent_action = decision.to_agent_action()
            agent_action.facts = financial_facts_from_grievance(state.grievance)
            debug["action"] = agent_action.debug_dict()
            draft = compose_response(decision, state, {"_after_amount_confirm": True})
            spoken = await _speak_turn(
                draft=draft,
                decision=decision,
                state=state,
                user_text=text,
                facts=agent_action.facts,
            )
            if decision.target_field:
                state.asked_questions.add(decision.target_field)
                state.ask_counts[decision.target_field] = state.ask_counts.get(decision.target_field, 0) + 1
                state.last_question_field = decision.target_field
            commit_planner_phase(state, decision)
            state.last_agent_questions.append(spoken)
            state.messages.append({"role": "assistant", "content": spoken})
            payload.result = _emit(
                state,
                spoken,
                next_field=decision.target_field,
                debug={**debug, "node": "amount_confirmed", "decision": decision.action.value},
            )
            payload.halt = True
            return payload
        if confirm_intent in {TurnIntent.CORRECT, TurnIntent.DENY}:
            state.awaiting_amount_confirm = False
            fl = state.grievance.financial_loss
            fl.amount_confirmed = False
            fl.amount = None
            fl.amount_per_transaction = None
            fl.transaction_count = None
            fl.total_amount = None
            state.last_question_field = "financial_loss.amount"
            reply = (
                "Theek hai. Lagbhag kitni rakam kati thi, rupaye mein?"
                if not state.language.startswith("en")
                else "Okay. Approximately how much was debited?"
            )
            state.messages.append({"role": "assistant", "content": reply})
            payload.result = _emit(
                state, reply, next_field="financial_loss.amount", debug={**debug, "node": "amount_reask"}
            )
            payload.halt = True
            return payload
        if len(text.strip()) < 20:
            reply = (
                "Kya ye amount sahi hai? Haan ya nahi mein bataiye."
                if not state.language.startswith("en")
                else "Is that amount correct? Please say yes or no."
            )
            state.messages.append({"role": "assistant", "content": reply})
            payload.result = _emit(
                state,
                reply,
                next_field="financial_loss.amount",
                debug={**debug, "node": "amount_confirm_clarify"},
            )
            payload.halt = True
            return payload

    if state.awaiting_confirmation and not state.awaiting_correction:
        confirm_intent = await _resolve_confirm_intent(text, state, fast)
        debug["lang_intent"] = confirm_intent.value
        if confirm_intent == TurnIntent.AFFIRM:
            state.grievance.confirmed = True
            state.phase = ConversationPhase.COMPLETION
            payload.route = "file"
            return payload
        # A correction usually carries the corrected value ("nahi, 45000 tha").
        # Always read the utterance before asking what was wrong, so a fact the
        # caller just gave is never thrown away.
        extra = await extract_grievance_information(
            text, state.grievance.dump_public(), state.grievance.call_started_at, last_field=None
        )
        unavailable = extra.pop("_unavailable", None)
        if unavailable:
            for key in unavailable:
                state.unavailable_fields.add(str(key))
        # Only genuinely new values justify re-reading the summary back. Narrative
        # text and facts already on file do not.
        useful = {
            k: v
            for k, v in changed_fields(state.grievance, extra).items()
            if k not in {"incident.description", "incident.victim_statement"}
            and not k.endswith(("_approximate", "utr_unknown", "utr_available"))
            and v is not False
        }

        # "Bank ka naam nahi pata" contains a negation but denies a detail, not
        # the summary — it must not send the caller into the correction loop.
        if confirm_intent in {TurnIntent.CORRECT, TurnIntent.DENY} and not useful and not unavailable:
            state.awaiting_correction = True
            state.grievance.confirmed = False
            state.awaiting_confirmation = False
            state.phase = ConversationPhase.CLARIFICATION
            reply = CORRECTION_PROMPT_HI
            state.messages.append({"role": "assistant", "content": reply})
            payload.result = _emit(
                state, reply, next_field="correction", debug={**debug, "node": "correction"}
            )
            payload.halt = True
            return payload

        if useful and confirm_intent != TurnIntent.AFFIRM:
            reason = "caller_correction" if confirm_intent == TurnIntent.CORRECT else "confirmation_update"
            apply_patch(state.grievance, extra, reason=reason)
            _commit_facts(state, extra)
            reply = spoken_summary(state.grievance)
            state.messages.append({"role": "assistant", "content": reply})
            payload.result = _emit(
                state, reply, next_field="confirm", debug={**debug, "node": "confirm_updated", "patch": extra}
            )
            payload.halt = True
            return payload
        if unavailable:
            # They told us they cannot supply a detail — reassure, do not re-ask.
            reply = (
                "Koi baat nahi, wo zaroori nahi hai. Baaki jankari sahi hai?"
                if not state.language.startswith("en")
                else "That is alright, it is not mandatory. Is the rest correct?"
            )
        else:
            reply = "Kya ye sahi hai? Haan ya nahi mein bataiye."
        state.messages.append({"role": "assistant", "content": reply})
        payload.result = _emit(state, reply, next_field="confirm", debug={**debug, "node": "confirm_repeat"})
        payload.halt = True
        return payload

    payload.route = "understand"
    return payload


async def node_understand(payload: TurnPayload) -> TurnPayload:
    """Extract + merge + finance. Errors route to recover."""
    from app.agent.agent import _commit_facts, _merge_narrative
    from app.monitoring.trace import current_trace

    _mark(payload, "understand", retry=payload.retry)
    state = payload.state
    text = payload.text
    debug = payload.debug
    fast = payload.fast
    ctx = payload.ctx
    tr = payload.trace or current_trace()
    if tr is None:
        tr = begin_turn(
            session_id=str(state.call_id),
            call_id=str(state.call_id),
            turn_id=state.turn_index,
            phase=state.phase.value,
            previous_phase=payload.prev_phase,
            user_text=text,
            facts_before=payload.facts_before,
        )
        payload.trace = tr
    last_field = state.last_question_field
    payload.last_field = last_field

    cues = extract_narrative(text)
    _merge_narrative(state, cues)

    patch: dict = {}
    try:
        if not fast.skip_llm_extract:
            with tr.stage("semantic_merge", input_summary={"last_field": last_field}, phase=state.phase.value) as bag:
                patch = await extract_grievance_information(
                    text,
                    state.grievance.dump_public(),
                    state.grievance.call_started_at,
                    last_field=last_field,
                    recent_messages=ctx.recent_turns,
                )
                bag["output_summary"] = {
                    "keys": [k for k in patch.keys() if not k.startswith("_")][:20],
                    "finance_patch": {k: patch[k] for k in patch if k.startswith("financial_loss.")},
                }
            debug["tools"].append("extract")
    except Exception as exc:
        payload.error = str(exc)[:200]
        payload.route = "recover"
        log_event(
            "LANGGRAPH",
            "extract_error",
            session_id=str(state.call_id),
            error=payload.error,
            retry=payload.retry,
        )
        return payload

    unavailable = patch.pop("_unavailable", None)
    if unavailable:
        for key in unavailable:
            state.unavailable_fields.add(str(key))
        debug["unavailable_fields"] = sorted(state.unavailable_fields)

    situation = patch.pop("_situation_summary", None)
    if situation:
        debug["situation"] = situation
        state.last_situation_summary = str(situation)[:240]
    tool_trace = patch.pop("_tool_trace", None)
    if tool_trace:
        debug["semantic_tools"] = tool_trace
    debug["patch"] = patch
    reason = "correction" if state.awaiting_correction else "extraction"
    with tr.stage("state_update", phase=state.phase.value) as bag:
        before_fl = state.grievance.dump_public().get("financial_loss") or {}
        apply_patch(state.grievance, patch, reason=reason)
        updates = _commit_facts(state, patch)
        if state.awaiting_correction:
            state.awaiting_correction = False
        sync_phase(state)
        after_fl = state.grievance.dump_public().get("financial_loss") or {}
        bag["output_summary"] = {
            "before": financial_xray_summary(before_fl if isinstance(before_fl, dict) else {}),
            "after": financial_xray_summary(after_fl if isinstance(after_fl, dict) else {}),
        }
        tr.set_fact_diff(
            {"financial_loss": before_fl},
            {"financial_loss": after_fl},
        )
    tr.emit(
        StageEvent(
            component="finance",
            event="completed",
            decision="normalize_totals",
            output_summary=financial_xray_summary(
                state.grievance.dump_public().get("financial_loss") or {}
            ),
        )
    )
    payload.patch = patch
    payload.updates = updates
    payload.error = None
    payload.route = "check"
    return payload


async def node_recover(payload: TurnPayload) -> TurnPayload:
    """Retry extract within limit; otherwise graceful user-facing reply."""
    from app.agent.agent import _emit

    _mark(payload, "recover", error=payload.error)
    settings = get_settings()
    max_retries = max(0, int(getattr(settings, "langgraph_max_extract_retries", 1)))
    payload.retry += 1
    if payload.retry <= max_retries:
        log_event(
            "LANGGRAPH",
            "extract_retry",
            session_id=str(payload.state.call_id),
            retry=payload.retry,
        )
        payload.route = "understand"
        payload.error = None
        return payload

    reply = (
        "Maaf kijiye, main aapki baat samajhne mein dikkat aa rahi hai. "
        "Kripya thoda short mein dobara batayein."
        if not payload.state.language.startswith("en")
        else "Sorry, I had trouble understanding that. Please repeat briefly."
    )
    payload.state.messages.append({"role": "assistant", "content": reply})
    payload.result = _emit(
        payload.state,
        reply,
        next_field=payload.state.last_question_field,
        debug={**payload.debug, "node": "recover_exhausted", "error": payload.error},
    )
    payload.halt = True
    payload.route = "end"
    return payload


async def node_check(payload: TurnPayload) -> TurnPayload:
    """Missing fields / amount confirm / complete → route."""
    from app.monitoring.trace import current_trace

    _mark(payload, "check")
    state = payload.state
    ctx = payload.ctx
    tr = payload.trace or current_trace()
    if tr is None:
        tr = begin_turn(
            session_id=str(state.call_id),
            call_id=str(state.call_id),
            turn_id=state.turn_index,
            phase=state.phase.value,
            previous_phase=payload.prev_phase,
            user_text=payload.text,
            facts_before=payload.facts_before,
        )
        payload.trace = tr
    last_field = payload.last_field
    debug = payload.debug

    if financial_confirm_needed(state.grievance.financial_loss):
        payload.route = "amount_confirm"
        debug["missing_fields"] = get_missing_required_fields(state.grievance, state.ask_counts, state.unavailable_fields)
        return payload

    duplicate = last_field is not None and last_field in state.asked_questions
    with tr.stage("planner", phase=state.phase.value) as bag:
        decision = plan_next(state)
        if decision.target_field == last_field and state.ask_counts.get(last_field or "", 0) >= 2:
            duplicate = True
            decision = plan_next(state)
        bag["decision"] = decision.action.value
        bag["output_summary"] = {"target": decision.target_field, "reason": decision.reason}
        bag["next_phase"] = getattr(decision.next_phase, "value", None) if decision.next_phase else None
        tr.agent_action = decision.action.value
        tr.missing_fields = list(ctx.missing_fields[:12]) if ctx else []
        tr.next_phase = bag["next_phase"]

    payload.decision = decision
    debug["missing_fields"] = get_missing_required_fields(state.grievance, state.ask_counts, state.unavailable_fields)
    debug["duplicate_slot"] = duplicate

    if decision.action == ConversationAction.CALL_TOOL and decision.tool_name:
        payload.route = "call_tool"
        return payload
    if decision.action == ConversationAction.CONFIRM_INFORMATION or is_grievance_complete(
        state.grievance, state.ask_counts, state.unavailable_fields
    ):
        payload.route = "confirm_speak"
        return payload
    payload.route = "plan_speak"
    return payload


async def node_amount_confirm(payload: TurnPayload) -> TurnPayload:
    from app.agent.agent import _emit, _speak_turn

    _mark(payload, "amount_confirm")
    state = payload.state
    text = payload.text
    debug = payload.debug
    state.awaiting_amount_confirm = True
    state.last_question_field = "financial_loss.amount"
    facts = financial_facts_from_grievance(state.grievance)
    reply = spoken_financial_confirm(state.grievance, state.language)
    fake = ConversationDecision(
        ConversationAction.CONFIRM_INFORMATION,
        "financial_loss.amount",
        reply,
        "confirm financial multiplicity total",
    )
    reply = await _speak_turn(
        draft=reply,
        decision=fake,
        state=state,
        user_text=text,
        facts=facts,
        confirmation_target="financial_loss",
    )
    state.last_agent_questions.append(reply)
    state.messages.append({"role": "assistant", "content": reply})
    debug["action"] = {"action_type": "CONFIRM", "target": "financial_loss", "facts": facts}
    payload.result = _emit(
        state,
        reply,
        next_field="financial_loss.amount",
        debug={**debug, "node": "amount_confirm", "facts": facts},
    )
    payload.halt = True
    return payload


async def node_call_tool(payload: TurnPayload) -> TurnPayload:
    from app.agent.agent import _emit

    _mark(payload, "call_tool")
    state = payload.state
    decision = payload.decision
    debug = payload.debug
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
        payload.result = _emit(state, reply, debug=debug)
        payload.halt = True
        return payload
    # Fall through to plan_speak if tool had no spoken message.
    payload.route = "plan_speak"
    return payload


async def node_confirm_speak(payload: TurnPayload) -> TurnPayload:
    from app.agent.agent import _emit

    _mark(payload, "confirm_speak")
    state = payload.state
    debug = payload.debug
    decision = payload.decision
    patch = payload.patch
    updates = payload.updates
    duplicate = bool(debug.get("duplicate_slot"))

    state.awaiting_confirmation = True
    state.phase = ConversationPhase.CONFIRMATION
    state.grievance.completion_status = CompletionStatus.AWAITING_CONFIRMATION
    reply = spoken_summary(state.grievance)
    state.messages.append({"role": "assistant", "content": reply})
    td = TurnDebug(
        turn=state.turn_index,
        user=payload.text,
        extracted=patch,
        state_update=updates,
        fraud_type=state.grievance.incident.fraud_category.value,
        missing_critical=get_missing_required_fields(state.grievance, state.ask_counts, state.unavailable_fields),
        last_questions=state.last_agent_questions[-3:],
        duplicate=duplicate,
        decision=ConversationAction.CONFIRM_INFORMATION.value,
        target="confirm",
        agent=reply,
        reason=getattr(decision, "reason", "complete"),
    )
    state.last_debug = td.render()
    debug["trace"] = state.last_debug
    payload.result = _emit(state, reply, next_field="confirm", debug=debug)
    payload.halt = True
    return payload


async def node_plan_speak(payload: TurnPayload) -> TurnPayload:
    from app.agent.agent import _emit, _speak_turn

    _mark(payload, "plan_speak")
    state = payload.state
    debug = payload.debug
    decision = payload.decision or plan_next(state)
    patch = payload.patch
    updates = payload.updates
    last_field = payload.last_field
    duplicate = bool(debug.get("duplicate_slot"))

    agent_action = decision.to_agent_action()
    agent_action.facts = financial_facts_from_grievance(state.grievance)
    debug["action"] = agent_action.debug_dict()

    draft = compose_response(decision, state, patch)
    spoken = await _speak_turn(
        draft=draft,
        decision=decision,
        state=state,
        user_text=payload.text,
        facts=agent_action.facts,
    )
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
        user=payload.text,
        extracted=patch,
        state_update=updates,
        fraud_type=state.grievance.incident.fraud_category.value,
        missing_critical=get_missing_required_fields(state.grievance, state.ask_counts, state.unavailable_fields),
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
    payload.result = _emit(state, spoken, next_field=decision.target_field, debug=debug)
    payload.halt = True
    return payload


async def node_file(payload: TurnPayload) -> TurnPayload:
    """File once after confirmation. Never creates duplicate tickets."""
    _mark(payload, "file")
    try:
        payload.result = payload.agent._finalize(payload.state, payload.debug)
    except OSError as exc:
        # Persist failure — keep confirmation pending, no ticket.
        g = payload.state.grievance
        g.completion_status = CompletionStatus.AWAITING_CONFIRMATION
        g.confirmed = True
        payload.state.awaiting_confirmation = True
        payload.state.phase = ConversationPhase.CONFIRMATION
        from app.agent.agent import _emit

        reply = (
            "Maaf kijiye, grievance save karne mein technical problem aa gayi. "
            "Kripya thodi der baad phir 'haan' boliye."
            if not payload.state.language.startswith("en")
            else "Sorry, we could not save just now. Please say yes again in a moment."
        )
        payload.state.messages.append({"role": "assistant", "content": reply})
        payload.result = _emit(
            payload.state,
            reply,
            next_field="confirm",
            debug={**payload.debug, "node": "file_error", "error": str(exc)[:160]},
        )
        log_event("LANGGRAPH", "file_failed", session_id=str(payload.state.call_id), error=str(exc)[:200])
    payload.halt = True
    return payload


async def run_nodes_linear(payload: TurnPayload) -> Any:
    """Same node sequence without LangGraph (import/fallback path)."""
    payload = await node_receive(payload)
    if payload.halt:
        return payload.result
    payload = await node_control(payload)
    if payload.halt:
        return payload.result
    if payload.route == "file":
        payload = await node_file(payload)
        return payload.result

    while True:
        payload = await node_understand(payload)
        if payload.route == "recover":
            payload = await node_recover(payload)
            if payload.halt:
                return payload.result
            continue
        break

    payload = await node_check(payload)
    if payload.route == "amount_confirm":
        payload = await node_amount_confirm(payload)
        return payload.result
    if payload.route == "call_tool":
        payload = await node_call_tool(payload)
        if payload.halt:
            return payload.result
        if payload.route == "plan_speak":
            payload = await node_plan_speak(payload)
            return payload.result
    if payload.route == "confirm_speak":
        payload = await node_confirm_speak(payload)
        return payload.result
    payload = await node_plan_speak(payload)
    return payload.result
