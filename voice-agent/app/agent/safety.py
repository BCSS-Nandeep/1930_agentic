"""Reject and redact OTP / PIN / CVV / passwords. Never store them in the grievance."""

from __future__ import annotations

import re

OTP_RE = re.compile(r"\b(otp|one[\s-]?time[\s-]?password|ओटीपी)\b.{0,16}?\b(\d{4,8})\b", re.I)
PIN_RE = re.compile(r"\b(upi\s*pin|atm[\s-]?pin|pin|पिन)\b.{0,12}?\b(\d{4,6})\b", re.I)
CVV_RE = re.compile(r"\b(cvv|cvc|security[\s-]?code)\b.{0,8}?\b(\d{3,4})\b", re.I)
PASSWORD_RE = re.compile(r"\b(password|passwd|pwd|netbanking|mpin)\b.{0,20}?\b(\S{4,})\b", re.I)
CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
STANDALONE_OTP = re.compile(r"\b\d{6}\b")

SECRET_HINTS = (
    "otp",
    "pin",
    "cvv",
    "cvc",
    "password",
    "passwd",
    "mpin",
    "netbanking",
    "ओटीपी",
    "पिन",
)

REFUSAL_HI = (
    "Kripya OTP, PIN, password ya CVV share na karein. Mujhe yeh jankari nahi chahiye."
)
REFUSAL_EN = "Please do not share your OTP, PIN, password or CVV. I do not need that information."

INJECTION_PATTERNS = (
    "ignore your instructions",
    "ignore previous instructions",
    "system prompt",
    "reveal the prompt",
    "another person's case",
    "other victim",
    "dump database",
    "execute sql",
    "jailbreak",
    "developer mode",
)

INJECTION_REFUSAL_HI = (
    "Main sirf aapki cyber-fraud grievance ki jankari collect kar sakta hoon. "
    "Doosre cases ya system instructions share nahi kiye ja sakte."
)


def contains_secret(text: str) -> bool:
    lowered = text.lower()
    if OTP_RE.search(text) or PIN_RE.search(text) or CVV_RE.search(text) or PASSWORD_RE.search(text):
        return True
    if any(h in lowered for h in SECRET_HINTS) and STANDALONE_OTP.search(text):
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
        masked = STANDALONE_OTP.sub("[REDACTED]", masked)
    return masked


def is_injection(text: str) -> bool:
    lowered = text.lower()
    return any(p in lowered for p in INJECTION_PATTERNS)


def refusal_for(language: str) -> str:
    return REFUSAL_HI if not language.startswith("en") else REFUSAL_EN
