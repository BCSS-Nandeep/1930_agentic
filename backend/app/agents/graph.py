"""Stateful grievance workflow with registered tools only."""

from __future__ import annotations

import re
from typing import Any, TypedDict

from app.agents.tools import call_tool
from app.security.prompt_guard import INJECTION_REFUSAL, is_injection
from app.security.sanitize import REFUSAL, contains_secret, mask_secrets

CONSENT_NOTICE = (
    "You are speaking with an AI-assisted cyber-fraud grievance system. "
    "This is a proof-of-concept on a test number and is not the official 1930 service. "
    "This call may be recorded and transcribed for grievance processing. "
    "Please do not share passwords, PINs, CVVs, or OTPs."
)

INTRO = (
    "Hello. I will help record the details of a cyber-fraud incident. "
    + CONSENT_NOTICE
    + " You may speak in English, Hindi, Telugu, or mixed languages. How can I help you today?"
)

FALLBACK = "I'm temporarily unable to process that response. Please repeat the information."
SILENCE = "I did not hear a response. Please repeat the information."
GIVE_UP = (
    "I'm unable to continue this automated interaction. "
    "Please use the designated official grievance channel or authorized human assistance."
)

CONFIRM_RE = re.compile(
    r"\b(yes|yeah|yep|correct|confirm|confirmed|sari|avunu|haan|theek|okay|ok)\b",
    re.I,
)
UNKNOWN_RE = re.compile(
    r"\b(don't know|do not know|not sure|ledu|teliyadu|nahi pata|unknown|no idea|i don't have)\b",
    re.I,
)
MAX_FAILURES = 3


class AgentState(TypedDict, total=False):
    call_id: str
    node: str
    language: str
    fraud_type: str
    collected: dict[str, Any]
    asked_suspect: bool
    failures: int
    last_question_field: str
    history: list[dict[str, str]]
    case_number: str
    done: bool
    model: str
    aborted: bool


def new_state(call_id: str) -> AgentState:
    return AgentState(
        call_id=call_id,
        node="CALL_STARTED",
        language="",
        fraud_type="",
        collected={},
        asked_suspect=False,
        failures=0,
        last_question_field="",
        history=[],
        case_number="",
        done=False,
        model="workflow-v1",
        aborted=False,
    )


def _apply_answer(state: AgentState, field: str, text: str, entities: dict) -> None:
    collected = state["collected"]
    lowered = text.lower().strip()
    unknown = bool(UNKNOWN_RE.search(text))
    if field == "amount":
        if entities.get("amount") is not None:
            collected["amount"] = entities["amount"]
        elif unknown:
            collected["amount"] = None
            collected["financial_loss"] = False
    elif field == "transaction_time":
        collected["transaction_time"] = entities.get("transaction_time") or text.strip()
    elif field == "bank":
        collected["bank"] = entities.get("bank") or text.strip()
    elif field == "how_happened":
        collected["how_happened"] = text
        collected["description"] = text
    elif field == "utr_or_upi":
        if unknown:
            collected["utr_unknown"] = True
        collected.update({k: entities[k] for k in ("utr", "transaction_id", "upi_id") if k in entities})
        if not unknown and not any(k in collected for k in ("utr", "transaction_id", "upi_id")):
            collected["transaction_id"] = text.strip()
        v = call_tool("validate_transaction_data", collected)
        collected.update(v["collected"])
    elif field == "name":
        collected["name"] = text.strip()[:128]
    elif field == "suspect":
        if unknown or lowered in {"no", "none", "ledu", "nahi"}:
            collected["suspect_skipped"] = True
        else:
            if entities.get("suspect_phone"):
                collected["suspect_phone"] = entities["suspect_phone"]
            if entities.get("website"):
                collected["website"] = entities["website"]
            if entities.get("upi_id"):
                collected["suspect_upi"] = entities["upi_id"]
            collected["other_identifiers"] = text
        state["asked_suspect"] = True
    elif field == "card_type":
        collected["card_type"] = text.strip()
    elif field == "merchant_or_channel":
        collected["merchant"] = text.strip()
        collected["channel"] = text.strip()
    elif field == "card_in_possession":
        collected["card_in_possession"] = (
            "yes" if re.search(r"\b(yes|still|undi|haan)\b", lowered) else "no"
        )
    elif field == "channel":
        collected["channel"] = text.strip()
    elif field == "website_or_sender":
        collected["website"] = entities.get("website") or text.strip()
    elif field == "information_entered":
        collected["information_entered"] = mask_secrets(text)
    elif field == "money_transferred":
        no = bool(re.search(r"\b(no|not|ledu|nahi)\b", lowered))
        collected["money_transferred"] = not no
        if entities.get("amount"):
            collected["amount"] = entities["amount"]
        collected["financial_loss"] = collected["money_transferred"]
    elif field == "platform":
        collected["platform"] = text.strip()
    elif field == "payment_method":
        collected["payment_method"] = text.strip()
    elif field == "communication_channel":
        collected["communication_channel"] = text.strip()
        collected["channel"] = text.strip()
    elif field == "description":
        collected["description"] = text
    elif field == "confirm":
        if CONFIRM_RE.search(text):
            collected["confirmed"] = True
        else:
            for k, v in entities.items():
                if v is not None:
                    collected[k] = v
            collected.pop("confirmed", None)


