"""Spoken confirmation summary. Completion requires victim confirmation."""

from __future__ import annotations

import re

from app.agent.schema import Grievance
from app.agent.question_engine import is_grievance_complete

CONFIRM_RE = re.compile(
    r"(haan|han|yes|yeah|yep|sahi|theek|correct|confirm|okay|\bok\b|bilkul|\bji\b|"
    r"हाँ|हां|जी|सही|बिल्कुल|ठीक|एकदम|"
    r"sahi\s*hai|theek\s*hai|haan\s*hai|haaji)",
    re.I,
)
_BARE_HAI = re.compile(r"^\s*(hai|है)\s*[.!।]?\s*$", re.I)
DENY_RE = re.compile(
    r"(nahi|galat|wrong|not correct|\bno\b|नहीं|गलत|change karo|change करो)",
    re.I,
)


def is_affirmative(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    if DENY_RE.search(t) and not CONFIRM_RE.search(t) and not _BARE_HAI.match(t):
        return False
    if _BARE_HAI.match(t):
        return True
    return bool(CONFIRM_RE.search(t))


def is_denial(text: str) -> bool:
    return bool(DENY_RE.search(text)) and not is_affirmative(text)


def is_correction_request(text: str) -> bool:
    """Denial of the confirmation summary — not 'phone nahi hai'."""
    if is_affirmative(text) and not re.search(r"(गलत|galat|wrong)", text, re.I):
        return False
    return bool(re.search(r"(galat hai|wrong|not correct|सही नहीं|गलत है|\bchange\b)", text, re.I))


def spoken_summary(grievance: Grievance) -> str:
    g = grievance
    amount = g.financial_loss.amount
    count = int(g.financial_loss.transaction_count or 1)
    per = g.financial_loss.amount_per_transaction
    legs = g.financial_loss.debit_legs or []
    if amount is None and g.financial_loss.amount_min is not None:
        amt = f"lagbhag {g.financial_loss.amount_min:,.0f} se {g.financial_loss.amount_max:,.0f} rupaye"
    elif len(legs) >= 2 and amount is not None:
        from app.agent.finance import _format_leg_hi

        joined = " aur ".join(_format_leg_hi(float(l["amount"]), int(l["count"])) for l in legs)
        amt = f"{joined} (total ₹{amount:,.0f})"
    elif amount is not None and count >= 2 and per is not None:
        approx = "lagbhag " if g.financial_loss.approximate else ""
        amt = f"{approx}₹{per:,.0f} do baar (total ₹{amount:,.0f})" if count == 2 else (
            f"{approx}₹{per:,.0f}, {count} baar (total ₹{amount:,.0f})"
        )
    elif amount is not None:
        approx = "lagbhag " if g.financial_loss.approximate else ""
        amt = f"{approx}₹{amount:,.0f}"
    else:
        amt = "amount specified nahi"
    bank = g.transaction.bank or g.transaction.payment_platform or "bank/app specified nahi"
    method = g.transaction.method or "method specified nahi"
    when = " ".join(x for x in (g.incident.date, g.incident.time) if x) or "samay specified nahi"
    cat = g.incident.fraud_category.value.replace("_", " ").title()
    if not g.language.startswith("en"):
        return (
        f"Main aapki jankari ek baar sankshep mein confirm kar leta hoon. Ye {cat} ki grievance hai. "
        f"{bank} se {method} ke through {amt} ka mamla hai, jo {when} hua. "
        f"Kya ye sahi hai?"
        )
    return (
        f"Let me confirm. This is a {cat} report involving {amt} via {method} "
        f"at {bank}, around {when}. Is that correct?"
    )


def officer_summary(grievance: Grievance) -> str:
    g = grievance
    amount = g.financial_loss.amount
    amt = f"approximately ₹{amount:,.0f}" if amount is not None else "an unspecified amount"
    bits = [
        f"Victim reports {g.incident.fraud_category.value.replace('_', ' ').lower()} involving {amt}.",
    ]
    if g.transaction.bank:
        bits.append(f"Bank/app: {g.transaction.bank}.")
    if g.transaction.method:
        bits.append(f"Method: {g.transaction.method}.")
    if g.incident.date or g.incident.time:
        bits.append(f"When: {g.incident.date or ''} {g.incident.time or ''}".strip() + ".")
    if g.incident.description:
        bits.append("Victim narrative recorded.")
    if g.transaction.utr or g.transaction.transaction_id:
        bits.append("Transaction reference was provided.")
    else:
        bits.append("Transaction reference details were not available during the call.")
    bits.append("This is a preliminary AI summary, not an official finding. Recovery is not confirmed.")
    return " ".join(bits)


def can_finalize(grievance: Grievance) -> bool:
    return bool(grievance.confirmed and is_grievance_complete(grievance))
