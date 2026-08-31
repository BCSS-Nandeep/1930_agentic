"""Deterministic financial semantics — LLM must never compute totals."""

from __future__ import annotations

import re
from typing import Any

COUNT_WORD_TO_N: dict[str, int] = {
    "एक": 1,
    "ek": 1,
    "once": 1,
    "दो": 2,
    "do": 2,
    "twice": 2,
    "तीन": 3,
    "teen": 3,
    "thrice": 3,
    "चार": 4,
    "char": 4,
    "पाँच": 5,
    "पांच": 5,
    "paanch": 5,
}

COUNT_PATTERNS: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"(?:दो|do)\s*(?:बार|baar)|twice|two\s*times|2\s*(?:बार|baar|times)", re.I), 2),
    (re.compile(r"(?:तीन|teen)\s*(?:बार|baar)|thrice|three\s*times|3\s*(?:बार|baar|times)", re.I), 3),
    (re.compile(r"(?:चार|char)\s*(?:बार|baar)|four\s*times|4\s*(?:बार|baar|times)", re.I), 4),
    (re.compile(r"(?:पाँच|पांच|paanch)\s*(?:बार|baar)|five\s*times|5\s*(?:बार|baar|times)", re.I), 5),
]
COUNT_DIGIT_RE = re.compile(r"(\d+)\s*(?:बार|baar|times)\b", re.I)
COUNT_ONLY_RE = re.compile(
    r"^\s*(?:दो\s*बार|do\s*baar|twice|two\s*times|तीन\s*बार|teen\s*baar|thrice|"
    r"दोबारा|dobara)\s*[.!।]?\s*$",
    re.I,
)

# UTR / reference numbers — must never be parsed as loss amounts.
UTR_CAPTURE_RE = re.compile(
    r"(?:\butr\b|u\.?t\.?r\.?|\btxn\b|transaction(?:\s*id)?|ref(?:erence)?(?:\s*(?:number|no))?|"
    r"उतर|utar|यूटीआर|यू\s*टी\s*आर|ट्रांजैक्शन)[:\s#,-]*([\d\s-]{6,40})",
    re.I,
)
UTR_KEYWORD_RE = re.compile(
    r"(?:\butr\b|u\.?t\.?r\.?|\btxn\b|transaction(?:\s*id)?|ref(?:erence)?(?:\s*(?:number|no))?|"
    r"उतर|utar|यूटीआर|यू\s*टी\s*आर|ट्रांजैक्शन)",
    re.I,
)

# "दो बार 10000" / "2 baar 5000"
_COUNT_THEN_AMT = re.compile(
    r"(?P<count>एक|ek|दो|do|तीन|teen|चार|char|पाँच|पांच|paanch|once|twice|thrice|\d+)\s*"
    r"(?:बार|baar|times)\s*"
    r"(?:में|mein|का|ke|की|of)?\s*"
    r"[₹rs\.]{0,3}\s*(?P<amt>[\d,]{2,}(?:\.\d+)?)",
    re.I,
)
# "10000 दो बार" / "5000 ek baar"
_AMT_THEN_COUNT = re.compile(
    r"[₹rs\.]{0,3}\s*(?P<amt>[\d,]{2,}(?:\.\d+)?)\s*"
    r"(?P<count>एक|ek|दो|do|तीन|teen|चार|char|पाँच|पांच|paanch|once|twice|thrice|\d+)\s*"
    r"(?:बार|baar|times)",
    re.I,
)
# "10000 twice"
_AMT_WORD_COUNT = re.compile(
    r"[₹rs\.]{0,3}\s*(?P<amt>[\d,]{2,}(?:\.\d+)?)\s*(?P<count>twice|once|thrice)\b",
    re.I,
)


def _count_token_to_n(token: str) -> int | None:
    t = (token or "").strip().lower()
    if t in COUNT_WORD_TO_N:
        return COUNT_WORD_TO_N[t]
    # Devanagari keys are case-sensitive in map
    raw = (token or "").strip()
    if raw in COUNT_WORD_TO_N:
        return COUNT_WORD_TO_N[raw]
    if t.isdigit():
        n = int(t)
        if 1 <= n <= 20:
            return n
    return None


