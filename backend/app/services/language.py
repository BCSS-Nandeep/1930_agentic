from __future__ import annotations

TELUGU_RANGE = range(0x0C00, 0x0C7F)
HINDI_RANGE = range(0x0900, 0x097F)

TELUGU_LATIN = (
    "nunchi", "ayyindi", "ayindi", "undi", "ledu", "cheparu", "account", "rupayalu",
    "yabhai", "vela", "naku", "meeru", "ela", "eppudu", "banku",
)
HINDI_LATIN = ("mera", "mere", "hua", "hain", "hai", "paisa", "khate", "dhokha", "kal")


def identify_language(text: str) -> dict:
    if not text.strip():
        return {"language": "unknown", "code_switched": False, "confidence": 0.0}
    te = sum(1 for ch in text if ord(ch) in TELUGU_RANGE)
    hi = sum(1 for ch in text if ord(ch) in HINDI_RANGE)
    latin = sum(1 for ch in text if "a" <= ch.lower() <= "z")
    lowered = text.lower()
    te_roman = sum(1 for t in TELUGU_LATIN if t in lowered)
    hi_roman = sum(1 for t in HINDI_LATIN if t in lowered)
    total = max(len(text), 1)
    code_switched = False
    if te > 0 and (latin > 3 or te_roman):
        lang, code_switched, conf = "te-en", True, 0.85
    elif te / total > 0.15:
        lang, conf = "te", 0.9
    elif hi > 0 and latin > 3:
        lang, code_switched, conf = "hi-en", True, 0.85
    elif hi / total > 0.15:
        lang, conf = "hi", 0.9
    elif te_roman >= 2:
        lang, code_switched, conf = "te-en", True, 0.8
    elif hi_roman >= 2:
        lang, code_switched, conf = "hi-en", True, 0.75
    else:
        lang, conf = "en", 0.7 if latin else 0.4
    return {"language": lang, "code_switched": code_switched, "confidence": conf, "provider": "heuristic"}
