from __future__ import annotations

from datetime import datetime, timezone

from app.models.orm import Priority


def hours_since(transaction_time: str) -> float | None:
    if not transaction_time:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            dt = datetime.strptime(transaction_time[:16], fmt)
            return (datetime.now(timezone.utc).replace(tzinfo=None) - dt).total_seconds() / 3600
        except ValueError:
            continue
    lowered = transaction_time.lower()
    if any(w in lowered for w in ("just now", "minutes", "minute", "right now", "now", "ippiude", "abhi")):
        return 0.1
    if any(w in lowered for w in ("today", "ee roju", "aaj")):
        return 6
    if any(w in lowered for w in ("yesterday", "ninna", "kal")):
        return 24
    if any(w in lowered for w in ("week", "vaaram", "hafte")):
        return 24 * 5
    return None


def calculate_priority(
    *,
    amount: float | None,
    transaction_time: str = "",
    transaction_count: int = 1,
    financial_loss: bool = True,
    active_compromise: bool = False,
) -> tuple[Priority, str, float]:
    """Preliminary recommendation only — not a legal classification."""
    age_h = hours_since(transaction_time)
    recent = age_h is not None and age_h <= 2
    today = age_h is not None and age_h <= 24
    large = amount is not None and amount >= 50000
    moderate = amount is not None and amount >= 10000

    if not financial_loss:
        return Priority.LOW, "Suspicious communication or attempt without confirmed financial loss.", 0.75

    if active_compromise or (recent and large) or (recent and transaction_count > 1):
        return (
            Priority.CRITICAL,
            "Recent unauthorized transfer and/or large or repeated loss; possible continuing compromise.",
            0.86,
        )
    if today and (large or moderate or transaction_count > 1):
        return Priority.HIGH, "Recent fraud with moderate-to-high financial exposure.", 0.8
    if large:
        return Priority.HIGH, "Significant financial loss reported.", 0.72
    if age_h is not None and age_h > 24 * 14 and (amount or 0) < 5000:
        return Priority.MEDIUM, "Older transaction with lower financial exposure.", 0.7
    if amount is not None and amount < 2000:
        return Priority.MEDIUM, "Lower financial exposure.", 0.68
    return Priority.MEDIUM, "Default preliminary priority pending officer review.", 0.6
