"""Deterministic missing-field / next-question engine. LLM may only rephrase."""

from __future__ import annotations

from dataclasses import dataclass

from app.agent.schema import FraudType, Grievance


@dataclass(frozen=True)
class FieldSpec:
    key: str
    priority: int
    question_hi: str
    question_en: str
    required_when_loss: bool = False
    types: frozenset[FraudType] | None = None
    skip_if_no_loss: bool = False
    optional: bool = False


# priority: 1 critical, 2 classify, 3 completeness, 4 supporting, 5 optional
SPECS: tuple[FieldSpec, ...] = (
    FieldSpec(
        "incident.description",
        1,
        "Kripya batayein aapke saath kya hua.",
        "Please tell me what happened.",
    ),
    FieldSpec(
        "incident.fraud_category",
        2,
        "Ye kis tarah ki dhokhadhadi lagi — UPI, card, phishing, KYC, investment, ya kuch aur?",
        "What kind of incident was this — UPI, card, phishing, KYC, investment, or something else?",
    ),
    FieldSpec(
        "financial_loss.occurred",
        1,
        "Kya aapka koi paisa gaya ya sirf koshish hui thi?",
        "Did you lose any money, or was it only an attempt?",
    ),
    FieldSpec(
        "incident.date",
        5,
        "Aapko ye transaction ya ghatna kab pata chali?",
        "When did you notice this incident?",
        required_when_loss=True,
    ),
    FieldSpec(
        "financial_loss.amount",
        1,
        "Lagbhag kitna paisa gaya, rupaye mein?",
        "Approximately how much money was involved, in rupees?",
        required_when_loss=True,
        skip_if_no_loss=True,
    ),
    FieldSpec(
        "transaction.method",
        1,
        "Paise kaise gaye — UPI, card, net banking, ya cash deposit?",
        "How was the money sent — UPI, card, net banking, or something else?",
        required_when_loss=True,
        skip_if_no_loss=True,
    ),
    FieldSpec(
        "transaction.bank",
        5,
        "Kaun sa bank ya payment app tha?",
        "Which bank or payment app was used?",
        required_when_loss=True,
        skip_if_no_loss=True,
        optional=True,
    ),
    # Supporting identifier: helpful for the officer, never a blocker.
    FieldSpec(
        "transaction.utr",
        4,
        "Kya aapke paas UTR ya transaction ID hai? Nahi ho to bol dijiye.",
        "Do you have a UTR or transaction ID? If not, please say so.",
        types=frozenset({FraudType.UPI_FRAUD, FraudType.BANK_TRANSFER, FraudType.WALLET_FRAUD, FraudType.INTERNET_BANKING}),
        skip_if_no_loss=True,
        optional=True,
    ),
    FieldSpec(
        "transaction.upi_id",
        4,
        "Agar yaad ho to jis UPI ID par paise gaye wo bata sakte hain?",
        "If you remember, what UPI ID was the money sent to?",
        types=frozenset({FraudType.UPI_FRAUD, FraudType.WALLET_FRAUD}),
        skip_if_no_loss=True,
        optional=True,
    ),
    FieldSpec(
        "incident.how_contacted",
        3,
        "Aapse kaise contact hua — call, SMS, WhatsApp, email, ya website?",
        "How were you contacted — call, SMS, WhatsApp, email, or a website?",
        types=frozenset(
            {
                FraudType.PHISHING,
                FraudType.KYC_SCAM,
                FraudType.OTP_SCAM,
                FraudType.INVESTMENT_SCAM,
                FraudType.JOB_SCAM,
                FraudType.DIGITAL_ARREST,
                FraudType.IMPERSONATION,
                FraudType.REMOTE_ACCESS,
                FraudType.LOAN_SCAM,
                FraudType.SEXTORTION,
                FraudType.SOCIAL_MEDIA_FRAUD,
            }
        ),
    ),
    FieldSpec(
        "suspect.website",
        4,
        "Koi website, link, ya app ka naam yaad hai?",
        "Do you remember any website, link, or app name?",
        types=frozenset({FraudType.PHISHING, FraudType.INVESTMENT_SCAM, FraudType.SHOPPING_FRAUD, FraudType.JOB_SCAM}),
        optional=True,
    ),
    FieldSpec(
        "suspect.claimed_organization",
        3,
        "Unhone kis sanstha ya bank ka naam liya tha?",
        "Which organisation or bank did they claim to represent?",
        types=frozenset({FraudType.KYC_SCAM, FraudType.DIGITAL_ARREST, FraudType.IMPERSONATION, FraudType.OTP_SCAM}),
        optional=True,
    ),
    FieldSpec(
        "transaction.payment_platform",
        4,
        "Investment ya payment kis platform ya app par hua?",
        "Which platform or app was used for the payment or investment?",
        types=frozenset({FraudType.INVESTMENT_SCAM, FraudType.JOB_SCAM, FraudType.SHOPPING_FRAUD}),
        optional=True,
    ),
    FieldSpec(
        "suspect.phone",
        5,
        "Agar unka phone number ho to bata sakte hain, nahi to koi baat nahi.",
        "If you have their phone number you can share it, otherwise that is fine.",
        optional=True,
    ),
    FieldSpec(
        "victim.name",
        5,
        "Grievance record ke liye aapka naam le sakta hoon?",
        "May I have your name for the grievance record?",
        optional=True,
    ),
)


