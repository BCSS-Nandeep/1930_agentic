"""Explicit tools the grievance agent may call. No SQL, shell, or arbitrary HTTP."""

from __future__ import annotations

import re

from app.agents.fields import get_missing_fields, next_question
from app.services.language import identify_language
from app.services.nlp import classify_fraud, extract_entities
from app.services.priority import calculate_priority

UTR_OK = re.compile(r"^[A-Za-z0-9]{8,22}$")


def validate_transaction_data(collected: dict) -> dict:
    errors: list[str] = []
    amount = collected.get("amount")
    if amount is not None:
        try:
            val = float(amount)
            if val <= 0 or val > 100_000_000:
                errors.append("amount_out_of_range")
        except (TypeError, ValueError):
            errors.append("amount_invalid")
    utr = collected.get("utr") or collected.get("transaction_id")
    if utr and not collected.get("utr_unknown") and not UTR_OK.match(str(utr).strip()):
        errors.append("utr_format")
        collected.pop("utr", None)
        collected.pop("transaction_id", None)
        collected["utr_unknown"] = True
    return {"ok": not errors, "errors": errors, "collected": collected}


def calculate_priority_tool(collected: dict) -> dict:
    amount = collected.get("amount")
    prio, reason, conf = calculate_priority(
        amount=float(amount) if amount is not None else None,
        transaction_time=collected.get("transaction_time") or "",
        transaction_count=int(collected.get("transaction_count") or 1),
        financial_loss=bool(collected.get("financial_loss", amount is not None)),
        active_compromise=bool(collected.get("active_compromise", False)),
    )
    return {
        "priority": prio.value,
        "priority_reason": reason,
        "priority_confidence": conf,
    }


REGISTERED_TOOLS = {
    "identify_language": identify_language,
    "classify_fraud": classify_fraud,
    "extract_entities": extract_entities,
    "get_missing_fields": lambda fraud_type, collected: get_missing_fields(fraud_type, collected),
    "get_next_question": lambda fraud_type, collected, asked_suspect: next_question(
        fraud_type, collected, asked_suspect
    ),
    "validate_transaction_data": validate_transaction_data,
    "calculate_priority": calculate_priority_tool,
}


def call_tool(name: str, *args, **kwargs):
    fn = REGISTERED_TOOLS.get(name)
    if fn is None:
        raise PermissionError(f"Tool not registered: {name}")
    return fn(*args, **kwargs)