def _parse_amt_token(raw: str) -> float | None:
    try:
        val = float((raw or "").replace(",", ""))
    except ValueError:
        return None
    if 100 <= val <= 100_000_000:
        return val
    return None


def normalize_debit_legs(legs: Any) -> list[dict[str, float | int]]:
    """Validate [{amount, count}, ...] → cleaned list."""
    if not isinstance(legs, list):
        return []
    out: list[dict[str, float | int]] = []
    for item in legs:
        if not isinstance(item, dict):
            continue
        amt = item.get("amount", item.get("value"))
        cnt = item.get("count", item.get("times", 1))
        try:
            amount = float(amt)
            count = int(cnt)
        except (TypeError, ValueError):
            continue
        if amount < 100 or amount > 100_000_000:
            continue
        if count < 1 or count > 20:
            continue
        out.append({"amount": amount, "count": count})
    return out


def parse_debit_legs(text: str) -> list[dict[str, float | int]]:
    """Extract per-amount multiplicity legs from natural language.

    Example: "दो बार 10000 और एक बार 5000" →
      [{amount:10000, count:2}, {amount:5000, count:1}]
    """
    t = text or ""
    hits: list[tuple[int, int, float, int]] = []  # start, end, amount, count

    for pat in (_COUNT_THEN_AMT, _AMT_THEN_COUNT, _AMT_WORD_COUNT):
        for m in pat.finditer(t):
            amount = _parse_amt_token(m.group("amt"))
            count = _count_token_to_n(m.group("count"))
            if amount is None or count is None:
                continue
            hits.append((m.start(), m.end(), amount, count))

    if not hits:
        return []

    # Prefer longer / earlier spans; drop overlaps.
    hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    chosen: list[tuple[int, int, float, int]] = []
    for h in hits:
        if any(not (h[1] <= c[0] or h[0] >= c[1]) for c in chosen):
            continue
        chosen.append(h)
    chosen.sort(key=lambda h: h[0])

    # Merge identical amounts (same amount mentioned twice with counts).
    merged: dict[float, int] = {}
    order: list[float] = []
    for _, _, amount, count in chosen:
        if amount not in merged:
            order.append(amount)
            merged[amount] = count
        else:
            merged[amount] += count
    return [{"amount": a, "count": merged[a]} for a in order]


def total_from_legs(legs: list[dict[str, float | int]]) -> float:
    return float(sum(float(leg["amount"]) * int(leg["count"]) for leg in legs))


def parse_transaction_count(text: str) -> int | None:
    """Single global count — only when utterance is NOT multi-leg heterogeneous."""
    legs = parse_debit_legs(text)
    if len(legs) >= 2:
        # Heterogeneous composition — do not collapse to one count.
        return None
    if len(legs) == 1:
        return int(legs[0]["count"])
    t = (text or "").strip()
    if not t:
        return None
    for pat, n in COUNT_PATTERNS:
        if pat.search(t):
            return n
    m = COUNT_DIGIT_RE.search(t)
    if m:
        n = int(m.group(1))
        if 2 <= n <= 20:
            return n
    return None


def is_count_only_utterance(text: str) -> bool:
    return bool(COUNT_ONLY_RE.match((text or "").strip()))


def parse_utr_reference(text: str) -> str | None:
    """Extract UTR / txn reference including spaced digit groups (e.g. 5462 348 481)."""
    t = text or ""
    for m in UTR_CAPTURE_RE.finditer(t):
        raw = re.sub(r"[\s-]+", "", m.group(1))
        if len(raw) >= 8:
            return raw[:22]
    if UTR_KEYWORD_RE.search(t):
        digits = re.findall(r"\d+", t)
        joined = "".join(digits)
        if len(joined) >= 8:
            return joined[:22]
    return None


