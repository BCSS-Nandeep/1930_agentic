"""Validate optional LLM extraction output. Never trust raw JSON."""

from __future__ import annotations

from typing import Any

# Allowlisted dotted keys LLM may fill (must match heuristic / schema).
ALLOWED_EXTRACTION_KEYS = frozenset(
    {
        "incident.description",
        "incident.victim_statement",
        "incident.fraud_category",
        "incident.date",
        "incident.discovered_date",
        "incident.time",
        "incident.how_contacted",
        "incident.affected_person",
        "financial_loss.occurred",
        "financial_loss.amount",
        "financial_loss.amount_per_transaction",
        "financial_loss.transaction_count",
        "financial_loss.amount_min",
        "financial_loss.amount_max",
        "financial_loss.approximate",
        "financial_loss.currency",
        "transaction.method",
        "transaction.bank",
        "transaction.payment_platform",
        "transaction.utr",
        "transaction.transaction_id",
        "transaction.utr_unknown",
        "transaction.utr_available",
        "transaction.upi_id",
        "suspect.phone",
        "suspect.website",
        "suspect.claimed_organization",
        "victim.name",
        "evidence.urls",
        "intent",
        "confidence",
        "entities",
    }
)

FRAUD_CATEGORIES = frozenset(
    {
        "UPI_FRAUD",
        "BANK_TRANSFER",
        "CARD_FRAUD",
        "INTERNET_BANKING",
        "PHISHING",
        "OTP_SCAM",
        "KYC_SCAM",
        "INVESTMENT_SCAM",
        "LOAN_SCAM",
        "JOB_SCAM",
        "SHOPPING_FRAUD",
        "SOCIAL_MEDIA_FRAUD",
        "IMPERSONATION",
        "REMOTE_ACCESS",
        "DIGITAL_ARREST",
        "SEXTORTION",
        "WALLET_FRAUD",
        "OTHER",
        "UNKNOWN",
    }
)


def validate_llm_extraction(data: Any) -> dict[str, Any]:
    """Return sanitized patch or {} on invalid output."""
    if not isinstance(data, dict):
        return {}
    out: dict[str, Any] = {}
    # Nested {intent, entities, confidence} shape
    entities = data.get("entities")
    if isinstance(entities, dict):
        data = {**{k: v for k, v in data.items() if k != "entities"}, **entities}

    confidence = data.get("confidence")
    if confidence is not None:
        try:
            conf = float(confidence)
            if conf < 0.35:
                return {}
        except (TypeError, ValueError):
            pass

    for key, value in data.items():
        if key in {"intent", "confidence", "entities"}:
            continue
        if key not in ALLOWED_EXTRACTION_KEYS:
            continue
        if value in (None, "", [], {}):
            continue
        if key == "incident.fraud_category":
            cat = str(value).upper().replace(" ", "_")
            if cat not in FRAUD_CATEGORIES:
                continue
            out[key] = cat
            continue
        if key == "financial_loss.occurred":
            if isinstance(value, bool):
                out[key] = value
            elif str(value).lower() in {"true", "yes", "haan"}:
                out[key] = True
            elif str(value).lower() in {"false", "no", "nahi"}:
                out[key] = False
            continue
        if key in {"financial_loss.amount", "financial_loss.amount_min", "financial_loss.amount_max", "financial_loss.amount_per_transaction"}:
            try:
                num = float(value)
                if num < 0 or num > 1e9:
                    continue
                out[key] = int(num) if num == int(num) else num
            except (TypeError, ValueError):
                continue
            continue
        if key == "financial_loss.transaction_count":
            try:
                n = int(value)
                if 1 <= n <= 20:
                    out[key] = n
            except (TypeError, ValueError):
                continue
            continue
        if key in {"transaction.utr_unknown", "transaction.utr_available", "financial_loss.approximate"}:
            out[key] = bool(value)
            continue
        # A model may answer "kal" instead of a date — resolve it or drop it, so a
        # relative word is never stored as if it were a date.
        if key in {"incident.date", "incident.discovered_date"}:
            from app.agent.timeref import local_today, resolve_date_hint

            iso, approx = resolve_date_hint(str(value), local_today())
            if not iso:
                continue
            out[key] = iso
            out[f"{key}_approximate"] = approx
            continue
        if isinstance(value, (str, int, float, bool, list)):
            if isinstance(value, str) and len(value) > 2000:
                value = value[:2000]
            out[key] = value
    return out
