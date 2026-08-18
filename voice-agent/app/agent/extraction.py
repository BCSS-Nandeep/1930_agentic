"""Multi-field extraction from a single victim utterance. Heuristic always; LLM optional."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.agent.schema import FraudType
from app.config import get_settings
from app.llm.client import complete_json
from app.llm.prompts import EXTRACTION_SYSTEM

HINDI_ONES = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "panch": 5,
    "chhe": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11,
    "barah": 12, "terah": 13, "chaudah": 14, "pandrah": 15, "solah": 16,
    "satrah": 17, "atharah": 18, "unnees": 19, "bees": 20, "tees": 30,
    "chaalis": 40, "chalis": 40, "pachaas": 50, "pachas": 50, "saath": 60,
    "sattar": 70, "assi": 80, "nabbe": 90, "sau": 100,
}
DEV_ONES = {
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5,
    "पचास": 50, "चालीस": 40, "पच्चीस": 25, "दस": 10, "बीस": 20,
}

UPI_HINTS = ("upi", "gpay", "google pay", "phonepe", "phone pe", "paytm", "bhim", "ybl", "@oksbi", "@apl")
CARD_HINTS = ("debit card", "credit card", "atm card", "card", "debit", "credit", "cvv", "swipe")
PHISH_HINTS = ("phishing", "link", "website", "sms mein link", "whatsapp link", "email")
KYC_HINTS = ("kyc", "केवाईसी", "kyc update", "account freeze kyc")
INVEST_HINTS = ("investment", "trading", "crypto", "forex", "profit", "telegram", "tips")
JOB_HINTS = ("job", "naukri", "registration fee", "work from home")
SHOP_HINTS = ("order", "product", "shopping", "amazon", "flipkart", "delivery nahi")
ARREST_HINTS = ("digital arrest", "video call", "cbi", "ed", "customs", "police officer banke")
REMOTE_HINTS = ("anydesk", "teamviewer", "remote access", "screen share", "ultraviewer")
SEXTORT_HINTS = ("sextortion", "video leak", "morphed", "blackmail")
LOAN_HINTS = ("loan app", "loan", "udhaar")
IMPERSON_HINTS = ("bank ke naam", "rbi", "officer banke", "impersonat")
WALLET_HINTS = ("wallet", "paytm wallet", "amazon pay")
IBANK_HINTS = ("net banking", "internet banking", "netbanking")
BANK_XFER = ("neft", "imps", "rtgs", "bank transfer", "account transfer")

BANKS = (
    "sbi", "hdfc", "icici", "axis", "kotak", "pnb", "canara", "union bank",
    "bob", "bank of baroda", "yes bank", "idbi", "indian bank", "boi",
)

PLATFORMS = {
    "google pay": "Google Pay",
    "gpay": "Google Pay",
    "phonepe": "PhonePe",
    "phone pe": "PhonePe",
    "paytm": "Paytm",
    "bhim": "BHIM",
}

AMOUNT_RE = re.compile(
    r"(?:rs\.?|inr|₹|rupees?|rupaye|रुपये)\s*([0-9]{1,3}(?:,[0-9]{2,3})+|[0-9]{3,})|"
    r"([0-9]{1,3}(?:,[0-9]{2,3})+|[0-9]{4,})\s*(?:rs\.?|inr|rupees?|rupaye|रुपये)?",
    re.I,
)
RANGE_RE = re.compile(
    r"([0-9]{2,6})\s*(?:ya|or|से|to|-)\s*([0-9]{2,6})\s*(hazaar|hazar|thousand|हजार)",
    re.I,
)
DIGIT_HAZAAR_RE = re.compile(r"\b([0-9]{1,3})\s*(hazaar|hazar|thousand|हजार)\b", re.I)
HAZAAR_RE = re.compile(
    r"(pachaas|pachas|pachis|pachees|bees|das|chalis|chaalis|saath|ek|do|teen|char|paanch|"
    r"पचास|पच्चीस|चालीस|बीस|दस)\s*(hazaar|hazar|thousand|हजार)",
    re.I,
)
UTR_RE = re.compile(r"\b(?:utr|txn|transaction(?:\s*id)?|ref(?:erence)?)[:\s#-]*([A-Za-z0-9]{8,22})\b", re.I)
UPI_ID_RE = re.compile(r"\b[\w.\-]{2,32}@[a-z]{2,20}\b", re.I)
PHONE_RE = re.compile(r"\b(?:\+91[-\s]?)?[6-9]\d{9}\b")
URL_RE = re.compile(r"https?://[^\s]+|www\.[^\s]+", re.I)

UNKNOWN_RE = re.compile(
    r"\b(nahi pata|nahi hai|don't know|do not know|unknown|no idea|not sure|yaad nahi)\b",
    re.I,
)
NO_LOSS_RE = re.compile(
    r"\b(paise nahi|nahi bheje|no money|not transferred|attempt|koshish|nahi diye)\b",
    re.I,
)

WORD_AMOUNT = {
    "pachaas hazaar": 50000, "pachas hazaar": 50000, "fifty thousand": 50000,
    "पचास हजार": 50000, "pachis hazaar": 25000, "pachees hazaar": 25000,
    "पच्चीस हजार": 25000, "twenty five thousand": 25000, "das hazaar": 10000,
    "ten thousand": 10000, "ek lakh": 100000, "one lakh": 100000, "1 lakh": 100000,
    "bees hazaar": 20000, "chaalis hazaar": 40000, "chalis hazaar": 40000,
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip())


def classify_fraud(text: str) -> FraudType:
    t = text.lower()
    scores: dict[FraudType, int] = {ft: 0 for ft in FraudType if ft not in {FraudType.UNKNOWN}}
    pairs = [
        (FraudType.UPI_FRAUD, UPI_HINTS),
        (FraudType.CARD_FRAUD, CARD_HINTS),
        (FraudType.PHISHING, PHISH_HINTS),
        (FraudType.KYC_SCAM, KYC_HINTS),
        (FraudType.INVESTMENT_SCAM, INVEST_HINTS),
        (FraudType.JOB_SCAM, JOB_HINTS),
        (FraudType.SHOPPING_FRAUD, SHOP_HINTS),
        (FraudType.DIGITAL_ARREST, ARREST_HINTS),
        (FraudType.REMOTE_ACCESS, REMOTE_HINTS),
        (FraudType.SEXTORTION, SEXTORT_HINTS),
        (FraudType.LOAN_SCAM, LOAN_HINTS),
        (FraudType.IMPERSONATION, IMPERSON_HINTS),
        (FraudType.WALLET_FRAUD, WALLET_HINTS),
        (FraudType.INTERNET_BANKING, IBANK_HINTS),
        (FraudType.BANK_TRANSFER, BANK_XFER),
        (FraudType.OTP_SCAM, ("otp scam", "otp manga", "otp maanga")),
        (FraudType.SOCIAL_MEDIA_FRAUD, ("facebook", "instagram", "whatsapp fraud", "social media")),
    ]
    for ft, hints in pairs:
        scores[ft] = sum(1 for h in hints if h in t)
    if "transfer" in t or "transaction" in t or "chale gaye" in t or "nikal" in t:
        if scores[FraudType.UPI_FRAUD] or any(h in t for h in UPI_HINTS):
            scores[FraudType.UPI_FRAUD] += 1
        elif scores[FraudType.BANK_TRANSFER]:
            scores[FraudType.BANK_TRANSFER] += 1
        else:
            scores[FraudType.UPI_FRAUD] += 1
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        if any(w in t for w in ("fraud", "scam", "dhokha", "thug", "online")):
            return FraudType.OTHER
        return FraudType.UNKNOWN
    return best


def _parse_amount(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    lowered = text.lower()
    m = RANGE_RE.search(text)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        unit = 1000
        out["amount_min"] = min(a, b) * unit
        out["amount_max"] = max(a, b) * unit
        out["amount"] = (out["amount_min"] + out["amount_max"]) / 2
        out["approximate"] = True
        return out
    for phrase, val in WORD_AMOUNT.items():
        if phrase in lowered or phrase in text:
            out["amount"] = float(val)
            out["approximate"] = "aas paas" in lowered or "around" in lowered or "lagbhag" in lowered or "करीब" in text
            return out
    hm = HAZAAR_RE.search(lowered)
    if hm:
        word = hm.group(1)
        n = HINDI_ONES.get(word, DEV_ONES.get(word, None))
        if n:
            out["amount"] = float(n * 1000)
            out["approximate"] = "aas paas" in lowered or "around" in lowered or "lagbhag" in lowered
            return out
    dh = DIGIT_HAZAAR_RE.search(lowered)
    if dh:
        out["amount"] = float(dh.group(1)) * 1000
        out["approximate"] = "aas paas" in lowered or "around" in lowered or "lagbhag" in lowered or "करीब" in text
        return out
    am = AMOUNT_RE.search(text) or AMOUNT_RE.search(text.replace(",", ""))
    if am:
        raw = next(g for g in am.groups() if g)
        try:
            val = float(raw.replace(",", ""))
            if 100 <= val <= 100_000_000:
                out["amount"] = val
                out["approximate"] = "aas paas" in lowered or "around" in lowered or "lagbhag" in lowered
        except ValueError:
            pass
    return out


def _parse_when(text: str, call_started_at: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    lowered = text.lower()
    try:
        started = datetime.fromisoformat(call_started_at.replace("Z", "+00:00"))
    except ValueError:
        started = datetime.now(timezone.utc)
    today = started.date()
    if any(w in lowered for w in ("aaj subah", "this morning", "aaj morning")):
        out["date"] = today.isoformat()
        out["time"] = "morning approximately"
        out["time_approximate"] = True
    elif any(w in lowered for w in ("aaj shaam", "this evening")):
        out["date"] = today.isoformat()
        out["time"] = "evening approximately"
        out["time_approximate"] = True
    elif any(w in lowered for w in ("kal raat", "last night", "kal raat ko")):
        out["date"] = (today - timedelta(days=1)).isoformat()
        out["time"] = "night approximately"
        out["time_approximate"] = True
        out["date_approximate"] = False
    elif any(w in lowered for w in ("yesterday", "kal ", "kal,", " kal")) or lowered.strip() in {"kal", "yesterday"}:
        out["date"] = (today - timedelta(days=1)).isoformat()
    elif any(w in lowered for w in ("aaj", "today", "just now", "abhi", "aaj hi")):
        out["date"] = today.isoformat()
        if any(w in lowered for w in ("just now", "abhi", "abhi abhi")):
            out["time"] = "recent / just now"
            out["time_approximate"] = True
    elif any(w in lowered for w in ("pichle hafte", "last week", "hafte")):
        out["date"] = f"approximately {(today - timedelta(days=7)).isoformat()} (last week)"
        out["date_approximate"] = True
    elif any(w in lowered for w in ("do din pehle", "two days ago")):
        out["date"] = (today - timedelta(days=2)).isoformat()
        out["date_approximate"] = True

    time_m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(baje|pm|am|o'clock|बजे)", lowered)
    if time_m:
        hh = int(time_m.group(1))
        mm = time_m.group(2) or "00"
        if hh <= 12 and ("raat" in lowered or "night" in lowered or "pm" in lowered):
            if hh < 12:
                hh += 12
        if 0 <= hh <= 23:
            out["time"] = f"{hh:02d}:{mm} approximately"
            out["time_approximate"] = True
    elif ("दस" in text or "das baje" in lowered) and ("बजे" in text or "baje" in lowered):
        out["time"] = "22:00 approximately" if "raat" in lowered or "night" in lowered else "10:00 approximately"
        out["time_approximate"] = True
    return out


def heuristic_extract(text: str, call_started_at: str) -> dict[str, Any]:
    t = _norm(text)
    lowered = t.lower()
    patch: dict[str, Any] = {}

    fraud = classify_fraud(t)
    if fraud != FraudType.UNKNOWN:
        patch["incident.fraud_category"] = fraud

    amt = _parse_amount(t)
    if "amount" in amt:
        patch["financial_loss.amount"] = amt["amount"]
        patch["financial_loss.occurred"] = True
        patch["financial_loss.approximate"] = bool(amt.get("approximate"))
        patch["financial_loss.currency"] = "INR"
    if "amount_min" in amt:
        patch["financial_loss.amount_min"] = amt["amount_min"]
        patch["financial_loss.amount_max"] = amt["amount_max"]
        patch["financial_loss.occurred"] = True
        patch["financial_loss.approximate"] = True
    if NO_LOSS_RE.search(t) and "amount" not in amt:
        patch["financial_loss.occurred"] = False

    when = _parse_when(t, call_started_at)
    if "date" in when:
        patch["incident.date"] = when["date"]
        patch["incident.date_approximate"] = when.get("date_approximate", False)
    if "time" in when:
        patch["incident.time"] = when["time"]
        patch["incident.time_approximate"] = when.get("time_approximate", False)

    for b in BANKS:
        if b in lowered:
            patch["transaction.bank"] = b.upper() if len(b) <= 5 else b.title()
            if b == "sbi":
                patch["transaction.bank"] = "SBI"
            break

    for key, label in PLATFORMS.items():
        if key in lowered:
            patch["transaction.payment_platform"] = label
            patch["transaction.method"] = "UPI"
            if fraud == FraudType.UNKNOWN:
                patch["incident.fraud_category"] = FraudType.UPI_FRAUD
            break

    if any(h in lowered for h in UPI_HINTS) or "upi" in lowered:
        patch["transaction.method"] = "UPI"
        if "incident.fraud_category" not in patch:
            patch["incident.fraud_category"] = FraudType.UPI_FRAUD

    utr = UTR_RE.search(t)
    if utr:
        patch["transaction.utr"] = utr.group(1)
        patch["transaction.transaction_id"] = utr.group(1)
    elif UNKNOWN_RE.search(t) and any(w in lowered for w in ("utr", "transaction id", "txn")):
        patch["transaction.utr_unknown"] = True

    upi = UPI_ID_RE.search(t)
    if upi:
        patch["transaction.upi_id"] = upi.group(0)

    phones = PHONE_RE.findall(t)
    if phones:
        patch["suspect.phone"] = phones[0]

    urls = URL_RE.findall(t)
    if urls:
        patch["suspect.website"] = urls[0]
        patch.setdefault("evidence.urls", urls)

    if any(w in lowered for w in ("sms", "whatsapp", "call aaya", "phone aaya", "email", "telegram", "video call")):
        if "sms" in lowered:
            patch["incident.how_contacted"] = "SMS"
        elif "whatsapp" in lowered:
            patch["incident.how_contacted"] = "WhatsApp"
        elif "telegram" in lowered:
            patch["incident.how_contacted"] = "Telegram"
        elif "video call" in lowered:
            patch["incident.how_contacted"] = "video call"
        elif "email" in lowered:
            patch["incident.how_contacted"] = "email"
        elif "call" in lowered or "phone" in lowered:
            patch["incident.how_contacted"] = "phone call"

    if len(t) > 12:
        patch["incident.description"] = t

    return patch


async def llm_extract(text: str, current: dict[str, Any], call_started_at: str) -> dict[str, Any]:
    if not get_settings().llm_configured:
        return {}
    payload = {
        "transcript": text,
        "call_started_at": call_started_at,
        "current_known": current,
        "instruction": (
            "Extract only facts stated by the victim. Use null if unknown. "
            "Never invent UTR, amounts, names. Relative dates vs call_started_at. "
            "Return JSON with dotted keys like financial_loss.amount."
        ),
    }
    data = await complete_json(EXTRACTION_SYSTEM, json.dumps(payload, ensure_ascii=False))
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if v is not None and v != ""}


async def extract_grievance_information(
    transcript: str,
    current_public: dict[str, Any],
    call_started_at: str,
) -> dict[str, Any]:
    heuristic = heuristic_extract(transcript, call_started_at)
    llm = await llm_extract(transcript, current_public, call_started_at)
    merged = dict(heuristic)
    for k, v in llm.items():
        if v in (None, "", [], {}):
            continue
        merged[k] = v
    return merged