def utr_context_spans(text: str) -> list[tuple[int, int]]:
    """Character spans where digit sequences belong to UTR, not monetary amounts."""
    t = text or ""
    spans: list[tuple[int, int]] = []
    for m in UTR_CAPTURE_RE.finditer(t):
        spans.append((m.start(), m.end()))
    kw = UTR_KEYWORD_RE.search(t)
    if kw and not spans:
        spans.append((kw.start(), len(t)))
    return spans


def amount_in_utr_context(text: str, start: int, end: int) -> bool:
    for us, ue in utr_context_spans(text):
        if start >= us - 8 and end <= ue + 8:
            return True
    return False


def mask_utr_regions_for_amount_parse(text: str) -> str:
    """Replace UTR digit runs so greedy amount parsers skip them."""
    t = text or ""
    if not UTR_KEYWORD_RE.search(t):
        return t
    return UTR_CAPTURE_RE.sub(" ", t)


def protect_utr_from_amount_patch(
    transcript: str | None,
    patch: dict[str, Any],
) -> dict[str, Any]:
    """Strip amounts that were mis-read from UTR digit groups."""
    if not transcript:
        return patch
    utr = parse_utr_reference(transcript)
    if not utr:
        return patch
    out = dict(patch)
    out["transaction.utr"] = utr
    out["transaction.transaction_id"] = utr
    amt = out.get("financial_loss.amount")
    if amt is None:
        return out
    try:
        val = float(amt)
    except (TypeError, ValueError):
        return out
    utr_digits = re.sub(r"\D", "", utr)
    amt_digits = str(int(val)) if abs(val - int(val)) < 0.01 else str(val)
    if val < 1000 or amt_digits in utr_digits or utr_digits.endswith(amt_digits):
        for key in (
            "financial_loss.amount",
            "financial_loss.amount_per_transaction",
            "financial_loss.total_amount",
            "financial_loss.transaction_count",
            "financial_loss.debit_legs",
        ):
            out.pop(key, None)
    return out


def apply_financial_semantics(
    patch: dict[str, Any],
    current_public: dict[str, Any] | None = None,
    *,
    transcript: str | None = None,
) -> dict[str, Any]:
    """Normalize debit legs / per×count / total into patch.

    Rules:
    - Prefer explicit debit_legs (heterogeneous: 2×10000 + 1×5000).
    - Else single amount_per_transaction × transaction_count.
    - ``financial_loss.amount`` is always the trusted TOTAL.
    - Never invent arithmetic from mixed LLM guesses when transcript has clear legs.
    """
    cur = (current_public or {}).get("financial_loss") or {}
    out = dict(patch)
    if transcript:
        out = protect_utr_from_amount_patch(transcript, out)

    # Ground-truth legs from transcript beat collapsed single-amount guesses.
    text_legs = parse_debit_legs(transcript) if transcript else []
    patch_legs = normalize_debit_legs(out.get("financial_loss.debit_legs"))
    legs = text_legs if len(text_legs) >= 1 else patch_legs
    if len(text_legs) >= 2:
        legs = text_legs
    elif len(patch_legs) >= 2:
        legs = patch_legs
    elif len(text_legs) == 1 and len(patch_legs) <= 1:
        legs = text_legs

    if legs:
        total = total_from_legs(legs)
        total_count = int(sum(int(leg["count"]) for leg in legs))
        amounts = {float(leg["amount"]) for leg in legs}
        out["financial_loss.debit_legs"] = legs
        out["financial_loss.total_amount"] = total
        out["financial_loss.amount"] = total
        out["financial_loss.transaction_count"] = total_count
        out["financial_loss.occurred"] = True
        out.setdefault("financial_loss.currency", "INR")
        if len(amounts) == 1:
            per = next(iter(amounts))
            out["financial_loss.amount_per_transaction"] = per
        else:
            # Heterogeneous — no single per-txn amount.
            out["financial_loss.amount_per_transaction"] = None
            # Drop a stale single amount that would confuse confirm speech.
            out.pop("financial_loss.amount_min", None)
            out.pop("financial_loss.amount_max", None)
        return out

    count = out.get("financial_loss.transaction_count")
    if count is not None:
        try:
            count = int(count)
        except (TypeError, ValueError):
            count = None

    per = out.get("financial_loss.amount_per_transaction")
    stated = out.get("financial_loss.amount")

    if stated is not None and per is None:
        per = float(stated)
        out["financial_loss.amount_per_transaction"] = per

    if per is None and cur.get("amount_per_transaction") is not None:
        per = float(cur["amount_per_transaction"])
    elif per is None and cur.get("amount") is not None and int(cur.get("transaction_count") or 1) == 1:
        per = float(cur["amount"])

    if stated is not None and count is None and "financial_loss.transaction_count" not in out:
        if int(cur.get("transaction_count") or 1) > 1 and out.get("financial_loss.amount_per_transaction") is not None:
            count = int(cur["transaction_count"])
        else:
            count = 1
            out["financial_loss.transaction_count"] = 1

    if count is not None:
        out["financial_loss.transaction_count"] = int(count)

    if per is not None:
        out["financial_loss.amount_per_transaction"] = float(per)
        c = int(out.get("financial_loss.transaction_count") or cur.get("transaction_count") or 1)
        total = float(per) * c
        out["financial_loss.total_amount"] = total
        out["financial_loss.amount"] = total
        out["financial_loss.occurred"] = True
        out.setdefault("financial_loss.currency", "INR")
        out["financial_loss.debit_legs"] = [{"amount": float(per), "count": c}]

    return out


