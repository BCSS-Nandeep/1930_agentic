"""Short acknowledge + one next question. LLM may rephrase, never choose the slot."""

from __future__ import annotations

import json
import re

from app.agent.dialogue_policy import ConversationAction, ConversationDecision
from app.agent.schema import Grievance
from app.config import get_settings
from app.conversation.session import ConversationState
from app.llm.client import complete
from app.llm.prompts import NLG_SYSTEM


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
    ack = decision.acknowledge or acknowledge_from(state, patch)
    q = (decision.template or "").strip()
    if decision.action == ConversationAction.CONFIRM_INFORMATION:
        return q
    if ack and q and q.lower().startswith(ack.lower()[: min(8, len(ack))]):
        ack = ""
    if ack and any(q.lower().startswith(p) for p in ("theek", "ji", "samajh", "okay")):
        ack = ""
    parts = [p for p in (ack, q) if p]
    # Avoid "Ji. Ji" / repeating the same clause.
    text = " ".join(parts).strip()
    text = re.sub(r"\s+", " ", text)
    return text


async def maybe_rephrase(spoken: str, decision: ConversationDecision, state: ConversationState, user_text: str) -> str:
    settings = get_settings()
    if not settings.llm_configured or not settings.nlg_use_llm:
        return spoken
    payload = {
        "language": state.language,
        "action": decision.action.value,
        "target_field": decision.target_field,
        "must_ask": decision.template,
        "draft": spoken,
        "last_user": user_text[:400],
        "known": {
            "amount": state.grievance.financial_loss.amount,
            "loss": state.grievance.financial_loss.occurred,
            "method": state.grievance.transaction.method,
            "bank": state.grievance.transaction.bank,
            "category": state.grievance.incident.fraud_category.value,
        },
        "rules": [
            "At most two short sentences.",
            "First sentence may briefly acknowledge new facts; do not thank the victim.",
            "Second sentence must ask only the target field.",
            "Do not re-ask known amount/date/method/bank/loss.",
            "Do not mention FIR, 1930 registration, freeze, or recovery.",
        ],
    }
    rephrased = await complete(NLG_SYSTEM, json.dumps(payload, ensure_ascii=False), max_tokens=90)
    if not rephrased:
        return spoken
    line = rephrased.split("\n")[0].strip().strip('"')
    if len(line) < 8 or len(line) > 280:
        return spoken
    return line
