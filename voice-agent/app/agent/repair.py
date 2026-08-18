"""Safe STT repair. Never invent amounts, dates, or IDs."""

from __future__ import annotations

import re


def repair_stt(text: str) -> str:
    t = text or ""
    # Common Hindi ASR: लिंग for लिंक when talking about websites.
    if re.search(r"वेबसाइट|website|साइट|link|लिंक", t, re.I) or "दबाया" in t or "click" in t.lower():
        t = re.sub(r"\bलिंग\b", "लिंक", t)
        t = re.sub(r"\bling\b", "link", t, flags=re.I)
    t = re.sub(r"\bgpay\b", "Google Pay", t, flags=re.I)
    t = re.sub(r"\bphone pe\b", "PhonePe", t, flags=re.I)
    t = re.sub(r"फोनपे\s*अप", "फोनपे", t)
    t = re.sub(r"phonepe\s+ap\b", "PhonePe", t, flags=re.I)
    return t
