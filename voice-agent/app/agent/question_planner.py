"""Next-best question / follow-up. ConversationPhase is authoritative; LLM never chooses."""

from __future__ import annotations

from app.agent.dialogue_policy import ConversationAction, ConversationDecision
from app.agent.question_engine import (
    SPECS,
    _applies,
    _field_present,
    get_missing_required_fields,
    is_grievance_complete,
)
from app.agent.schema import Grievance
from app.agent.state import ConversationPhase
from app.agent.workflow import action_allowed, apply_next_phase, infer_phase, sync_phase
from app.conversation.session import ConversationState


FOLLOWUP_WEBSITE = "story.website_aftermath"
FOLLOWUP_AFTER_CLICK = "story.after_click"
FOLLOWUP_LINK_CLICK = "story.link_clicked"
FOLLOWUP_OPEN_ACCOUNT = "story.open_account"

TEMPLATES_HI = {
    FOLLOWUP_WEBSITE: "Us website par jaane ke baad kya hua?",
    FOLLOWUP_AFTER_CLICK: "Theek hai. Link par click karne ke baad aapke saath kya hua?",
    FOLLOWUP_LINK_CLICK: "Theek hai. Kya aapne us link par click kiya tha?",
    FOLLOWUP_OPEN_ACCOUNT: (
        "Thoda vistaar se batayein — kya hua tha, kitne paise gaye aur kaise gaye?"
    ),
    "incident.description": "Kripya apne shabdon mein batayein aapke saath kya hua.",
    "incident.fraud_category": "Ye kis tarah ki dhokhadhadi lagi — UPI, card, phishing, KYC, investment, ya kuch aur?",
    "financial_loss.occurred": "Kya koi paisa gaya, ya sirf koshish hui thi?",
    "incident.date": "Ye kab hua tha — aaj, kal, ya usse pehle?",
    "financial_loss.amount": "Lagbhag kitni rakaam gayi, rupaye mein?",
    "transaction.method": "Paise kaise gaye — UPI, bank transfer, card, ya kuch aur?",
    "transaction.bank": (
        "Agar aapko bank ya payment app ka naam yaad ho to bata dijiye, "
        "nahi to koi baat nahi."
    ),
    "transaction.utr": (
        "Agar aapke paas us transaction ka message ya UTR/transaction ID ho to bata dijiye — "
        "na ho to bhi chalega."
    ),
    "transaction.upi_id": "Agar yaad ho to jis UPI ID par paise gaye wo bata sakte hain.",
    "incident.how_contacted": "Aapse kaise contact hua — call, SMS, WhatsApp, email, ya website?",
    "suspect.website": "Koi website, link, ya app ka naam yaad ho to bata dijiye.",
    "suspect.claimed_organization": "Unhone kis sanstha ya bank ka naam liya tha, agar yaad ho?",
    "transaction.payment_platform": "Payment ya investment kis platform ya app par hua tha?",
    "suspect.phone": "Agar unka phone number ho to bata sakte hain, nahi to koi baat nahi.",
    "victim.name": "Record ke liye aapka naam le sakta hoon?",
}

TEMPLATES_EN = {
    FOLLOWUP_WEBSITE: "What happened after you went to that website?",
    FOLLOWUP_AFTER_CLICK: "Okay. What happened after you clicked the link?",
    FOLLOWUP_LINK_CLICK: "Did you click that link?",
    FOLLOWUP_OPEN_ACCOUNT: "Please tell me a little more — what happened, how much went, and how?",
    "incident.description": "In your own words, what happened?",
    "incident.fraud_category": "What kind of incident was this — UPI, card, phishing, KYC, investment, or something else?",
    "financial_loss.occurred": "Was any money lost, or was it only an attempt?",
    "incident.date": "When did this happen, or when did you notice it?",
    "financial_loss.amount": "Approximately how much money was involved?",
    "transaction.method": "How was the money sent — UPI, bank transfer, card, or something else?",
    "transaction.bank": "If you remember the bank or payment app, please tell me — otherwise that is fine.",
    "transaction.utr": (
        "If you have the transaction message or a UTR/transaction ID, please share it — "
        "it is fine if you do not."
    ),
    "transaction.upi_id": "If you remember, what UPI ID was the money sent to?",
    "incident.how_contacted": "How were you contacted — call, SMS, WhatsApp, email, or a website?",
    "suspect.website": "Do you remember any website, link, or app name?",
    "suspect.phone": "If you have their phone number you can share it, otherwise that is fine.",
    "victim.name": "May I have your name for the grievance record?",
    "suspect.claimed_organization": "Which organisation or bank did they claim to represent?",
    "transaction.payment_platform": "Which platform or app was used?",
}


