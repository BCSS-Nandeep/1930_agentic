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

UPI_HINTS = (
    "upi", "gpay", "google pay", "phonepe", "phone pe", "paytm", "bhim", "ybl", "@oksbi", "@apl",
    "यूपीआई", "यूपी आई", "यू पी आई", "फोनपे", "फोन पे", "गूगल पे", "पेटीएम",
)
CARD_HINTS = ("debit card", "credit card", "atm card", "card", "debit", "credit", "cvv", "swipe", "कार्ड", "डेबिट")
PHISH_HINTS = ("phishing", "otp link", "kyc link", "fake website", "phishing link")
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
BANK_XFER = (
    "neft", "imps", "rtgs", "bank transfer", "account transfer",
    "बैंक ट्रांसफर", "बैंक ट्रान्सफर",
)

BANKS = (
    "sbi", "hdfc", "icici", "axis", "kotak", "pnb", "canara", "union bank",
    "bob", "bank of baroda", "yes bank", "idbi", "indian bank", "boi",
)
HINDI_BANKS = {
    "एसबीआई": "SBI",
    "एस बी आई": "SBI",
    "स्टेट बैंक": "SBI",
    "एचडीएफसी": "HDFC",
    "आईसीआईसीआई": "ICICI",
}

PLATFORMS = {
    "google pay": "Google Pay",
    "gpay": "Google Pay",
    "गूगल पे": "Google Pay",
    "phonepe": "PhonePe",
    "phone pe": "PhonePe",
    "फोनपे": "PhonePe",
    "फोन पे": "PhonePe",
    "paytm": "Paytm",
    "पेटीएम": "Paytm",
    "bhim": "BHIM",
}

GREETING_RE = re.compile(
    r"^(good\s*(morning|evening|afternoon|night)|गुड\s*मॉर्निंग|गुड\s*इवनिंग|"
    r"hello|hi+|hey+|namaste|namaskar|नमस्ते|नमस्कार|ok+|okay|जी+|हां|हाँ)\s*[.!?।]*$",
    re.I,
)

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
    r"(nahi pata|nahi hai|don't know|do not know|unknown|no idea|not sure|yaad nahi|नहीं पता|याद नहीं)",
    re.I,
)
NO_LOSS_RE = re.compile(
    r"(paise nahi|nahi bheje|no money|not transferred|sirf koshish|only attempt|nahi diye|पैसे नहीं|नहीं भेजे)",
    re.I,
)
LOSS_RE = re.compile(
    r"(chale gaye|chal gaye|paise gaye|paisa gaya|nikal gaye|debit ho|unauthorized|"
    r"cut ho gaye|cut ho gaya|cut hua|kat hua|kat gaye|kat gaya|"
    r"transfer ho gaye|loss hua|fraud ho gaya|पैसे चले|पैसे गए|पैसे निकल|"
    r"रकम गई|रकम गयी|रकम कट|पैसा गया|पैसा गयी|पैसा गई|पैसे कट|पैसा कट|"
    r"गायब हुआ|गायब हो|कट गए|कट गया|कट गया|कट हुआ|कट हुई|कट हुए|कटे|"
    r"चला गया|चला गई|चल गई|चल गया|निकल गया|निकल गई|निकल गए)",
    re.I,
)

WORD_AMOUNT = {
    "pachaas hazaar": 50000, "pachas hazaar": 50000, "fifty thousand": 50000,
    "पचास हजार": 50000, "pachis hazaar": 25000, "pachees hazaar": 25000,
    "पच्चीस हजार": 25000, "twenty five thousand": 25000, "das hazaar": 10000,
    "ten thousand": 10000, "ek lakh": 100000, "one lakh": 100000, "1 lakh": 100000,
    "bees hazaar": 20000, "chaalis hazaar": 40000, "chalis hazaar": 40000,
    "पैंतालीस हजार": 45000, "paintalis hazaar": 45000, "pentalis hazaar": 45000,
    "पच्चीस हजार": 25000, "twenty five thousand": 25000, "das hazaar": 10000,
    "ten thousand": 10000, "ek lakh": 100000, "one lakh": 100000, "1 lakh": 100000,
    "bees hazaar": 20000, "chaalis hazaar": 40000, "chalis hazaar": 40000,
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip())


