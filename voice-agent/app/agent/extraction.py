"""Multi-field extraction from a single victim utterance. Heuristic always; LLM optional."""

from __future__ import annotations

import json
import re
from typing import Any

from app.agent.finance import (
    amount_in_utr_context,
    apply_financial_semantics,
    is_count_only_utterance,
    mask_utr_regions_for_amount_parse,
    parse_transaction_count,
    parse_utr_reference,
    protect_utr_from_amount_patch,
)
from app.agent.schema import FraudType
from app.agent.timeref import LOCAL_TZ_NAME, local_today, resolve_dates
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
PHISH_HINTS = (
    "phishing", "otp link", "kyc link", "fake website", "phishing link",
    "otp aaya", "otp आया", "ओटीपी", "otp", "link click", "link par click", "लिंक क्लिक",
)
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
BANK_ACCOUNT_HINTS = (
    "bank account", "bank ac", "bank a/c", "savings account", "current account",
    "mera bank", "mere account", "from my account", "from account",
    "bank se", "account se", "through bank", "via bank",
    "बैंक अकाउंट", "बैंक खात", "बैंक खाता", "बैंक से", "अकाउंट से", "खाते से",
    "मेरा बैंक", "मेरे अकाउंट", "मेरा अकाउंट", "मेरे खाते",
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
    "amazon": "Amazon",
    "amezon": "Amazon",
    "अमेजन": "Amazon",
    "अमेजॉन": "Amazon",
    "अमेज़ॉन": "Amazon",
    "अमेज़ॉन": "Amazon",
    "अमेजान": "Amazon",
    "flipkart": "Flipkart",
    "फ्लिपकार्ट": "Flipkart",
}

GREETING_RE = re.compile(
    r"^(good\s*(morning|evening|afternoon|night)|गुड\s*मॉर्निंग|गुड\s*इवनिंग|"
    r"hello|hi+|hey+|namaste|namaskar|नमस्ते|नमस्कार|ok+|okay|जी+|हां|हाँ)\s*[.!?।]*$",
    re.I,
)

AMOUNT_RE = re.compile(
    r"(?:rs\.?|inr|₹|rupees?|rupaye|रुपये)\s*([0-9]{1,3}(?:,[0-9]{2,3})+|[0-9]{3,})|"
    r"([0-9]{1,3}(?:,[0-9]{2,3})+|[0-9]{3,})\s*(?:rs\.?|inr|rupees?|rupaye|रुपये)?",
    re.I,
)
# Prefer amounts tied to debit/loss over incidental purchase prices.
LOSS_AMOUNT_CUE_RE = re.compile(
    r"(कट|kat|cut|debit|deduct|nikal|निकल|chale|chal\s*gaye|gayab|गायब|loss|fraud|"
    r"unauthorized|scam|dhokha)",
    re.I,
)
PURCHASE_AMOUNT_CUE_RE = re.compile(
    r"(product|प्रोडक्ट|order|shopping|liya|लीया|खरीदा|bought|purchase|item|सामान|"
    r"delivery|डिलीवरी|price|कीमत|मोल)",
    re.I,
)
RANGE_RE = re.compile(
    r"([0-9]{2,6})\s*(?:ya|or|से|to|-)\s*([0-9]{2,6})\s*(hazaar|hazar|thousand|हजार)",
    re.I,
)
DIGIT_HAZAAR_RE = re.compile(r"\b([0-9]{1,3})\s*(hazaar|hazar|thousand|हजार)\b", re.I)
K_AMOUNT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*k\b", re.I)
HAZAAR_RE = re.compile(
    r"(pachaas|pachas|pachis|pachees|bees|das|chalis|chaalis|saath|ek|do|teen|char|paanch|"
    r"पचास|पच्चीस|चालीस|बीस|दस)\s*(hazaar|hazar|thousand|हजार)",
    re.I,
)
UTR_RE = re.compile(
    r"\b(?:utr|utar|txn|transaction(?:\s*id)?|ref(?:erence)?)[:\s#-]*([A-Za-z0-9\s-]{8,30})\b",
    re.I,
)
UPI_ID_RE = re.compile(r"\b[\w.\-]{2,32}@[a-z]{2,20}\b", re.I)
PHONE_RE = re.compile(r"\b(?:\+91[-\s]?)?[6-9]\d{9}\b")
URL_RE = re.compile(r"https?://[^\s]+|www\.[^\s]+", re.I)

