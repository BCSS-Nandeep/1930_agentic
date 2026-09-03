"""Human-readable case text built from confirmed facts.

Two rules this module exists to enforce:

1. Unknown facts are simply left out. The caller never hears "bank specified nahi",
   "amount unknown", or any other internal field state.
2. The filed description is composed from extracted facts — it is never a
   concatenation of the caller's raw utterances.
"""

from __future__ import annotations

from datetime import date

from app.agent.schema import FraudType, Grievance
from app.agent.timeref import spoken_date

_CATEGORY_HI = {
    FraudType.UPI_FRAUD: "UPI fraud",
    FraudType.BANK_TRANSFER: "bank transfer fraud",
    FraudType.CARD_FRAUD: "card fraud",
    FraudType.INTERNET_BANKING: "net banking fraud",
    FraudType.PHISHING: "phishing",
    FraudType.OTP_SCAM: "OTP scam",
    FraudType.KYC_SCAM: "KYC scam",
    FraudType.INVESTMENT_SCAM: "investment scam",
    FraudType.LOAN_SCAM: "loan scam",
    FraudType.JOB_SCAM: "job scam",
    FraudType.SHOPPING_FRAUD: "online shopping fraud",
    FraudType.SOCIAL_MEDIA_FRAUD: "social media fraud",
    FraudType.IMPERSONATION: "impersonation",
    FraudType.REMOTE_ACCESS: "remote access fraud",
    FraudType.DIGITAL_ARREST: "digital arrest scam",
    FraudType.SEXTORTION: "sextortion",
    FraudType.WALLET_FRAUD: "wallet fraud",
    FraudType.OTHER: "cyber fraud",
    FraudType.UNKNOWN: "cyber fraud",
}

_METHOD_HI = {
    "upi": "UPI",
    "card": "card",
    "bank transfer": "bank transfer",
    "bank account": "bank account",
    "net banking": "net banking",
}


def category_label(grievance: Grievance, language: str = "hi") -> str:
    return _CATEGORY_HI.get(grievance.incident.fraud_category, "cyber fraud")


def spoken_amount(grievance: Grievance, language: str = "hi") -> str:
    """Amount phrase, or "" when no amount is known. Never invents a total."""
    fl = grievance.financial_loss
    legs = fl.debit_legs or []
    count = int(fl.transaction_count or 1)
    per = fl.amount_per_transaction
    amount = fl.amount

    if amount is None and fl.amount_min is not None and fl.amount_max is not None:
        if language.startswith("en"):
            return f"roughly ₹{fl.amount_min:,.0f} to ₹{fl.amount_max:,.0f}"
        return f"lagbhag ₹{fl.amount_min:,.0f} se ₹{fl.amount_max:,.0f}"
    if len(legs) >= 2 and amount is not None:
        from app.agent.finance import _format_leg_hi

        joined = " aur ".join(_format_leg_hi(float(l["amount"]), int(l["count"])) for l in legs)
        return f"{joined} (total ₹{amount:,.0f})"
    if amount is not None and count >= 2 and per is not None:
        approx = "" if not fl.approximate else ("about " if language.startswith("en") else "lagbhag ")
        times = "do baar" if count == 2 else f"{count} baar"
        if language.startswith("en"):
            return f"{approx}₹{per:,.0f} {count} times (total ₹{amount:,.0f})"
        return f"{approx}₹{per:,.0f} {times} (total ₹{amount:,.0f})"
    if amount is not None:
        approx = "" if not fl.approximate else ("about " if language.startswith("en") else "lagbhag ")
        return f"{approx}₹{amount:,.0f}"
    return ""


def _method_phrase(grievance: Grievance, language: str) -> str:
    method = (grievance.transaction.method or "").strip()
    if not method:
        return ""
    label = _METHOD_HI.get(method.lower(), method)
    return f"via {label}" if language.startswith("en") else f"{label} ke through"


def natural_summary(grievance: Grievance, language: str = "hi", today: date | None = None) -> str:
    """Conversational read-back of what was understood. Mentions known facts only."""
    g = grievance
    en = language.startswith("en")
    amount = spoken_amount(g, language)
    method = _method_phrase(g, language)
    when = spoken_date(g.incident.date, today, language)
    noticed = spoken_date(g.incident.discovered_date, today, language)
    where = g.transaction.bank or g.transaction.payment_platform

    clause_bits: list[str] = []
    if amount:
        clause_bits.append(amount)
    if method:
        clause_bits.append(method)
    if where:
        clause_bits.append(f"from {where}" if en else f"{where} se")
    if when:
        clause_bits.append(f"on {when}" if en else f"{when}")

    if en:
        parts: list[str] = []
        if clause_bits:
            parts.append("So far I have understood that " + " ".join(clause_bits) + " was lost.")
        else:
            parts.append(f"So far I have understood this is a {category_label(g, language)} report.")
        if noticed:
            parts.append(f"You came to know about it {noticed}.")
        parts.append("If anything there is wrong, please tell me; otherwise I will record it.")
        return " ".join(parts)

    parts = []
    if clause_bits:
        parts.append("Ab tak maine ye samjha hai ki " + " ".join(clause_bits) + " gaye.")
    else:
        parts.append(f"Ab tak maine ye samjha hai ki ye {category_label(g, language)} ka mamla hai.")
    if noticed:
        parts.append(f"Aapko iski jankari {noticed} hui.")
    parts.append("Agar isme koi galti ho to bata dijiye, warna main ise darj kar deta hoon.")
    return " ".join(parts)


def build_case_description(grievance: Grievance) -> str:
    """Structured English description for the filed record. Facts only, no nulls."""
    g = grievance
    bits: list[str] = [f"Reported {category_label(g)}."]

    if g.financial_loss.occurred is False:
        bits.append("No money was lost; the victim reports an attempt only.")
    else:
        amount = spoken_amount(g, "en")
        if amount:
            method = (g.transaction.method or "").strip()
            tail = f" via {method}" if method else ""
            bits.append(f"{amount} was debited{tail}.")
        elif g.financial_loss.occurred is True:
            bits.append("Money was lost; the amount was not established during the call.")

    if g.transaction.bank:
        bits.append(f"Bank/app: {g.transaction.bank}.")
    elif g.transaction.payment_platform:
        bits.append(f"Platform: {g.transaction.payment_platform}.")
    if g.incident.date:
        bits.append(f"Incident date: {g.incident.date}.")
    if g.incident.time:
        bits.append(f"Time: {g.incident.time}.")
    if g.incident.discovered_date:
        bits.append(f"Noticed/reported by the victim on: {g.incident.discovered_date}.")
    if g.incident.how_contacted:
        bits.append(f"Contacted via: {g.incident.how_contacted}.")
    if g.suspect.claimed_organization:
        bits.append(f"Suspect claimed to represent: {g.suspect.claimed_organization}.")
    if g.incident.affected_person:
        bits.append(f"Account holder: victim's {g.incident.affected_person}.")
    if g.transaction.utr or g.transaction.transaction_id:
        bits.append("A transaction reference was provided by the victim.")
    return " ".join(bits)


def append_victim_statement(existing: str | None, incoming: str, limit: int = 1200) -> str:
    """Accumulate the caller's own words without repeating what they already said."""
    incoming = (incoming or "").strip()
    if not incoming:
        return (existing or "").strip()
    current = (existing or "").strip()
    if not current:
        return incoming[:limit]
    if incoming in current:
        return current
    # Drop an earlier fragment that the new utterance already contains.
    if current in incoming:
        return incoming[:limit]
    joined = f"{current} {incoming}".strip()
    return joined[:limit]