def is_greeting(text: str) -> bool:
    return bool(GREETING_RE.match(_norm(text)))


def parse_method(text: str) -> str | None:
    t = text.lower()
    if any(h in t or h in text for h in UPI_HINTS) or "upi" in t:
        return "UPI"
    if any(h in t or h in text for h in BANK_XFER):
        return "bank transfer"
    if any(h in t or h in text for h in CARD_HINTS):
        return "card"
    if any(h in t for h in IBANK_HINTS):
        return "net banking"
    return None


def parse_name(text: str) -> str | None:
    m = re.search(
        r"(?:mera|mere|मेरा|मेरे)\s+नाम\s+(.+?)(?:\s+है|\s+hai)?\s*$",
        text.strip(),
        re.I,
    )
    if not m:
        m = re.search(r"(?:mera|mere)\s+naam\s+(.+?)(?:\s+hai)?\s*$", text.strip(), re.I)
    if not m:
        return None
    name = re.sub(r"\s*(hai|है)\s*$", "", m.group(1).strip(), flags=re.I)
    name = name.strip(" .।")
    if 1 < len(name) < 40 and not re.search(r"\d{4,}", name):
        return name.title() if name.isascii() else name
    return None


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
    if "transfer" in t or "transaction" in t or "chale gaye" in t or "nikal" in t or "पैसे चले" in t:
        if scores[FraudType.UPI_FRAUD] or any(h in t for h in UPI_HINTS):
            scores[FraudType.UPI_FRAUD] += 1
        elif scores[FraudType.BANK_TRANSFER]:
            scores[FraudType.BANK_TRANSFER] += 1
        # Do not default unknown money-loss stories to UPI.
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
    elif any(w in lowered or w in text for w in ("aaj", "today", "just now", "abhi", "aaj hi", "आज", "आज ही", "आज सुबह")):
        out["date"] = today.isoformat()
        if any(w in lowered or w in text for w in ("just now", "abhi", "abhi abhi", "गायब")):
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
    elif LOSS_RE.search(t) and "financial_loss.occurred" not in patch:
        patch["financial_loss.occurred"] = True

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
    for hi, label in HINDI_BANKS.items():
        if hi in t:
            patch["transaction.bank"] = label
            break

    method = parse_method(t)
    if method:
        patch["transaction.method"] = method
        if method == "UPI" and "incident.fraud_category" not in patch:
            patch["incident.fraud_category"] = FraudType.UPI_FRAUD
        if method == "bank transfer" and "incident.fraud_category" not in patch:
            patch["incident.fraud_category"] = FraudType.BANK_TRANSFER
        if method == "card" and "incident.fraud_category" not in patch:
            patch["incident.fraud_category"] = FraudType.CARD_FRAUD

    for key, label in PLATFORMS.items():
        if key in lowered:
            patch["transaction.payment_platform"] = label
            patch["transaction.method"] = "UPI"
            if fraud == FraudType.UNKNOWN:
                patch["incident.fraud_category"] = FraudType.UPI_FRAUD
            break

    if any(h in lowered or h in t for h in UPI_HINTS) or "upi" in lowered:
        patch["transaction.method"] = "UPI"
        if "incident.fraud_category" not in patch:
            patch["incident.fraud_category"] = FraudType.UPI_FRAUD

    utr = UTR_RE.search(t)
    if utr:
        patch["transaction.utr"] = utr.group(1)
        patch["transaction.transaction_id"] = utr.group(1)
    elif UNKNOWN_RE.search(t) and any(w in lowered for w in ("utr", "transaction id", "txn", "id")):
        patch["transaction.utr_unknown"] = True
    elif any(w in lowered for w in ("sms mein", "sms me", "message mein", "pass hai", "available hai", "sms में")) and any(
        w in lowered for w in ("utr", "transaction", "id", "haan", "hai")
    ):
        patch["transaction.utr_available"] = True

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
    elif any(w in lowered or w in t for w in ("website", "वेबसाइट", "link", "लिंक")):
        patch["incident.how_contacted"] = "website"

    who = _affected_person(lowered, t)
    if who:
        patch["incident.affected_person"] = who

    name = parse_name(t)
    if name:
        patch["victim.name"] = name

    if (len(t) > 8 and not is_greeting(t)) or LOSS_RE.search(t):
        patch["incident.description"] = t

    return patch


