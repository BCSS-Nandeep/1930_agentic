"""Compact conversation summary (no vector DB)."""

from __future__ import annotations

from app.conversation.session import ConversationState


def update_conversation_summary(state: ConversationState) -> str:
    """Heuristic rolling summary from trusted grievance + last turns."""
    g = state.grievance
    parts: list[str] = []
    if g.incident.fraud_category and g.incident.fraud_category.value != "UNKNOWN":
        parts.append(f"type={g.incident.fraud_category.value}")
    if g.financial_loss.occurred is True and g.financial_loss.amount is not None:
        parts.append(f"loss≈{g.financial_loss.amount}")
    elif g.financial_loss.occurred is False:
        parts.append("loss=none")
    if g.transaction.method:
        parts.append(f"method={g.transaction.method}")
    if g.transaction.bank:
        parts.append(f"bank={g.transaction.bank}")
    if state.phase:
        parts.append(f"phase={state.phase.value}")
    # Last user gist
    for m in reversed(state.messages):
        if m.get("role") == "user" and m.get("content"):
            gist = m["content"].strip().replace("\n", " ")
            if len(gist) > 80:
                gist = gist[:80] + "…"
            parts.append(f"last_user={gist}")
            break
    summary = "; ".join(parts)
    state.conversation_summary = summary[:500]
    return state.conversation_summary