# Max times to ask the same required slot before skipping to the next priority field.
MAX_SLOT_ASKS = 2

# Explicit contract: what a grievance genuinely needs vs what merely helps.
# Optional details (bank, UTR, UPI id, suspect identifiers, evidence) must never
# block completion — the officer can follow up on those later.
REQUIRED_FIELD_KEYS: tuple[str, ...] = tuple(s.key for s in SPECS if not s.optional)
OPTIONAL_FIELD_KEYS: tuple[str, ...] = tuple(s.key for s in SPECS if s.optional)


def _slot_exhausted(key: str, ask_counts: dict[str, int] | None) -> bool:
    if not ask_counts:
        return False
    return ask_counts.get(key, 0) >= MAX_SLOT_ASKS


def _get(grievance: Grievance, key: str):
    obj: object = grievance
    for part in key.split("."):
        obj = getattr(obj, part)
    return obj


def _field_present(grievance: Grievance, spec: FieldSpec, unavailable: set[str] | None = None) -> bool:
    # The caller said they cannot provide it — settled, not missing.
    if unavailable and spec.key in unavailable:
        return True
    if spec.key == "incident.description":
        return bool(grievance.incident.victim_statement or grievance.incident.description)
    if spec.key == "transaction.utr":
        return bool(
            grievance.transaction.utr
            or grievance.transaction.transaction_id
            or grievance.transaction.utr_unknown
            or grievance.transaction.utr_available
        )
    if spec.key == "incident.fraud_category":
        return grievance.incident.fraud_category != FraudType.UNKNOWN
    if spec.key == "financial_loss.occurred":
        return grievance.financial_loss.occurred is not None
    if spec.key == "financial_loss.amount":
        return grievance.financial_loss.amount is not None or (
            grievance.financial_loss.amount_min is not None and grievance.financial_loss.amount_max is not None
        )
    val = _get(grievance, spec.key)
    if isinstance(val, list):
        return bool(val)
    return val not in (None, "", FraudType.UNKNOWN)


def _applies(spec: FieldSpec, grievance: Grievance) -> bool:
    loss = grievance.financial_loss.occurred
    if spec.skip_if_no_loss and loss is not True:
        return False
    if spec.required_when_loss and loss is not True:
        return False
    if spec.types is not None and grievance.incident.fraud_category not in spec.types:
        if grievance.incident.fraud_category == FraudType.UNKNOWN:
            return False
        return False
    return True


def get_missing_required_fields(
    grievance: Grievance,
    ask_counts: dict[str, int] | None = None,
    unavailable: set[str] | None = None,
) -> list[str]:
    missing: list[str] = []
    for spec in SPECS:
        if spec.optional:
            continue
        if not _applies(spec, grievance):
            continue
        if _slot_exhausted(spec.key, ask_counts):
            continue
        if not _field_present(grievance, spec, unavailable):
            missing.append(spec.key)
    return missing


def is_grievance_complete(
    grievance: Grievance,
    ask_counts: dict[str, int] | None = None,
    unavailable: set[str] | None = None,
) -> bool:
    if grievance.incident.fraud_category == FraudType.UNKNOWN:
        return False
    if not (grievance.incident.victim_statement or grievance.incident.description):
        return False
    if grievance.financial_loss.occurred is None:
        return False
    if get_missing_required_fields(grievance, ask_counts, unavailable):
        return False
    return True


def select_next_question(
    grievance: Grievance,
    asked: set[str],
    language: str,
    unavailable: set[str] | None = None,
) -> tuple[str | None, str | None]:
    """Return (field_key, question) or (None, None) if ready to confirm."""
    candidates: list[FieldSpec] = []
    for spec in SPECS:
        if not _applies(spec, grievance):
            continue
        if _field_present(grievance, spec, unavailable):
            continue
        if spec.key in asked:
            continue
        candidates.append(spec)
    if not candidates:
        return None, None
    candidates.sort(key=lambda s: (1 if s.optional else 0, s.priority))
    spec = candidates[0]
    q = spec.question_hi if not language.startswith("en") else spec.question_en
    return spec.key, q
