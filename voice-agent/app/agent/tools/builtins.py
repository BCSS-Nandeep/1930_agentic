"""Read-only 1930 domain tools — trusted ConversationState is the source of truth."""

from __future__ import annotations

from typing import Any

from app.agent.state import ConversationPhase
from app.agent.tools import REGISTRY, ToolSpec


def _case_details(_args: dict[str, Any], state: Any) -> dict[str, Any]:
    g = state.grievance.dump_public()
    return {
        "call_id": str(state.call_id),
        "phase": state.phase.value,
        "fraud_category": g.get("incident", {}).get("fraud_category"),
        "amount": g.get("financial_loss", {}).get("amount"),
        "method": g.get("transaction", {}).get("method"),
        "confirmed": g.get("confirmed"),
        "completion_status": g.get("completion_status"),
    }


def _fraud_incident_details(_args: dict[str, Any], state: Any) -> dict[str, Any]:
    g = state.grievance.dump_public()
    return {"incident": g.get("incident") or {}, "narrative_cues": {
        "website_mentioned": state.narrative.website_mentioned,
        "link_mentioned": state.narrative.link_mentioned,
        "money_mentioned": state.narrative.money_mentioned,
    }}


def _transaction_details(_args: dict[str, Any], state: Any) -> dict[str, Any]:
    g = state.grievance.dump_public()
    return {
        "transaction": g.get("transaction") or {},
        "financial_loss": g.get("financial_loss") or {},
    }


def _request_human_intervention(args: dict[str, Any], state: Any) -> dict[str, Any]:
    reason = str(args.get("reason") or "operator_requested")[:200]
    state.disconnect_reason = f"escalate:{reason}"
    return {
        "escalated": True,
        "reason": reason,
        "message_hi": "Main aapki call ek human officer ko transfer karne ki recommendation note kar raha hoon.",
    }


def register_builtin_tools() -> None:
    if REGISTRY.get("get_case_details"):
        return
    phases_read = frozenset(
        {
            ConversationPhase.DETAIL_COLLECTION,
            ConversationPhase.CONFIRMATION,
            ConversationPhase.CLARIFICATION,
            ConversationPhase.CLASSIFICATION,
            ConversationPhase.DISCOVERY,
        }
    )
    REGISTRY.register(
        ToolSpec(
            name="get_case_details",
            description="Return compact trusted case snapshot from session state.",
            input_schema={"type": "object", "properties": {}},
            output_schema={"type": "object"},
            allowed_phases=phases_read,
        ),
        _case_details,
    )
    REGISTRY.register(
        ToolSpec(
            name="get_fraud_incident_details",
            description="Return incident fields from trusted grievance state.",
            input_schema={"type": "object", "properties": {}},
            output_schema={"type": "object"},
            allowed_phases=phases_read,
        ),
        _fraud_incident_details,
    )
    REGISTRY.register(
        ToolSpec(
            name="get_transaction_details",
            description="Return transaction and loss fields from trusted state.",
            input_schema={"type": "object", "properties": {}},
            output_schema={"type": "object"},
            allowed_phases=phases_read,
        ),
        _transaction_details,
    )
    REGISTRY.register(
        ToolSpec(
            name="request_human_intervention",
            description="Flag session for human escalation (no external dial).",
            input_schema={
                "type": "object",
                "properties": {"reason": {"type": "string"}},
            },
            output_schema={"type": "object"},
            allowed_phases=frozenset(
                {
                    ConversationPhase.DETAIL_COLLECTION,
                    ConversationPhase.CONFIRMATION,
                    ConversationPhase.CLARIFICATION,
                    ConversationPhase.DISCOVERY,
                }
            ),
            read_only=False,
            permission="escalate",
        ),
        _request_human_intervention,
    )


register_builtin_tools()
