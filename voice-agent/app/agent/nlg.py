"""Short acknowledge + one next question. LLM may rephrase, never choose the slot."""

from __future__ import annotations

import json
import re

from app.agent.dialogue_policy import ConversationAction, ConversationDecision
from app.agent.schema import Grievance
from app.config import get_settings
from app.conversation.session import ConversationState
from app.llm.client import complete, complete_chat
from app.llm.prompts import NLG_CONTEXTUAL_SYSTEM, NLG_SYSTEM
from app.monitoring.logging import log_event


def _fmt_amount(g: Grievance) -> str:
    if g.financial_loss.amount is not None:
        n = f"{g.financial_loss.amount:,.0f}"
        return f"lagbhag ₹{n}" if g.financial_loss.approximate else f"₹{n}"
    if g.financial_loss.amount_min is not None and g.financial_loss.amount_max is not None:
        return f"lagbhag ₹{g.financial_loss.amount_min:,.0f}–₹{g.financial_loss.amount_max:,.0f}"
    return ""


def acknowledge_from(state: ConversationState, patch: dict) -> str:
    g = state.grievance
    n = state.narrative
    lang_en = state.language.startswith("en")
    if state.last_question_field == "financial_loss.amount" and "financial_loss.amount" not in patch and "financial_loss.amount_min" not in patch:
        return ""
    if "financial_loss.amount" in patch or "financial_loss.amount_min" in patch:
        amt = _fmt_amount(g)
        if amt:
            return f"Theek hai, {amt}." if not lang_en else f"Okay, {amt}."
    if patch.get("financial_loss.occurred") is True:
        who = n.affected_person
        if who and who not in {"self", "victim"}:
            if lang_en:
                return f"Understood. Money went from your {who}'s account."
            label = {"brother": "bhai", "sister": "behen", "father": "pita", "mother": "maa", "wife": "wife"}.get(who, who)
            return f"Samajh gaya. Aapke {label} ke account se paise nikal gaye the."
        return "Samajh gaya. Paise chale gaye the." if not lang_en else "Understood. Money was lost."
    if patch.get("transaction.method"):
        return f"Theek hai, {patch['transaction.method']} se."
    if patch.get("transaction.utr_available") is True:
        return "Theek hai. Transaction ID aapke paas available hai." if not lang_en else "Okay. You have the transaction ID."
    if patch.get("transaction.utr_unknown") is True:
        return "Theek hai, UTR abhi nahi pata — koi baat nahi."
    if patch.get("incident.date") or patch.get("incident.time"):
        return "Theek hai."
    if n.link_clicked:
        return "Theek hai."
    if n.website_mentioned or n.link_mentioned:
        return "Ji."
    return ""


def compose_response(decision: ConversationDecision, state: ConversationState, patch: dict) -> str:
    if decision.action == ConversationAction.REPEAT_LAST:
        return (decision.template or state.last_agent_reply or "").strip()
    if decision.action == ConversationAction.ANSWER_FACT:
        return (decision.template or "").strip()
    ack = decision.acknowledge or acknowledge_from(state, patch)
    q = (decision.template or "").strip()
    if decision.action == ConversationAction.CONFIRM_INFORMATION:
        return q
    if ack and q and q.lower().startswith(ack.lower()[: min(8, len(ack))]):
        ack = ""
    if ack and any(q.lower().startswith(p) for p in ("theek", "ji", "samajh", "okay")):
        ack = ""
    parts = [p for p in (ack, q) if p]
    text = " ".join(parts).strip()
    text = re.sub(r"\s+", " ", text)
    return text


async def maybe_rephrase(spoken: str, decision: ConversationDecision, state: ConversationState, user_text: str) -> str:
    settings = get_settings()
    if not settings.llm_configured or not settings.nlg_use_llm:
        return spoken

    from app.agent.context_builder import build_context

    ctx = build_context(state, user_text)
    messages: list[dict[str, str]] = [
        {"role": "system", "content": NLG_CONTEXTUAL_SYSTEM},
    ]
    # Compact context only — never dump entire session history.
    messages.extend(ctx.for_nlg())

    grievance_summary = {
        "name": state.grievance.victim.name,
        "fraud_type": state.grievance.incident.fraud_category.value,
        "amount": state.grievance.financial_loss.amount,
        "method": state.grievance.transaction.method,
        "bank": state.grievance.transaction.bank,
        "date": state.grievance.incident.date,
        "platform": state.grievance.transaction.payment_platform,
        "phase": state.phase.value,
    }
    grievance_summary = {k: v for k, v in grievance_summary.items() if v is not None}

    task = (
        f"COLLECTED GRIEVANCE STATE: {json.dumps(grievance_summary, ensure_ascii=False)}\n\n"
        f"TARGET FIELD TO ASK: {decision.target_field}\n"
        f"DRAFT RESPONSE: {spoken}\n\n"
        f"Generate a natural spoken response (1-2 short sentences). "
        f"Acknowledge the customer's last message briefly if appropriate, "
        f"then ask for the target field. Use recent turns for continuity. "
        f"Language: {'Hindi/Hinglish' if state.language == 'hi' else 'English'}. "
        f"Return ONLY the spoken text, nothing else."
    )
    messages.append({"role": "user", "content": task})

    log_event("NLG", "context_sent", msg_count=len(messages), turn=state.turn_index)

    rephrased = await complete_chat(messages, max_tokens=120)
    if not rephrased:
        return spoken
    line = rephrased.split("\n")[0].strip().strip('"')
    if len(line) < 8 or len(line) > 300:
        return spoken
    return line
