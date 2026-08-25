"""Deterministic speech formatting for identifiers and amounts (presentation only)."""

from __future__ import annotations

import re

from app.audio.normalization import normalize_for_tts

_DIGIT_HI = {
    "0": "zero",
    "1": "one",
    "2": "two",
    "3": "three",
    "4": "four",
    "5": "five",
    "6": "six",
    "7": "seven",
    "8": "eight",
    "9": "nine",
}

_UPI_RE = re.compile(r"\b([a-zA-Z0-9._-]{2,64})@([a-zA-Z]{2,32})\b")
_UTR_RE = re.compile(r"\b([0-9]{12,22})\b")
_PHONE_RE = re.compile(r"\b([6-9][0-9]{9})\b")
_ACK_RE = re.compile(r"\b(ACK|ack)[-_]?([A-Za-z0-9]{6,24})\b")


def _spell_digits(num: str) -> str:
    return " ".join(_DIGIT_HI.get(ch, ch) for ch in num if ch.isdigit())


def _format_upi(match: re.Match[str]) -> str:
    user, bank = match.group(1), match.group(2)
    user_spoken = " ".join(
        _DIGIT_HI.get(ch, ch) if ch.isdigit() else ch for ch in user
    )
    return f"U P I {user_spoken} at {bank}"


def format_identifiers_for_speech(text: str) -> str:
    """Spell out UPI / long digit IDs / phones for telephony clarity."""
    out = text
    out = _ACK_RE.sub(lambda m: f"acknowledgement {_spell_digits(m.group(2))}", out)
    out = _UPI_RE.sub(_format_upi, out)
    out = _PHONE_RE.sub(lambda m: _spell_digits(m.group(1)), out)
    # Long digit runs that look like UTR / txn ids (avoid small amounts).
    def _utr(m: re.Match[str]) -> str:
        digits = m.group(1)
        if len(digits) < 12:
            return digits
        return _spell_digits(digits)

    out = _UTR_RE.sub(_utr, out)
    return out


def format_agent_reply_for_tts(text: str) -> str:
    """Full presentation pipeline before TTS (does not change stored values)."""
    spoken = format_identifiers_for_speech(text or "")
    return normalize_for_tts(spoken)