def financial_confirm_needed(grievance_financial: Any) -> bool:
    confirmed = getattr(grievance_financial, "amount_confirmed", False)
    amount = getattr(grievance_financial, "amount", None)
    if amount is None or confirmed:
        return False
    legs = getattr(grievance_financial, "debit_legs", None) or []
    if isinstance(legs, list) and len(legs) >= 2:
        return True
    count = getattr(grievance_financial, "transaction_count", None) or 0
    return int(count or 0) >= 2


def _format_leg_hi(amount: float, count: int) -> str:
    a = f"₹{amount:,.0f}"
    if count == 1:
        return f"{a} ek baar"
    if count == 2:
        return f"{a} do baar"
    return f"{a}, {count} baar"


def spoken_financial_confirm(grievance: Any, language: str = "hi") -> str:
    fl = grievance.financial_loss
    legs = normalize_debit_legs(getattr(fl, "debit_legs", None) or [])
    total = fl.total_amount if fl.total_amount is not None else fl.amount
    if not legs and fl.amount_per_transaction is not None:
        legs = [
            {
                "amount": float(fl.amount_per_transaction),
                "count": int(fl.transaction_count or 1),
            }
        ]
    if not legs or total is None:
        return (
            "Lagbhag kitni rakam kati thi, rupaye mein?"
            if not language.startswith("en")
            else "Approximately how much was debited?"
        )

    if language.startswith("en"):
        if len(legs) == 1:
            per = float(legs[0]["amount"])
            count = int(legs[0]["count"])
            return (
                f"Understood. ₹{per:,.0f} was debited {count} times, so the total is ₹{total:,.0f}. "
                f"Is that correct?"
            )
        parts = ", ".join(f"₹{float(l['amount']):,.0f} × {int(l['count'])}" for l in legs)
        return f"Understood. {parts}, so the total is ₹{total:,.0f}. Is that correct?"

    if len(legs) == 1:
        per = float(legs[0]["amount"])
        count = int(legs[0]["count"])
        if count == 2:
            return (
                f"Ji, main samajh gaya. ₹{per:,.0f} do baar debit hua, yani total ₹{total:,.0f}. "
                f"Kya ye sahi hai?"
            )
        return (
            f"Ji, main samajh gaya. ₹{per:,.0f}, {count} baar debit hua, yani total ₹{total:,.0f}. "
            f"Kya ye sahi hai?"
        )

    joined = " aur ".join(_format_leg_hi(float(l["amount"]), int(l["count"])) for l in legs)
    return f"Ji, main samajh gaya. {joined}, yani total ₹{total:,.0f}. Kya ye sahi hai?"
