from __future__ import annotations

import re

from app.models.orm import FraudType

UPI_HINTS = ("upi", "gpay", "google pay", "phonepe", "paytm", "bhim", "vpa", "@oksbi", "@ybl", "@apl", "@paytm")
CARD_HINTS = ("debit card", "credit card", "atm card", "card cloned", "pos", "cvv", "swipe")
PHISH_HINTS = ("phishing", "link", "website", "otp page", "fake sms", "whatsapp link", "email")
INVEST_HINTS = ("investment", "trading app", "crypto", "forex", "profit", "scheme", "tips")


def classify_fraud(text: str) -> dict:
    lowered = text.lower()
    scores = {
        FraudType.UPI_FRAUD: sum(1 for h in UPI_HINTS if h in lowered),
        FraudType.CARD_FRAUD: sum(1 for h in CARD_HINTS if h in lowered),
        FraudType.PHISHING: sum(1 for h in PHISH_HINTS if h in lowered),
        FraudType.INVESTMENT_SCAM: sum(1 for h in INVEST_HINTS if h in lowered),
    }
    if "transfer" in lowered or "transaction" in lowered or "ayyindi" in lowered or "ट्रांजैक्शन" in text:
        scores[FraudType.UPI_FRAUD] += 1
    if "నుండి" in text or "అకౌంట్" in text:
        scores[FraudType.UPI_FRAUD] += 1
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        return {"fraud_type": FraudType.OTHER.value, "confidence": 0.4, "scores": {k.value: v for k, v in scores.items()}}
    conf = min(0.55 + scores[best] * 0.12, 0.94)
    return {"fraud_type": best.value, "confidence": conf, "scores": {k.value: v for k, v in scores.items()}}


AMOUNT_RE = re.compile(
    r"(?:rs\.?|inr|₹|rupees?|rupayalu)\s*([0-9]{1,3}(?:,[0-9]{2,3})+|[0-9]{3,})|"
    r"([0-9]{1,3}(?:,[0-9]{2,3})+|[0-9]{4,})(?:\s*(?:rs\.?|inr|rupees?|rupayalu))?",
    re.I,
)
UTR_RE = re.compile(r"\b(?:utr|txn|transaction(?:\s*id)?|ref(?:erence)?)[:\s#-]*([A-Za-z0-9]{8,22})\b", re.I)
UPI_RE = re.compile(r"\b[\w.\-]{2,32}@[a-z]{2,20}\b", re.I)
PHONE_RE = re.compile(r"\b(?:\+91[-\s]?)?[6-9]\d{9}\b")
URL_RE = re.compile(r"https?://[^\s]+|www\.[^\s]+", re.I)

WORDS_TO_NUM = {
    "fifty thousand": 50000,
    "yabhai vela": 50000,
    "యాభై వేల": 50000,
    "पचास हजार": 50000,
    "ten thousand": 10000,
    "one lakh": 100000,
    "1 lakh": 100000,
}


def extract_entities(text: str) -> dict:
    entities: dict = {}
    lowered = text.lower()
    for phrase, value in WORDS_TO_NUM.items():
        if phrase in lowered or phrase in text:
            entities["amount"] = float(value)
            break
    if "amount" not in entities:
        compact = text.replace(",", "")
        m = AMOUNT_RE.search(text) or AMOUNT_RE.search(compact)
        if m:
            raw = next(g for g in m.groups() if g)
            try:
                val = float(raw.replace(",", ""))
                if 100 <= val <= 100_000_000:
                    entities["amount"] = val
            except ValueError:
                pass
    utr = UTR_RE.search(text)
    if utr:
        entities["utr"] = utr.group(1)
        entities["transaction_id"] = utr.group(1)
    upi = UPI_RE.search(text)
    if upi:
        entities["upi_id"] = upi.group(0)
    phones = PHONE_RE.findall(text)
    if phones:
        entities["suspect_phone"] = phones[0]
    urls = URL_RE.findall(text)
    if urls:
        entities["website"] = urls[0]
    banks = ("sbi", "hdfc", "icici", "axis", "kotak", "union bank", "canara", "pnb", "bob", "yes bank")
    for b in banks:
        if b in lowered:
            entities["bank"] = b.upper()
            break
    if any(w in lowered for w in ("today", "ee roju", "aaj", "just now", "minutes ago", "ippiude")):
        entities["transaction_time"] = "today / recent"
    if any(w in lowered for w in ("yesterday", "ninna", "kal")):
        entities["transaction_time"] = "yesterday"
    return entities