UNKNOWN_RE = re.compile(
    r"(nahi pata|pata nahi|nahi hai|nahi h\b|mere paas nahi|paas nahi hai|"
    r"don't know|do not know|dont have|don't have|unknown|no idea|not sure|"
    r"yaad nahi|nahi milega|"
    r"नहीं पता|पता नहीं|याद नहीं|नहीं मालूम|मालूम नहीं|नहीं है|मेरे पास नहीं)",
    re.I,
)

# Field the caller is talking about when they say "I don't have/know it".
_FIELD_MENTION_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "transaction.utr",
        re.compile(r"(utr|utar|transaction\s*id|txn|reference\s*(no|number)?|उतर|ट्रांजैक्शन|रेफरेंस)", re.I),
    ),
    ("transaction.upi_id", re.compile(r"(upi\s*(id|address)|यूपीआई\s*आईडी)", re.I)),
    ("transaction.bank", re.compile(r"(bank|बैंक|branch|ब्रांच)", re.I)),
    ("transaction.payment_platform", re.compile(r"(platform|app\b|ऐप|एप)", re.I)),
    ("suspect.phone", re.compile(r"(phone|mobile|number|नंबर|फोन|मोबाइल)", re.I)),
    ("suspect.website", re.compile(r"(website|link|url|वेबसाइट|लिंक)", re.I)),
    ("incident.date", re.compile(r"(date|tarikh|तारीख|din|दिन|kab|कब)", re.I)),
    ("victim.name", re.compile(r"(naam|नाम|name)", re.I)),
)