def step(state: AgentState, user_text: str) -> tuple[AgentState, str, dict]:
    debug: dict = {"tools": []}
    if state.get("done") or state.get("aborted"):
        return state, "This call is already complete.", debug

    if contains_secret(user_text):
        debug["tools"].append("sanitize_secrets")
        return state, REFUSAL, debug

    if is_injection(user_text):
        debug["tools"].append("prompt_guard")
        return state, INJECTION_REFUSAL, debug

    if user_text.strip():
        lid = call_tool("identify_language", user_text)
        debug["tools"].append("identify_language")
        state["language"] = lid["language"]
        state["collected"]["language"] = lid["language"]

    entities = call_tool("extract_entities", user_text) if user_text.strip() else {}
    debug["tools"].append("extract_entities")

    node = state["node"]
    if node in ("CALL_STARTED", "LANGUAGE_IDENTIFICATION", "CONSENT", "INCIDENT_IDENTIFICATION"):
        state["node"] = "INCIDENT_IDENTIFICATION"
        if not user_text.strip():
            return state, INTRO, debug
        clf = call_tool("classify_fraud", user_text)
        debug["tools"].append("classify_fraud")
        state["fraud_type"] = clf["fraud_type"]
        state["collected"]["fraud_type"] = clf["fraud_type"]
        state["collected"]["how_happened"] = user_text
        state["collected"]["description"] = user_text
        for k, v in entities.items():
            if v is not None and k not in state["collected"]:
                state["collected"][k] = v
            elif k in {"amount", "bank", "upi_id", "utr", "transaction_id", "transaction_time"} and v:
                state["collected"][k] = v
        field, question = call_tool(
            "get_next_question", state["fraud_type"], state["collected"], state["asked_suspect"]
        )
        debug["tools"].append("get_next_question")
        state["last_question_field"] = field or ""
        state["node"] = "FRAUD_CLASSIFICATION" if field else "USER_CONFIRMATION"
        if field == "confirm":
            state["last_question_field"] = "confirm"
            return state, _spoken_summary(state) + " " + question, debug
        state["node"] = "TRANSACTION_DETAILS"
        reply = (
            "I understand. I will help record the details of the incident. "
            f"This appears to be a {clf['fraud_type'].replace('_', ' ').lower()} report. {question}"
        )
        return state, reply, debug

    if not user_text.strip():
        state["failures"] = int(state.get("failures") or 0) + 1
        if state["failures"] >= MAX_FAILURES:
            state["aborted"] = True
            state["done"] = True
            return state, GIVE_UP, debug
        return state, SILENCE, debug

    field = state.get("last_question_field") or ""
    if field:
        _apply_answer(state, field, user_text, entities)

    field, question = call_tool(
        "get_next_question", state.get("fraud_type") or "OTHER", state["collected"], state["asked_suspect"]
    )
    debug["tools"].append("get_next_question")
    if field == "suspect":
        state["node"] = "SUSPECT_DETAILS"
        state["last_question_field"] = "suspect"
        return state, question, debug
    if field == "confirm":
        state["node"] = "USER_CONFIRMATION"
        state["last_question_field"] = "confirm"
        return state, _spoken_summary(state) + " " + question, debug
    if field is None:
        v = call_tool("validate_transaction_data", state["collected"])
        debug["tools"].append("validate_transaction_data")
        state["collected"].update(v["collected"])
        state["node"] = "CREATE_CASE"
        return state, "__CREATE_CASE__", debug

    state["node"] = "TRANSACTION_DETAILS"
    state["last_question_field"] = field
    return state, question or FALLBACK, debug


def _spoken_summary(state: AgentState) -> str:
    c = state["collected"]
    amount = c.get("amount")
    amt = f"Rs {amount:,.0f}" if isinstance(amount, (int, float)) else "amount not specified"
    return (
        f"Here is what I have recorded. Name: {c.get('name') or 'not provided'}. "
        f"Type: {state.get('fraud_type')}. Amount: {amt}. "
        f"When: {c.get('transaction_time') or 'not provided'}. "
        f"Bank or app: {c.get('bank') or 'not provided'}. "
        f"Transaction ID: {c.get('utr') or c.get('transaction_id') or 'not provided'}. "
        f"I will record this information for the grievance. "
        f"Recovery of funds depends on subsequent authorized investigation and banking action."
    )


def run_turn(state: dict, user_text: str) -> tuple[dict, str, dict]:
    st, reply, debug = step(state, user_text)  # type: ignore[arg-type]
    return dict(st), reply, debug
