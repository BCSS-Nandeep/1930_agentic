"""PII / credential sanitization. Never persist OTP, PIN, CVV, passwords."""

from __future__ import annotations

import re

OTP_RE = re.compile(r"\b(otp|one[\s-]?time[\s-]?password)\b.{0,12}?\b(\d{4,8})\b", re.I)
PIN_RE = re.compile(r"\b(pin|atm[\s-]?pin)\b.{0,8}?\b(\d{4,6})\b", re.I)
CVV_RE = re.compile(r"\b(cvv|cvc|security[\s-]?code)\b.{0,8}?\b(\d{3,4})\b", re.I)
PASSWORD_RE = re.compile(r"\b(password|passwd|pwd)\b.{0,16}?\b(\S{4,})\b", re.I)
CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
STANDALONE_OTP_RE = re.compile(r"\b\d{6}\b")

SECRET_HINTS = ("otp", "pin", "cvv", "cvc", "password", "passwd", "netbanking", "mpin")

REFUSAL = (
    "Please do not share OTPs, PINs, passwords or CVVs. I will not record that information."
)


def contains_secret(text: str) -> bool:
    lowered = text.lower()
    if OTP_RE.search(text) or PIN_RE.search(text) or CVV_RE.search(text) or PASSWORD_RE.search(text):
        return True
    if any(h in lowered for h in SECRET_HINTS) and STANDALONE_OTP_RE.search(text):
        return True
    if CARD_RE.search(text):
        return True
    return False


def mask_secrets(text: str) -> str:
    masked = OTP_RE.sub(lambda m: m.group(0).replace(m.group(2), "[REDACTED]"), text)
    masked = PIN_RE.sub(lambda m: m.group(0).replace(m.group(2), "[REDACTED]"), masked)
    masked = CVV_RE.sub(lambda m: m.group(0).replace(m.group(2), "[REDACTED]"), masked)
    masked = PASSWORD_RE.sub(lambda m: m.group(0).replace(m.group(2), "[REDACTED]"), masked)
    masked = CARD_RE.sub("[REDACTED-CARD]", masked)
    if any(h in text.lower() for h in SECRET_HINTS):
        masked = STANDALONE_OTP_RE.sub("[REDACTED]", masked)
    return masked