def _t(key: str, language: str) -> str:
    table = TEMPLATES_EN if language.startswith("en") else TEMPLATES_HI
    return table.get(key) or TEMPLATES_HI.get(key, "Kripya thoda aur batayein.")


def _already_asked(state: ConversationState, key: str) -> bool:
    return key in state.asked_questions or key == state.last_question_field


def plan_discovery_followup(state: ConversationState) -> ConversationDecision | None:
    """Narrative-first: continue the story before a questionnaire slot."""
    n = state.narrative
    lang = state.language
    g = state.grievance
    if g.financial_loss.occurred is True or n.money_mentioned:
        return None
    if n.website_mentioned and not n.link_mentioned and not _already_asked(state, FOLLOWUP_WEBSITE):
        return ConversationDecision(
            ConversationAction.ASK_FOLLOWUP,
            FOLLOWUP_WEBSITE,
            _t(FOLLOWUP_WEBSITE, lang),
            "website mentioned; invite continuation",
            next_phase=ConversationPhase.DISCOVERY,
        )
    if n.link_mentioned and n.link_clicked is None and not _already_asked(state, FOLLOWUP_LINK_CLICK):
        return ConversationDecision(
            ConversationAction.ASK_FOLLOWUP,
            FOLLOWUP_LINK_CLICK,
            _t(FOLLOWUP_LINK_CLICK, lang),
            "link mentioned; confirm click",
            next_phase=ConversationPhase.DISCOVERY,
        )
    if n.link_clicked and not n.money_mentioned and not _already_asked(state, FOLLOWUP_AFTER_CLICK):
        return ConversationDecision(
            ConversationAction.ASK_FOLLOWUP,
            FOLLOWUP_AFTER_CLICK,
            _t(FOLLOWUP_AFTER_CLICK, lang),
            "click known; ask what happened next",
            next_phase=ConversationPhase.DISCOVERY,
        )
    if n.website_mentioned and n.link_mentioned and not n.money_mentioned and not _already_asked(state, FOLLOWUP_AFTER_CLICK):
        return ConversationDecision(
            ConversationAction.ASK_FOLLOWUP,
            FOLLOWUP_AFTER_CLICK,
            _t(FOLLOWUP_AFTER_CLICK, lang),
            "website+link; ask aftermath",
            next_phase=ConversationPhase.DISCOVERY,
        )
    return None


MIN_STORY_CHARS = 30


def plan_open_narrative(state: ConversationState) -> ConversationDecision | None:
    """Invite the caller to tell the story before running any slot question.

    A three-word opener ("mera paisa gaya") is not a story. Asking for one
    database field at that point is what makes intake feel like a form.
    """
    if _already_asked(state, FOLLOWUP_OPEN_ACCOUNT):
        return None
    g = state.grievance
    if g.financial_loss.amount is not None or g.transaction.method:
        return None
    story = (g.incident.victim_statement or "").strip()
    if len(story) >= MIN_STORY_CHARS:
        return None
    return ConversationDecision(
        ConversationAction.ASK_FOLLOWUP,
        FOLLOWUP_OPEN_ACCOUNT,
        _t(FOLLOWUP_OPEN_ACCOUNT, state.language),
        "story too thin for slot questions; invite an open account",
        next_phase=ConversationPhase.DISCOVERY,
    )


def select_slot(
    grievance: Grievance,
    asked: set[str],
    last_field: str | None,
    ask_counts: dict[str, int] | None = None,
    unavailable: set[str] | None = None,
) -> str | None:
    counts = ask_counts or {}
    candidates = []
    for spec in SPECS:
        if not _applies(spec, grievance):
            continue
        if _field_present(grievance, spec, unavailable):
            continue
        n = counts.get(spec.key, 0)
        if spec.optional and n >= 1:
            continue
        if (not spec.optional) and n >= 2:
            continue
        candidates.append(spec)
    if not candidates:
        return None
    # Do not re-pick the same slot immediately after one failed attempt.
    if last_field and counts.get(last_field, 0) < 1:
        for spec in candidates:
            if spec.key == last_field:
                return spec.key
    candidates.sort(key=lambda s: (1 if s.optional else 0, s.priority))
    return candidates[0].key


