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
    """Natural read-back of what was collected. Unknown facts are left unsaid."""
    from app.agent.case_summary import natural_summary
    from app.agent.timeref import local_today

    return natural_summary(
        grievance,
        grievance.language,
        today=local_today(grievance.call_started_at),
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
    if g.incident.discovered_date:
        bits.append(f"Victim noticed it on: {g.incident.discovered_date}.")
    if g.incident.victim_statement or g.incident.description:
        bits.append("Victim narrative recorded.")
    if g.transaction.utr or g.transaction.transaction_id:
        bits.append("Transaction reference was provided.")
    else:
        bits.append("Transaction reference details were not available during the call.")
    bits.append("This is a preliminary AI summary, not an official finding. Recovery is not confirmed.")
    return " ".join(bits)


def can_finalize(grievance: Grievance) -> bool:
    return bool(grievance.confirmed and is_grievance_complete(grievance))
