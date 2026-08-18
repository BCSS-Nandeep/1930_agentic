"""Hinglish / number / brand normalization for TTS."""

from __future__ import annotations

import re

REPLACEMENTS = (
    (re.compile(r"₹\s*([0-9][0-9,]*)"), r"\1 rupaye"),
    (re.compile(r"\bUPI\b", re.I), "यू पी आई"),
    (re.compile(r"\bUTR\b", re.I), "यू टी आर"),
    (re.compile(r"\bSBI\b"), "एस बी आई"),
    (re.compile(r"\bOTP\b", re.I), "ओ टी पी"),
    (re.compile(r"\bCVV\b", re.I), "सी वी वी"),
    (re.compile(r"\bPIN\b"), "पिन"),
    (re.compile(r"\bGoogle Pay\b", re.I), "गूगल पे"),
    (re.compile(r"\bPhonePe\b", re.I), "फोन पे"),
    (re.compile(r"\bPaytm\b", re.I), "पेटीएम"),
    (re.compile(r"\bKYC\b", re.I), "के वाई सी"),
    (re.compile(r"\bSMS\b"), "एस एम एस"),
    (re.compile(r"\bFIR\b"), "एफ आई आर"),
    (re.compile(r"\b50000\b"), "pachaas hazaar"),
    (re.compile(r"\b50,000\b"), "pachaas hazaar"),
    (re.compile(r"\b25000\b"), "pachees hazaar"),
    (re.compile(r"\b25,000\b"), "pachees hazaar"),
    (re.compile(r"https?://\S+"), "website link"),
)


def normalize_for_tts(text: str) -> str:
    out = text
    for pattern, repl in REPLACEMENTS:
        out = pattern.sub(repl, out)
    out = re.sub(r"\s+", " ", out).strip()
    return out
