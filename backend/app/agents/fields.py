from app.models.orm import FraudType

REQUIRED_BY_FRAUD: dict[str, list[str]] = {
    FraudType.UPI_FRAUD.value: [
        "amount",
        "transaction_time",
        "bank",
        "how_happened",
        "utr_or_upi",
    ],
    FraudType.CARD_FRAUD.value: [
        "amount",
        "transaction_time",
        "bank",
        "card_type",
        "merchant_or_channel",
        "card_in_possession",
    ],
    FraudType.PHISHING.value: [
        "channel",
        "website_or_sender",
        "information_entered",
        "money_transferred",
    ],
    FraudType.INVESTMENT_SCAM.value: [
        "platform",
        "amount",
        "payment_method",
        "communication_channel",
    ],
    FraudType.OTHER.value: ["description"],
}

QUESTIONS = {
    "amount": "What was the amount involved, in rupees?",
    "transaction_time": "When did the transaction happen? Please share the date and approximate time.",
    "bank": "Which bank or UPI app was used?",
    "how_happened": "Please briefly describe how the fraud happened.",
    "utr_or_upi": "If you have it, what is the UTR or UPI transaction ID? If unknown, say you do not have it.",
    "card_type": "Was it a debit card, credit card, or another card type?",
    "merchant_or_channel": "Where was the card used — merchant name, ATM, or website?",
    "card_in_possession": "Is the physical card still with you?",
    "channel": "How were you contacted — SMS, WhatsApp, phone call, email, or a website?",
    "website_or_sender": "Do you remember the website, phone number, or sender details?",
    "information_entered": "Without sharing passwords or OTPs, what information did you enter, if any?",
    "money_transferred": "Was any money transferred after that communication?",
    "platform": "What is the name of the platform, app, or company?",
    "payment_method": "How did you send the money?",
    "communication_channel": "How did they communicate with you?",
    "description": "Please describe the incident in your own words.",
    "suspect": "If you have any suspect name, phone, UPI ID, or website, please share it. If not, say you do not have it.",
    "name": "May I have your name for the grievance record?",
    "confirm": "I will read back the details. Please say yes to confirm or tell me what to correct.",
}


def field_present(collected: dict, field: str) -> bool:
    if field == "utr_or_upi":
        return bool(collected.get("utr") or collected.get("transaction_id") or collected.get("upi_id") or collected.get("utr_unknown"))
    if field == "merchant_or_channel":
        return bool(collected.get("merchant") or collected.get("channel"))
    if field == "website_or_sender":
        return bool(collected.get("website") or collected.get("suspect_phone") or collected.get("email"))
    if field == "money_transferred":
        return collected.get("money_transferred") is not None or collected.get("amount") is not None
    return bool(collected.get(field))


def get_missing_fields(fraud_type: str, collected: dict) -> list[str]:
    required = REQUIRED_BY_FRAUD.get(fraud_type, REQUIRED_BY_FRAUD[FraudType.OTHER.value])
    missing = [f for f in required if not field_present(collected, f)]
    if not collected.get("name"):
        missing.append("name")
    return missing


def next_question(fraud_type: str, collected: dict, asked_suspect: bool) -> tuple[str | None, str | None]:
    missing = get_missing_fields(fraud_type, collected)
    if missing:
        field = missing[0]
        return field, QUESTIONS[field]
    if not asked_suspect and not collected.get("suspect_skipped"):
        return "suspect", QUESTIONS["suspect"]
    if not collected.get("confirmed"):
        return "confirm", QUESTIONS["confirm"]
    return None, None