def _phase_for_field(field: str | None, state: ConversationState) -> ConversationPhase:
    if field in {FOLLOWUP_WEBSITE, FOLLOWUP_LINK_CLICK, FOLLOWUP_AFTER_CLICK, FOLLOWUP_OPEN_ACCOUNT}:
        return ConversationPhase.DISCOVERY
    if field == "incident.fraud_category":
        return ConversationPhase.CLASSIFICATION
    if field and field.startswith(("transaction.", "financial_loss.", "suspect.", "victim.")):
        return ConversationPhase.DETAIL_COLLECTION
    if field == "incident.description" and not state.narrative.money_mentioned:
        return ConversationPhase.DISCOVERY
    return infer_phase(state)


def _guard_decision(state: ConversationState, decision: ConversationDecision) -> ConversationDecision:
    """Reject actions illegal for the current phase; fall back safely."""
    phase = state.phase
    # Allow confirm/complete when planner is explicitly transitioning there.
    if (
        decision.action == ConversationAction.CONFIRM_INFORMATION
        and decision.next_phase == ConversationPhase.CONFIRMATION
    ):
        return decision
    if decision.action == ConversationAction.COMPLETE and decision.next_phase == ConversationPhase.COMPLETION:
        return decision
    if action_allowed(phase, decision.action):
        return decision
    if phase == ConversationPhase.CONFIRMATION:
        return ConversationDecision(
            ConversationAction.CONFIRM_INFORMATION,
            "confirm",
            "",
            f"coerced: {decision.action.value} not allowed in {phase.value}",
            next_phase=ConversationPhase.CONFIRMATION,
        )
    if phase == ConversationPhase.COMPLETION:
        return ConversationDecision(
            ConversationAction.COMPLETE,
            None,
            "",
            "already complete",
            next_phase=ConversationPhase.COMPLETION,
        )
    field = select_slot(
        state.grievance,
        state.asked_questions,
        state.last_question_field,
        state.ask_counts,
        state.unavailable_fields,
    )
    if field:
        return ConversationDecision(
            ConversationAction.ASK_NEXT_QUESTION,
            field,
            _t(field, state.language),
            f"coerced ask after illegal {decision.action.value} in {phase.value}",
            next_phase=_phase_for_field(field, state),
        )
    return ConversationDecision(
        ConversationAction.CONFIRM_INFORMATION,
        "confirm",
        "",
        "coerced confirm; no askable slots",
        next_phase=ConversationPhase.CONFIRMATION,
    )


def plan_next(state: ConversationState) -> ConversationDecision:
    """Authoritative planner: sync phase → decide action → attach next_phase."""
    sync_phase(state)
    g = state.grievance
    lang = state.language

    if state.phase == ConversationPhase.COMPLETION:
        return ConversationDecision(
            ConversationAction.COMPLETE,
            None,
            "",
            "phase=completion",
            next_phase=ConversationPhase.COMPLETION,
        )

    if state.phase == ConversationPhase.CONFIRMATION or is_grievance_complete(
        g, state.ask_counts, state.unavailable_fields
    ):
        decision = ConversationDecision(
            ConversationAction.CONFIRM_INFORMATION,
            "confirm",
            "",
            "required fields present or phase=confirmation",
            next_phase=ConversationPhase.CONFIRMATION,
        )
        return _guard_decision(state, decision)

    if state.phase in {ConversationPhase.DISCOVERY, ConversationPhase.CLASSIFICATION}:
        follow = None
        if state.phase == ConversationPhase.DISCOVERY:
            follow = plan_discovery_followup(state)
        if follow is None:
            follow = plan_open_narrative(state)
        if follow is not None:
            return _guard_decision(state, follow)

    field = select_slot(
        g,
        state.asked_questions,
        state.last_question_field,
        state.ask_counts,
        state.unavailable_fields,
    )
    if field is None:
        decision = ConversationDecision(
            ConversationAction.CONFIRM_INFORMATION,
            "confirm",
            "",
            "no remaining askable slots",
            next_phase=ConversationPhase.CONFIRMATION,
        )
        return _guard_decision(state, decision)

    next_phase = _phase_for_field(field, state)
    if state.phase == ConversationPhase.CLASSIFICATION and field != "incident.fraud_category":
        next_phase = ConversationPhase.DETAIL_COLLECTION

    remaining = get_missing_required_fields(g, state.ask_counts, state.unavailable_fields)
    decision = ConversationDecision(
        ConversationAction.ASK_NEXT_QUESTION,
        field,
        _t(field, lang),
        f"missing {field}; remaining={remaining}; phase={state.phase.value}",
        next_phase=next_phase,
    )
    return _guard_decision(state, decision)


def commit_planner_phase(state: ConversationState, decision: ConversationDecision) -> None:
    apply_next_phase(state, decision.next_phase)