NO_LOSS_RE = re.compile(
    r"(paise nahi|nahi bheje|no money|not transferred|sirf koshish|only attempt|nahi diye|पैसे नहीं|नहीं भेजे)",
    re.I,
)
LOSS_RE = re.compile(
    r"(chale gaye|chal gaye|paise gaye|paisa gaya|paisa chala|paise chale|nikal gaye|debit ho|debited|deducted|"
    r"unauthorized|cut ho gaye|cut ho gaya|cut hua|cut gaya|cut gaye|"
    r"kat hua|kat gaye|kat gaya|kate\b|katwa|"
    r"transfer ho gaye|loss hua|fraud ho gaya|पैसे चले|पैसे गए|पैसे निकल|"
    r"रकम गई|रकम गयी|रकम कट|पैसा गया|पैसा गयी|पैसा गई|पैसे कट|पैसा कट|"
    r"गायब हुआ|गायब हो|कट गए|कट गया|कट हुआ|कट हुई|कट हुए|कटे|कटवा|"
    r"चला गया|चला गई|चला गए|चल गई|चल गया|चल गए|निकल गया|निकल गई|निकल गए|"
    r"money (?:was |got )?(?:deducted|debited|cut)|amount (?:was |got )?(?:deducted|debited))",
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


def detect_unavailable(text: str, last_field: str | None, patch: dict[str, Any]) -> list[str]:
    """Fields the caller explicitly says they cannot provide.

    Marking them means the planner stops asking instead of looping on a detail
    the victim has already declined.
    """
    if not UNKNOWN_RE.search(text or ""):
        return []
    if len(text.strip()) > 120:
        return []

    fields: list[str] = []
    for key, pattern in _FIELD_MENTION_RES:
        if pattern.search(text) and patch.get(key) in (None, "", []):
            fields.append(key)
    # A bare "pata nahi" answers whatever was just asked.
    if not fields and last_field and patch.get(last_field) in (None, "", []):
        fields.append(last_field)
    return fields


def parse_method(text: str) -> str | None:
    t = text.lower()
    if any(h in t or h in text for h in UPI_HINTS) or "upi" in t:
        return "UPI"
    if any(h in t or h in text for h in BANK_XFER):
        return "bank transfer"
    if any(h in t or h in text for h in BANK_ACCOUNT_HINTS):
        return "bank account"
    if any(h in t or h in text for h in CARD_HINTS):
        return "card"
    if any(h in t for h in IBANK_HINTS):
        return "net banking"
    # Generic channel answers: "mera bank account se", "bank se paisa gaya"
    if (
        any(w in t or w in text for w in ("bank", "account", "खात", "अकाउंट", "बैंक"))
        and any(w in t or w in text for w in ("se", "से", "from", "through", "via", "nikal", "निकल", "gaya", "गया", "kata", "कट"))
    ):
        return "bank account"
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


def _window_score(text: str, start: int, end: int) -> int:
    """Higher = more likely the fraud-loss amount (not product price)."""
    left = max(0, start - 40)
    right = min(len(text), end + 40)
    ctx = text[left:right]
    score = 0
    if LOSS_AMOUNT_CUE_RE.search(ctx):
        score += 5
    if PURCHASE_AMOUNT_CUE_RE.search(ctx):
        score -= 4
    # Prefer later mentions slightly when scores tie (story usually ends with the loss).
    score += start // 200
    return score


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
    km = K_AMOUNT_RE.search(lowered)
    if km:
        out["amount"] = float(km.group(1)) * 1000
        out["approximate"] = "aas paas" in lowered or "around" in lowered or "lagbhag" in lowered or "करीब" in text
        return out

    candidates: list[tuple[float, int, int]] = []
    amount_text = mask_utr_regions_for_amount_parse(text)
    for am in AMOUNT_RE.finditer(amount_text):
        raw = next((g for g in am.groups() if g), None)
        if not raw:
            continue
        try:
            val = float(raw.replace(",", ""))
        except ValueError:
            continue
        if 100 <= val <= 100_000_000:
            candidates.append((val, am.start(), am.end()))
    # Also catch bare 3–4 digit amounts without currency (common in Hinglish STT).
    for am in re.finditer(r"(?<![A-Za-z0-9@.])([0-9]{3,7})(?![A-Za-z0-9@])", amount_text):
        try:
            val = float(am.group(1))
        except ValueError:
            continue
        if 100 <= val <= 100_000_000:
            candidates.append((val, am.start(), am.end()))

    if candidates:
        # Deduplicate overlapping matches keeping highest-scoring span per value+position.
        filtered = [
            c for c in candidates if not amount_in_utr_context(text, c[1], c[2])
        ]
        pool = filtered or candidates
        best = max(pool, key=lambda c: (_window_score(text, c[1], c[2]), c[1]))
        out["amount"] = best[0]
        out["approximate"] = "aas paas" in lowered or "around" in lowered or "lagbhag" in lowered
    return out


def _parse_when(text: str, call_started_at: str) -> dict[str, Any]:
    """Resolve relative dates against the caller's LOCAL date.

    Keeps the incident date and the discovery date apart: "kal paisa gaya aur aaj
    pata chala" yields date=yesterday and discovered_date=today.
    """
    out: dict[str, Any] = {}
    lowered = text.lower()
    today = local_today(call_started_at)

    reading = resolve_dates(text, today)
    if reading.incident_date:
        out["date"] = reading.incident_date
        out["date_approximate"] = reading.incident_approximate
    if reading.discovered_date:
        out["discovered_date"] = reading.discovered_date
        out["discovered_date_approximate"] = reading.discovered_approximate

    if reading.night:
        out["time"] = "night approximately"
        out["time_approximate"] = True
    elif any(w in lowered or w in text for w in ("aaj subah", "this morning", "aaj morning", "आज सुबह")):
        out["time"] = "morning approximately"
        out["time_approximate"] = True
    elif any(w in lowered or w in text for w in ("aaj shaam", "this evening", "आज शाम")):
        out["time"] = "evening approximately"
        out["time_approximate"] = True
    elif any(w in lowered or w in text for w in ("just now", "abhi abhi", "अभी अभी")):
        out["time"] = "recent / just now"
        out["time_approximate"] = True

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

    amt = _parse_amount(mask_utr_regions_for_amount_parse(t))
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
    count = parse_transaction_count(t)
    if count is not None:
        patch["financial_loss.transaction_count"] = count
        if re.search(r"paisa|paise|money|amount|rakam|रकम|पैसा|पैसे|debit|deduct", t, re.I):
            patch.setdefault("financial_loss.occurred", True)
    if NO_LOSS_RE.search(t) and "amount" not in amt:
        patch["financial_loss.occurred"] = False
    elif LOSS_RE.search(t) and "financial_loss.occurred" not in patch:
        patch["financial_loss.occurred"] = True

    when = _parse_when(t, call_started_at)
    if "date" in when:
        patch["incident.date"] = when["date"]
        patch["incident.date_approximate"] = when.get("date_approximate", False)
    if "discovered_date" in when:
        patch["incident.discovered_date"] = when["discovered_date"]
        patch["incident.discovered_date_approximate"] = when.get("discovered_date_approximate", False)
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
        if method == "bank account" and "incident.fraud_category" not in patch:
            patch.setdefault("incident.fraud_category", FraudType.BANK_TRANSFER)
        if method == "card" and "incident.fraud_category" not in patch:
            patch["incident.fraud_category"] = FraudType.CARD_FRAUD

    for key, label in PLATFORMS.items():
        if key in lowered or key in t:
            patch["transaction.payment_platform"] = label
            # Shopping platforms are not UPI by default — often phishing after order.
            if label in {"Amazon", "Flipkart"}:
                patch.setdefault("incident.fraud_category", FraudType.PHISHING)
                patch.setdefault("suspect.claimed_organization", label)
                patch.setdefault("incident.how_contacted", "website")
            else:
                patch["transaction.method"] = "UPI"
                if fraud == FraudType.UNKNOWN:
                    patch["incident.fraud_category"] = FraudType.UPI_FRAUD
            break

    # OTP / SMS / message press narratives.
    if ("otp" in lowered or "ओटीपी" in t) and ("link" in lowered or "लिंक" in t):
        patch.setdefault("incident.fraud_category", FraudType.PHISHING)
        patch.setdefault(
            "incident.how_contacted",
            "SMS" if any(w in lowered or w in t for w in ("sms", "message", "मैसेज", "मेसेज")) else "website",
        )
    if any(w in lowered or w in t for w in ("message dabaya", "message daba", "मैसेज दब", "mesej dab", "link dabaya")):
        patch.setdefault("incident.how_contacted", "SMS")
        patch.setdefault("incident.fraud_category", FraudType.PHISHING)

    if any(h in lowered or h in t for h in UPI_HINTS) or "upi" in lowered:
        patch["transaction.method"] = "UPI"
        if "incident.fraud_category" not in patch:
            patch["incident.fraud_category"] = FraudType.UPI_FRAUD

    utr_val = parse_utr_reference(t)
    if utr_val:
        patch["transaction.utr"] = utr_val
        patch["transaction.transaction_id"] = utr_val
    else:
        utr = UTR_RE.search(t)
        if utr:
            raw = re.sub(r"[\s-]+", "", utr.group(1))
            if len(raw) >= 8:
                patch["transaction.utr"] = raw[:22]
                patch["transaction.transaction_id"] = raw[:22]
        elif UNKNOWN_RE.search(t) and any(w in lowered for w in ("utr", "utar", "transaction id", "txn", "id", "उतर")):
            patch["transaction.utr_unknown"] = True
        elif any(w in lowered for w in ("sms mein", "sms me", "message mein", "pass hai", "available hai", "sms में")) and any(
            w in lowered for w in ("utr", "utar", "transaction", "id", "haan", "hai", "उतर")
        ):
            patch["transaction.utr_available"] = True

    patch = protect_utr_from_amount_patch(t, patch)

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

    # The caller's own words are kept verbatim as a statement; the filed
    # description is generated from facts (see app.agent.case_summary).
    if (len(t) > 8 and not is_greeting(t)) or LOSS_RE.search(t):
        patch["incident.victim_statement"] = t

    return apply_financial_semantics(patch, {}, transcript=text)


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
            elif m in {"bank transfer", "bank account"}:
                patch.setdefault("incident.fraud_category", FraudType.BANK_TRANSFER)
        elif len(text.strip()) >= 4:
            # Accept generic channel wording rather than re-asking indefinitely.
            patch["transaction.method"] = text.strip()[:64]
    elif last_field == "financial_loss.amount" and "financial_loss.amount" not in patch:
        digits = re.sub(r"[^\d]", "", text)
        if digits.isdigit() and 100 <= int(digits) <= 100_000_000:
            patch["financial_loss.amount"] = float(int(digits))
            patch["financial_loss.occurred"] = True
            patch["financial_loss.currency"] = "INR"
        count = parse_transaction_count(text)
        if count is not None:
            patch["financial_loss.transaction_count"] = count
    elif last_field == "victim.name":
        name = parse_name(text) or (text.strip().strip(".।") if 1 < len(text.strip()) < 40 else None)
        if name and not re.search(r"\d{6,}", name):
            patch["victim.name"] = name
    elif last_field == "suspect.phone":
        if UNKNOWN_RE.search(text) or is_denial(text) or "नहीं" in text or "kuch nahi" in lowered or "कुछ नहीं" in text:
            patch["suspect.phone"] = None
            patch.setdefault("evidence.notes", [])
    elif last_field == "story.link_clicked":
        if is_affirmative(text) or any(w in lowered or w in text for w in ("click", "दबाया", "dabaya")):
            patch.setdefault("incident.how_contacted", "website")
    # Count-only follow-up ("do baar") after an amount was discussed.
    if is_count_only_utterance(text) or (
        parse_transaction_count(text)
        and "financial_loss.amount" not in patch
        and last_field in {"financial_loss.amount", "financial_loss.occurred"}
    ):
        count = parse_transaction_count(text)
        if count is not None:
            patch["financial_loss.transaction_count"] = count
    return patch


async def llm_extract(text: str, current: dict[str, Any], call_started_at: str, recent_context: str = "") -> dict[str, Any]:
    if not get_settings().llm_configured:
        return {}
    today = local_today(call_started_at)
    payload: dict[str, Any] = {
        "transcript": text,
        "call_started_at": call_started_at,
        "current_date": today.isoformat(),
        "timezone": LOCAL_TZ_NAME,
        "current_known": current,
        "instruction": (
            "Extract only facts stated by the victim. Use null if unknown. "
            "Never invent UTR, amounts, names. Resolve relative dates against current_date "
            "in timezone: aaj/today = current_date, kal/yesterday = current_date minus 1 day, "
            "parson = current_date minus 2 days. "
            "incident.date is when the money left; incident.discovered_date is when the victim "
            "noticed or was told. Never put the discovery date in incident.date. "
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
    from app.agent.language_agent import language_agent
    from app.agent.understanding import (
        critic_financial_patch,
        merge_semantic_over_heuristic,
        needs_semantic_brain,
        semantic_understand,
        SituationModel,
    )
    from app.config import get_settings

    settings = get_settings()
    mode = (settings.language_agent_mode or "agentic").strip().lower()
    if mode == "llm_first":
        mode = "agentic"

    heuristic = heuristic_extract(transcript, call_started_at)
    heuristic = bind_last_question(transcript, last_field, heuristic)
    if last_field and last_field != "financial_loss.amount":
        current_amt = current_public.get("financial_loss", {}).get("amount")
        if current_amt is not None and "financial_loss.amount" in heuristic:
            if heuristic["financial_loss.amount"] != current_amt:
                correction_cues = re.search(
                    r"(nahi|actually|galat|wrong|change|सही नहीं|गलत|शायद|darhsal)", transcript, re.I
                )
                if not correction_cues:
                    heuristic.pop("financial_loss.amount", None)
                    heuristic.pop("financial_loss.approximate", None)
                    heuristic.pop("financial_loss.currency", None)

    recent_context = ""
    if recent_messages:
        lines = []
        for m in recent_messages[-6:]:
            role = "Customer" if m["role"] == "user" else "Agent"
            lines.append(f"{role}: {m['content']}")
        recent_context = "\n".join(lines)

    semantic_model: SituationModel | None = None
    lang_result = None

    # --- Agentic / LLM-first language understanding ---
    if mode in {"agentic", "llm_first"} and settings.llm_configured and not is_greeting(transcript):
        lang_result = await language_agent.understand(
            transcript,
            current_public,
            recent_context=recent_context,
            last_field=last_field,
            run_critic=True,
        )
        if lang_result.patch:
            semantic_model = SituationModel(
                situation_summary=lang_result.situation_summary,
                confidence=lang_result.confidence,
                patch=lang_result.patch,
                raw=lang_result.raw,
                tool_trace=[
                    {
                        "source": "language_agent",
                        "understanding_ms": lang_result.understanding_ms,
                        "critic_ms": lang_result.critic_ms,
                        "critic": lang_result.critic.status if lang_result.critic else None,
                        "intent": lang_result.intent.value,
                        "recommended_action": lang_result.recommended_action,
                    }
                ],
            )

    # Optional legacy semantic path (hybrid) if agentic returned nothing useful.
    if semantic_model is None and mode == "hybrid" and needs_semantic_brain(transcript, last_field):
        if not is_greeting(transcript):
            semantic_model = await semantic_understand(
                transcript,
                current_public,
                recent_context=recent_context,
                last_field=last_field,
            )

    llm: dict[str, Any] = {}
    if mode not in {"agentic", "llm_first"} and not is_greeting(transcript):
        text_len = len(transcript.strip())
        long_enough = text_len > 24
        slot_needs_help = bool(last_field) and text_len > 4 and last_field not in heuristic
        if last_field == "financial_loss.occurred" and "financial_loss.occurred" not in heuristic and text_len > 4:
            slot_needs_help = True
        if (long_enough or slot_needs_help) and not (semantic_model and semantic_model.patch):
            llm = await llm_extract(transcript, current_public, call_started_at, recent_context=recent_context)

    if semantic_model and semantic_model.patch:
        # LLM meaning wins on language keys; heuristic only fills empty gaps / offline.
        if mode in {"agentic", "llm_first"}:
            merged = dict(semantic_model.patch)
            for k, v in heuristic.items():
                if k.startswith("_"):
                    continue
                if k not in merged or merged[k] in (None, "", [], {}, False):
                    merged[k] = v
        else:
            merged = merge_semantic_over_heuristic(
                heuristic,
                semantic_model,
                force_financial=needs_semantic_brain(transcript, last_field),
            )
            for k, v in llm.items():
                if v in (None, "", [], {}):
                    continue
                if k not in merged or merged[k] in (None, "", [], {}, False):
                    merged[k] = v
    else:
        merged = dict(heuristic)
        for k, v in llm.items():
            if v in (None, "", [], {}):
                continue
            if k in merged and merged[k] not in (None, "", [], {}, False):
                if k == "financial_loss.amount" and needs_semantic_brain(transcript, last_field):
                    merged[k] = v
                    continue
                continue
            merged[k] = v

    merged = await critic_financial_patch(transcript, merged)
    merged = apply_financial_semantics(merged, current_public, transcript=transcript)
    unavailable = detect_unavailable(transcript, last_field, merged)
    if unavailable:
        merged["_unavailable"] = unavailable
    if semantic_model and semantic_model.situation_summary:
        merged["_situation_summary"] = semantic_model.situation_summary
    if semantic_model and semantic_model.tool_trace:
        merged["_tool_trace"] = semantic_model.tool_trace
    return merged