def _affected_person(lowered: str, original: str) -> str | None:
    pairs = (
        ("bhai", "brother"),
        ("भाई", "brother"),
        ("behen", "sister"),
        ("बहन", "sister"),
        ("wife", "wife"),
        ("पत्नी", "wife"),
        ("papa", "father"),
        ("pita", "father"),
        ("पिता", "father"),
        ("maa", "mother"),
        ("माँ", "mother"),
        ("mummy", "mother"),
    )
    for needle, label in pairs:
        if needle in lowered or needle in original:
            return label
    return None


def extract_narrative(text: str) -> dict[str, Any]:
    t = _norm(text)
    lowered = t.lower()
    cues: dict[str, Any] = {}
    if any(w in lowered or w in t for w in ("website", "वेबसाइट", "web site", "साइट")):
        cues["website_mentioned"] = True
    if any(w in lowered or w in t for w in ("link", "लिंक", "url")):
        cues["link_mentioned"] = True
    if any(w in lowered or w in t for w in ("click", "klik", "दबाया", "dabaya", "clicked", "क्लिक")):
        cues["link_clicked"] = True
    if LOSS_RE.search(t):
        cues["money_mentioned"] = True
    who = _affected_person(lowered, t)
    if who:
        cues["affected_person"] = who
    return cues


def bind_last_question(text: str, last_field: str | None, patch: dict[str, Any]) -> dict[str, Any]:
    if not last_field:
        return patch
    from app.agent.confirmation import is_affirmative, is_denial

    lowered = text.lower()
    if last_field == "financial_loss.occurred":
        if is_affirmative(text) or LOSS_RE.search(text):
            patch.setdefault("financial_loss.occurred", True)
        elif is_denial(text) or NO_LOSS_RE.search(text):
            patch.setdefault("financial_loss.occurred", False)
    elif last_field == "transaction.utr":
        if UNKNOWN_RE.search(text) or (is_denial(text) and "sms" not in lowered):
            patch["transaction.utr_unknown"] = True
        elif is_affirmative(text) or any(w in lowered for w in ("sms", "message", "pass hai")):
            patch["transaction.utr_available"] = True
        else:
            is_correction = bool(re.search(r"(nahi|actually|galat|wrong|change|सही नहीं|गलत|शायद|amount|rakam|रक़म|रकम)", text, re.I))
            if not is_correction:
                cleaned = re.sub(r"\b(transaction\s*id|utr|txn|ref)\b", "", text, flags=re.I)
                raw_id = re.sub(r"[^A-Za-z0-9]", "", cleaned).strip()
                if len(raw_id) >= 6:
                    patch["transaction.utr"] = raw_id
                    patch["transaction.transaction_id"] = raw_id
                    patch.pop("financial_loss.amount", None)
                    patch.pop("financial_loss.approximate", None)
                    patch.pop("financial_loss.currency", None)
    elif last_field == "transaction.method":
        m = parse_method(text)
        if m:
            patch["transaction.method"] = m
            if m == "UPI":
                patch.setdefault("incident.fraud_category", FraudType.UPI_FRAUD)
            elif m == "bank transfer":
                patch.setdefault("incident.fraud_category", FraudType.BANK_TRANSFER)
    elif last_field == "financial_loss.amount" and "financial_loss.amount" not in patch:
        digits = re.sub(r"[^\d]", "", text)
        if digits.isdigit() and 100 <= int(digits) <= 100_000_000:
            patch["financial_loss.amount"] = float(int(digits))
            patch["financial_loss.occurred"] = True
            patch["financial_loss.currency"] = "INR"
    elif last_field == "victim.name":
        name = parse_name(text) or (text.strip().strip(".।") if 1 < len(text.strip()) < 40 else None)
        if name and not re.search(r"\d{6,}", name):
            patch["victim.name"] = name
    elif last_field == "suspect.phone":
        if UNKNOWN_RE.search(text) or is_denial(text) or "नहीं" in text or "kuch nahi" in lowered or "कुछ नहीं" in text:
            patch["suspect.phone"] = None
            # presence via not_available is handled by ask skip; mark a note
            patch.setdefault("evidence.notes", [])
    elif last_field == "story.link_clicked":
        if is_affirmative(text) or any(w in lowered or w in text for w in ("click", "दबाया", "dabaya")):
            patch.setdefault("incident.how_contacted", "website")
    return patch


