"""Natural spoken responses. Workflow chooses the slot; NLG only verbalizes trusted facts."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.agent.dialogue_policy import ConversationAction, ConversationDecision
from app.agent.schema import Grievance
from app.config import get_settings
from app.conversation.session import ConversationState
from app.llm.client import complete_chat
from app.llm.prompts import NLG_CONTEXTUAL_SYSTEM
from app.monitoring.logging import log_event

_AMOUNT_TOKEN_RE = re.compile(r"₹\s*([\d,]+(?:\.\d+)?)|([\d,]+(?:\.\d+)?)\s*(?:rupaye|rupees|rs\.?)\b", re.I)
_CASUAL_SLANG_RE = re.compile(r"\b(arre\s+bhai|yaar|bhaiya|dude|bro)\b", re.I)


@dataclass
class ResponseContext:
    """Trusted input for NLG — only application-authored facts enter the prompt."""

    action: str
    phase: str
    facts: dict[str, Any] = field(default_factory=dict)
    story: dict[str, Any] = field(default_factory=dict)
    required_field: str | None = None
    confirmation_target: str | None = None
    language: str = "hinglish"
    previous_response: str | None = None
    draft: str = ""
    user_text: str = ""
    situation_summary: str = ""
    style: dict[str, Any] = field(
        default_factory=lambda: {
            "short": True,
            "spoken": True,
            "operator_friendly": True,
            "acknowledge_story": True,
        }
    )


def _fmt_amount(g: Grievance) -> str:
    fl = g.financial_loss
    count = int(fl.transaction_count or 1)
    per = fl.amount_per_transaction
    total = fl.total_amount if fl.total_amount is not None else fl.amount
    if per is not None and count >= 2 and total is not None:
        return f"₹{per:,.0f} × {count} (total ₹{total:,.0f})"
    if total is not None:
        n = f"{total:,.0f}"
        return f"lagbhag ₹{n}" if fl.approximate else f"₹{n}"
    if fl.amount_min is not None and fl.amount_max is not None:
        return f"lagbhag ₹{fl.amount_min:,.0f}–₹{fl.amount_max:,.0f}"
    return ""


def financial_facts_from_grievance(g: Grievance) -> dict[str, Any]:
    fl = g.financial_loss
    facts: dict[str, Any] = {}
    if fl.amount_per_transaction is not None:
        facts["amount_per_transaction"] = float(fl.amount_per_transaction)
    if fl.transaction_count is not None:
        facts["transaction_count"] = int(fl.transaction_count)
    if fl.total_amount is not None:
        facts["total_amount"] = float(fl.total_amount)
    elif fl.amount is not None:
        facts["total_amount"] = float(fl.amount)
    if fl.amount is not None:
        facts["amount"] = float(fl.amount)
    if fl.debit_legs:
        facts["debit_legs"] = list(fl.debit_legs)
        for leg in fl.debit_legs:
            try:
                facts.setdefault("_leg_amounts", [])
                facts["_leg_amounts"].append(float(leg["amount"]))
            except (KeyError, TypeError, ValueError):
                pass
    if fl.currency:
        facts["currency"] = fl.currency
    return facts


def story_facts_from_state(state: ConversationState) -> dict[str, Any]:
    """Non-financial trusted story cues for natural acknowledgement."""
    g = state.grievance
    n = state.narrative
    story: dict[str, Any] = {}
    if g.transaction.payment_platform:
        story["platform"] = g.transaction.payment_platform
    if g.transaction.bank:
        story["bank"] = g.transaction.bank
    if g.suspect.claimed_organization:
        story["claimed_org"] = g.suspect.claimed_organization
    if g.incident.how_contacted:
        story["how_contacted"] = g.incident.how_contacted
    if g.incident.fraud_category and g.incident.fraud_category.value not in {"UNKNOWN", "OTHER"}:
        story["fraud_category"] = g.incident.fraud_category.value
    if g.incident.date:
        story["date"] = g.incident.date
    if g.incident.time:
        story["time"] = g.incident.time
    if n.link_clicked:
        story["link_clicked"] = True
    if n.link_mentioned:
        story["link_mentioned"] = True
    if n.website_mentioned:
        story["website_mentioned"] = True
    if n.money_mentioned or g.financial_loss.occurred:
        story["money_lost"] = True
    if state.last_situation_summary:
        story["situation_summary"] = state.last_situation_summary[:200]
    return story


def build_response_context(
    decision: ConversationDecision,
    state: ConversationState,
    *,
    draft: str = "",
    facts: dict[str, Any] | None = None,
    confirmation_target: str | None = None,
    user_text: str = "",
) -> ResponseContext:
    lang = "en" if state.language.startswith("en") else "hinglish"
    return ResponseContext(
        action=decision.action.value,
        phase=state.phase.value,
        facts=facts or financial_facts_from_grievance(state.grievance),
        story=story_facts_from_state(state),
        required_field=decision.target_field,
        confirmation_target=confirmation_target,
        language=lang,
        previous_response=state.last_agent_reply,
        draft=draft,
        user_text=(user_text or "")[:400],
        situation_summary=(state.last_situation_summary or "")[:200],
    )


def _parse_spoken_amounts(text: str) -> list[float]:
    found: list[float] = []
    for m in _AMOUNT_TOKEN_RE.finditer(text or ""):
        raw = (m.group(1) or m.group(2) or "").replace(",", "")
        try:
            found.append(float(raw))
        except ValueError:
            continue
    return found


def validate_nlg_response(text: str, facts: dict[str, Any] | None) -> bool:
    """Reject NLG that invents or contradicts trusted financial amounts."""
    if _CASUAL_SLANG_RE.search(text or ""):
        return False
    if not facts:
        return True
    trusted: set[float] = set()
    for key in ("amount_per_transaction", "total_amount", "amount", "amount_min", "amount_max"):
        if facts.get(key) is not None:
            try:
                trusted.add(float(facts[key]))
            except (TypeError, ValueError):
                pass
    for val in facts.get("_leg_amounts") or []:
        try:
            trusted.add(float(val))
        except (TypeError, ValueError):
            pass
    for leg in facts.get("debit_legs") or []:
        if isinstance(leg, dict) and leg.get("amount") is not None:
            try:
                trusted.add(float(leg["amount"]))
            except (TypeError, ValueError):
                pass
    if not trusted:
        return True

    total = facts.get("total_amount")
    for m in re.finditer(r"\btotal\b[^\d₹]{0,16}₹?\s*([\d,]+(?:\.\d+)?)", text or "", re.I):
        try:
            claimed = float(m.group(1).replace(",", ""))
        except ValueError:
            return False
        if total is None or abs(claimed - float(total)) > 0.51:
            return False

    spoken = _parse_spoken_amounts(text)
    if not spoken:
        return True
    for val in spoken:
        if not any(abs(val - t) < 0.51 for t in trusted):
            return False
    return True


def acknowledge_from(state: ConversationState, patch: dict) -> str:
    """Story-aware ack from trusted state — never invent platforms/amounts."""
    g = state.grievance
    n = state.narrative
    lang_en = state.language.startswith("en")
    story = story_facts_from_state(state)

    # After amount confirm → next slot: bridge with story, don't re-state totals.
    if patch.get("_after_amount_confirm"):
        platform = story.get("platform") or story.get("claimed_org")
        if lang_en:
            if platform:
                return f"Okay. For this {platform} case,"
            return "Okay."
        if platform and (story.get("link_clicked") or story.get("link_mentioned")):
            return f"Theek hai. {platform} wale message/link ke baad,"
        if platform:
            return f"Theek hai. {platform} wale mamle mein,"
        return "Theek hai."

    amount_touched = (
        "financial_loss.amount" in patch
        or "financial_loss.amount_min" in patch
        or "financial_loss.transaction_count" in patch
    )
    # The patch carries known totals forward every turn. Only acknowledge an
    # amount the caller has not already heard back, or the agent sounds like a
    # loop ("Samajh gaya, ₹50,000" on every reply).
    if amount_touched:
        token = f"amount:{g.financial_loss.amount}:{g.financial_loss.transaction_count}"
        if token in state.acknowledged_facts:
            amount_touched = False
        else:
            state.acknowledged_facts.add(token)
    if state.last_question_field == "financial_loss.amount" and not amount_touched:
        if "financial_loss.transaction_count" not in patch:
            return ""

    count = int(g.financial_loss.transaction_count or 1)
    if amount_touched and count >= 2 and g.financial_loss.amount_per_transaction is not None:
        return ""

    amt = _fmt_amount(g) if (amount_touched or g.financial_loss.amount is not None) else ""
    platform = story.get("platform") or story.get("claimed_org")
    link = bool(story.get("link_clicked") or story.get("link_mentioned"))
    date = story.get("date")
    cat = story.get("fraud_category")

    # Rich one-liner when the victim just told a narrative with amount.
    if amount_touched and amt:
        if lang_en:
            bits = ["Understood"]
            if platform:
                bits.append(f"about the {platform} case")
            if link:
                bits.append("after the link")
            bits.append(f"— {amt}")
            return " ".join(bits) + "."
        bits: list[str] = []
        if platform and link:
            bits.append(f"Samajh gaya. {platform} wale link/OTP ke baad {amt} katne ki baat hai")
        elif platform:
            bits.append(f"Samajh gaya. {platform} se jude is mamle mein {amt}")
        elif link:
            bits.append(f"Samajh gaya. Link click ke baad {amt} katne ki baat hai")
        else:
            bits.append(f"Samajh gaya, {amt}")
        if date and "approximately" not in str(date):
            bits.append(f"({date})")
        elif date:
            bits.append("(lagbhag usi din)")
        return (bits[0] if len(bits) == 1 else bits[0]) + "."

    if patch.get("financial_loss.occurred") is True and "loss" not in state.acknowledged_facts:
        state.acknowledged_facts.add("loss")
        who = n.affected_person
        if who and who not in {"self", "victim"}:
            if lang_en:
                return f"Understood. Money went from your {who}'s account."
            label = {"brother": "bhai", "sister": "behen", "father": "pita", "mother": "maa", "wife": "wife"}.get(who, who)
            return f"Samajh gaya. Aapke {label} ke account se paise nikal gaye the."
        if platform:
            return (
                f"Samajh gaya. {platform} se jude mamle mein paise gaye."
                if not lang_en
                else f"Understood — money was lost in the {platform} case."
            )
        return "Samajh gaya. Paise chale gaye the." if not lang_en else "Understood. Money was lost."

    if patch.get("transaction.method"):
        return f"Theek hai, {patch['transaction.method']} se."
    if patch.get("transaction.utr_available") is True:
        return "Theek hai. Transaction ID aapke paas available hai." if not lang_en else "Okay. You have the transaction ID."
    if patch.get("transaction.utr_unknown") is True:
        return "Theek hai, UTR abhi nahi pata — koi baat nahi."
    if patch.get("incident.date") or patch.get("incident.time"):
        return "Theek hai."
    if platform and (n.website_mentioned or n.link_mentioned or cat == "PHISHING"):
        return f"Samajh gaya, {platform} wala mamla." if not lang_en else f"Understood, the {platform} case."
    if n.link_clicked:
        return "Theek hai, link click samajh gaya."
    if n.website_mentioned or n.link_mentioned:
        return "Ji, sun liya."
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

    # Story bridge after amount confirm: soften the stock method question.
    if patch.get("_after_amount_confirm") and decision.target_field == "transaction.method":
        story = story_facts_from_state(state)
        platform = story.get("platform") or story.get("claimed_org")
        if not state.language.startswith("en"):
            if platform:
                q = f"paise kaise kate — UPI, bank transfer, card, ya SMS/app debit?"
            else:
                q = "paise kaise gaye — UPI, bank transfer, card, ya kuch aur?"
        else:
            q = "how was the money taken — UPI, bank transfer, card, or something else?"

    if ack and q and q.lower().startswith(ack.lower()[: min(8, len(ack))]):
        ack = ""
    if ack and any(q.lower().startswith(p) for p in ("theek", "ji", "samajh", "okay")):
        if not any(k in ack.lower() for k in ("amazon", "link", "otp", "₹", "rup", "samajh gaya", "mamle", "message")):
            ack = ""
    parts = [p for p in (ack, q) if p]
    text = " ".join(parts).strip()
    text = re.sub(r"\s+", " ", text)
    # Capitalize first letter for spoken polish when ack ends with comma
    if text and not text[0].isupper() and not (0x0900 <= ord(text[0]) <= 0x097F):
        text = text[0].upper() + text[1:]
    return text


async def maybe_rephrase(
    spoken: str,
    decision: ConversationDecision,
    state: ConversationState,
    user_text: str,
    *,
    response_ctx: ResponseContext | None = None,
) -> str:
    settings = get_settings()
    if not settings.llm_configured or not settings.nlg_use_llm:
        return spoken

    from app.agent.context_builder import build_context

    ctx = build_context(state, user_text)
    rctx = response_ctx or build_response_context(decision, state, draft=spoken, user_text=user_text)
    if not rctx.user_text:
        rctx.user_text = (user_text or "")[:400]
    if not rctx.story:
        rctx.story = story_facts_from_state(state)
    if not rctx.situation_summary:
        rctx.situation_summary = state.last_situation_summary or ""

    messages: list[dict[str, str]] = [
        {"role": "system", "content": NLG_CONTEXTUAL_SYSTEM},
    ]
    messages.extend(ctx.for_nlg())

    payload = {
        "action": rctx.action,
        "must_ask_field": rctx.required_field,
        "trusted_financial_facts": rctx.facts,
        "trusted_story_facts": rctx.story,
        "situation_summary": rctx.situation_summary,
        "customer_just_said": rctx.user_text,
        "language": rctx.language,
        "style": rctx.style,
        "fallback_draft": spoken,
        "phase": rctx.phase,
    }
    task = (
        f"TRUSTED RESPONSE CONTEXT: {json.dumps(payload, ensure_ascii=False)}\n\n"
        "Speak like a professional, empathetic 1930 helpline officer on a phone call.\n"
        "Use polite formal Hinglish — never slang like 'Arre bhai' or 'yaar'.\n"
        "1) First short sentence: acknowledge what the customer JUST said with empathy, using ONLY "
        "trusted_story_facts / trusted_financial_facts / situation_summary "
        "(e.g. Amazon, OTP/link, amount, yesterday) — do NOT ignore their story.\n"
        "2) Second short sentence: ask ONLY for must_ask_field, naturally "
        "(not like a rigid form checklist).\n"
        "No markdown, no emojis, no invented banks/UTRs/amounts. Return ONLY spoken text."
    )
    messages.append({"role": "user", "content": task})

    log_event("NLG", "context_sent", msg_count=len(messages), turn=state.turn_index)

    rephrased = await complete_chat(messages, max_tokens=160)
    if not rephrased:
        log_event("NLG", "empty_fallback", draft=spoken[:80])
        return spoken
    # Allow up to 2 sentences.
    lines = [ln.strip().strip('"') for ln in rephrased.strip().split("\n") if ln.strip()]
    line = " ".join(lines[:2]).strip()
    if len(line) < 8 or len(line) > 420:
        return spoken
    if not validate_nlg_response(line, rctx.facts):
        log_event("NLG", "validation_rejected", draft=spoken[:80], rejected=line[:80])
        return spoken
    return line