async def llm_extract(text: str, current: dict[str, Any], call_started_at: str, recent_context: str = "") -> dict[str, Any]:
    if not get_settings().llm_configured:
        return {}
    payload: dict[str, Any] = {
        "transcript": text,
        "call_started_at": call_started_at,
        "current_known": current,
        "instruction": (
            "Extract only facts stated by the victim. Use null if unknown. "
            "Never invent UTR, amounts, names. Relative dates vs call_started_at. "
            "If the victim references something from earlier conversation (e.g. 'same amount', "
            "'wahi', 'jo bataya'), resolve using recent_context and current_known. "
            "Return JSON with dotted keys like financial_loss.amount."
        ),
    }
    if recent_context:
        payload["recent_context"] = recent_context
    data = await complete_json(EXTRACTION_SYSTEM, json.dumps(payload, ensure_ascii=False))
    if not isinstance(data, dict):
        return {}
    from app.agent.llm_schema import validate_llm_extraction

    return validate_llm_extraction(data)


async def extract_grievance_information(
    transcript: str,
    current_public: dict[str, Any],
    call_started_at: str,
    last_field: str | None = None,
    recent_messages: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    heuristic = heuristic_extract(transcript, call_started_at)
    heuristic = bind_last_question(transcript, last_field, heuristic)
    # If answering a non-amount slot, never overwrite a previously committed amount
    # unless the user is explicitly correcting (nahi/actually/galat in text).
    if last_field and last_field != "financial_loss.amount":
        current_amt = current_public.get("financial_loss", {}).get("amount")
        if current_amt is not None and "financial_loss.amount" in heuristic:
            if heuristic["financial_loss.amount"] != current_amt:
                correction_cues = re.search(r"(nahi|actually|galat|wrong|change|सही नहीं|गलत|शायद|darhsal)", transcript, re.I)
                if not correction_cues:
                    heuristic.pop("financial_loss.amount", None)
                    heuristic.pop("financial_loss.approximate", None)
                    heuristic.pop("financial_loss.currency", None)
    # Build recent context string from last few messages for LLM reference resolution
    recent_context = ""
    if recent_messages:
        lines = []
        for m in recent_messages[-6:]:
            role = "Customer" if m["role"] == "user" else "Agent"
            lines.append(f"{role}: {m['content']}")
        recent_context = "\n".join(lines)
    llm: dict[str, Any] = {}
    if not is_greeting(transcript):
        text_len = len(transcript.strip())
        long_enough = text_len > 24
        # Short Devanagari/Hinglish slot answers often fail the >24 gate (e.g. 23-char loss phrase).
        slot_needs_help = bool(last_field) and text_len > 4 and last_field not in heuristic
        if last_field == "financial_loss.occurred" and "financial_loss.occurred" not in heuristic and text_len > 4:
            slot_needs_help = True
        if long_enough or slot_needs_help:
            llm = await llm_extract(transcript, current_public, call_started_at, recent_context=recent_context)
    merged = dict(heuristic)
    for k, v in llm.items():
        if v in (None, "", [], {}):
            continue
        if k in merged and merged[k] not in (None, "", [], {}, False):
            continue
        merged[k] = v
    return merged
