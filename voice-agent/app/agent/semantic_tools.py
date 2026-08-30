"""Read-only tool loop for the semantic brain (Hybrid B complement).

This is a constrained ReAct-style loop INSIDE understanding only.
It may inspect the transcript and known financial facts.
It must NEVER:
  - choose next_phase / workflow actions
  - mutate ConversationState
  - invent amounts not grounded in the utterance
  - call write/escalate tools
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from app.config import get_settings
from app.llm.client import complete_json
from app.llm.prompts import SEMANTIC_TOOL_LOOP_SYSTEM
from app.monitoring.logging import log_event

_DIGIT_RE = re.compile(r"(?<![A-Za-z0-9@.])([0-9]{3,7})(?![A-Za-z0-9@])")
_LOSS_CUE = re.compile(
    r"(कट|kat|cut|debit|deduct|nikal|निकल|chale|chal\s*gaye|gayab|गायब|loss|fraud|scam)",
    re.I,
)
_PURCHASE_CUE = re.compile(
    r"(product|प्रोडक्ट|order|shopping|liya|खरीदा|bought|purchase|delivery|डिलीवरी|price|कीमत)",
    re.I,
)
_REF_RE = re.compile(
    r"\b(wahi|same|woh\s*hi|jo\s*(maine\s*)?bataya|usi|same\s*amount|वही|वो\s*ही|उसी)\b",
    re.I,
)

ALLOWED_SEMANTIC_TOOLS = frozenset(
    {
        "list_amounts",
        "classify_amount_roles",
        "resolve_amount_reference",
        "get_known_financial",
    }
)


@dataclass
class SemanticToolResult:
    ok: bool
    name: str
    data: dict[str, Any]
    error: str | None = None


@dataclass
class ToolLoopTrace:
    steps: list[dict[str, Any]] = field(default_factory=list)
    observations: list[dict[str, Any]] = field(default_factory=list)


def _ctx_window(text: str, start: int, end: int, radius: int = 36) -> str:
    left = max(0, start - radius)
    right = min(len(text), end + radius)
    return text[left:right]


def tool_list_amounts(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    transcript = str(ctx.get("transcript") or "")
    items: list[dict[str, Any]] = []
    seen: set[float] = set()
    for m in _DIGIT_RE.finditer(transcript):
        try:
            val = float(m.group(1))
        except ValueError:
            continue
        if not (100 <= val <= 100_000_000):
            continue
        if val in seen:
            continue
        seen.add(val)
        items.append(
            {
                "value": val,
                "span": [m.start(), m.end()],
                "context": _ctx_window(transcript, m.start(), m.end()),
            }
        )
    return {"amounts": items, "count": len(items)}


def tool_classify_amount_roles(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    transcript = str(ctx.get("transcript") or "")
    listed = tool_list_amounts({}, ctx).get("amounts") or []
    classified: list[dict[str, Any]] = []
    for item in listed:
        ctx_txt = str(item.get("context") or "")
        score_loss = 1 if _LOSS_CUE.search(ctx_txt) else 0
        score_buy = 1 if _PURCHASE_CUE.search(ctx_txt) else 0
        if score_loss > score_buy:
            role = "fraud_loss"
        elif score_buy > score_loss:
            role = "product_price"
        else:
            role = "other"
        classified.append(
            {
                "value": item["value"],
                "role": role,
                "loss_cue": bool(score_loss),
                "purchase_cue": bool(score_buy),
                "context": ctx_txt,
            }
        )
    # Suggested fraud amount: highest loss-scored, else last amount if any loss cue in text
    fraud = next((c["value"] for c in classified if c["role"] == "fraud_loss"), None)
    if fraud is None and len(classified) >= 2 and _LOSS_CUE.search(transcript):
        fraud = classified[-1]["value"]
    return {
        "competing_amounts": classified,
        "suggested_fraud_loss_amount": fraud,
        "ambiguous": fraud is None and len(classified) >= 2,
    }


def tool_resolve_amount_reference(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    transcript = str(ctx.get("transcript") or "")
    current = ctx.get("current_public") or {}
    fl = current.get("financial_loss") or {}
    known = fl.get("amount_per_transaction")
    if known is None:
        known = fl.get("amount")
    count = fl.get("transaction_count")
    refers = bool(_REF_RE.search(transcript))
    new_digits = tool_list_amounts({}, ctx).get("amounts") or []
    return {
        "reference_detected": refers,
        "known_amount": known,
        "known_transaction_count": count,
        "resolved_amount": float(known) if refers and known is not None and not new_digits else None,
        "note": "Use known_amount only when victim refers to prior amount without stating a new number.",
    }


def tool_get_known_financial(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    current = ctx.get("current_public") or {}
    fl = current.get("financial_loss") or {}
    tx = current.get("transaction") or {}
    return {
        "financial_loss": {
            "occurred": fl.get("occurred"),
            "amount": fl.get("amount"),
            "amount_per_transaction": fl.get("amount_per_transaction"),
            "transaction_count": fl.get("transaction_count"),
            "total_amount": fl.get("total_amount"),
            "amount_confirmed": fl.get("amount_confirmed"),
        },
        "transaction": {
            "method": tx.get("method"),
            "bank": tx.get("bank"),
            "payment_platform": tx.get("payment_platform"),
        },
        "read_only": True,
    }


_HANDLERS: dict[str, Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]] = {
    "list_amounts": tool_list_amounts,
    "classify_amount_roles": tool_classify_amount_roles,
    "resolve_amount_reference": tool_resolve_amount_reference,
    "get_known_financial": tool_get_known_financial,
}


def run_semantic_tool(name: str, args: dict[str, Any] | None, ctx: dict[str, Any]) -> SemanticToolResult:
    if name not in ALLOWED_SEMANTIC_TOOLS:
        log_event("SEMANTIC_TOOL", "rejected", tool=name)
        return SemanticToolResult(False, name, {}, error="tool_not_allowed")
    handler = _HANDLERS.get(name)
    if handler is None:
        return SemanticToolResult(False, name, {}, error="no_handler")
    try:
        data = handler(args or {}, ctx)
        if not isinstance(data, dict):
            return SemanticToolResult(False, name, {}, error="invalid_result")
        log_event("SEMANTIC_TOOL", "ok", tool=name)
        return SemanticToolResult(True, name, data)
    except Exception as exc:  # noqa: BLE001
        log_event("SEMANTIC_TOOL", "error", tool=name, error=str(exc)[:120])
        return SemanticToolResult(False, name, {}, error="execution_failed")


def _seed_observations(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """Deterministic first observations so the loop is useful even if LLM skips tools."""
    obs: list[dict[str, Any]] = []
    listed = run_semantic_tool("list_amounts", {}, ctx)
    if listed.ok:
        obs.append({"tool": "list_amounts", "result": listed.data})
    if (listed.data.get("count") or 0) >= 2:
        classified = run_semantic_tool("classify_amount_roles", {}, ctx)
        if classified.ok:
            obs.append({"tool": "classify_amount_roles", "result": classified.data})
    if _REF_RE.search(str(ctx.get("transcript") or "")):
        ref = run_semantic_tool("resolve_amount_reference", {}, ctx)
        if ref.ok:
            obs.append({"tool": "resolve_amount_reference", "result": ref.data})
    return obs


def _finish_from_observations(
    transcript: str,
    observations: list[dict[str, Any]],
    llm_finish: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build a situation JSON grounded in tool observations (+ optional LLM finish)."""
    out: dict[str, Any] = {
        "situation_summary": "",
        "financial_loss_occurred": None,
        "amount_per_transaction": None,
        "transaction_count": None,
        "competing_amounts": [],
        "method": None,
        "fraud_category": None,
        "how_contacted": None,
        "confidence": 0.55,
    }
    if isinstance(llm_finish, dict):
        for k in out:
            if k in llm_finish and llm_finish[k] not in (None, "", []):
                out[k] = llm_finish[k]

    suggested = None
    competing: list[dict[str, Any]] = []
    for step in observations:
        res = step.get("result") or {}
        if step.get("tool") == "classify_amount_roles":
            competing = list(res.get("competing_amounts") or [])
            suggested = res.get("suggested_fraud_loss_amount")
        if step.get("tool") == "resolve_amount_reference" and res.get("resolved_amount") is not None:
            suggested = res.get("resolved_amount")
            out["financial_loss_occurred"] = True
            out["amount_from_reference"] = True
            out["confidence"] = max(float(out.get("confidence") or 0), 0.7)

    if competing:
        out["competing_amounts"] = [
            {"value": c.get("value"), "role": c.get("role")} for c in competing if isinstance(c, dict)
        ]
    if suggested is not None:
        out["amount_per_transaction"] = suggested
        out["financial_loss_occurred"] = True
        out["confidence"] = max(float(out.get("confidence") or 0), 0.75)
    if not out.get("situation_summary"):
        if suggested is not None:
            out["situation_summary"] = f"Fraud loss amount identified as {int(suggested)} from narrative."
        else:
            out["situation_summary"] = "Victim described a cyber-fraud incident."
    # Ground amounts to transcript digits / known resolution
    return out


async def semantic_tool_loop(
    transcript: str,
    current_public: dict[str, Any],
    *,
    recent_context: str = "",
    last_field: str | None = None,
) -> tuple[dict[str, Any] | None, ToolLoopTrace]:
    """Constrained think→tool→observe→finish loop. Returns situation dict or None."""
    settings = get_settings()
    trace = ToolLoopTrace()
    if not settings.llm_configured or not settings.semantic_tool_loop_enabled:
        return None, trace

    ctx = {
        "transcript": transcript,
        "current_public": current_public,
        "recent_context": recent_context,
        "last_field": last_field,
    }
    observations = _seed_observations(ctx)
    trace.observations = list(observations)

    max_steps = max(1, min(int(settings.semantic_tool_loop_max_steps), 5))
    tools_called: set[str] = {str(o.get("tool")) for o in observations}

    for step_i in range(max_steps):
        payload = {
            "transcript": transcript,
            "last_field_asked": last_field,
            "recent_context": recent_context,
            "observations": observations[-6:],
            "allowed_tools": sorted(ALLOWED_SEMANTIC_TOOLS),
            "tools_already_called": sorted(tools_called),
            "instruction": (
                "Either call one read-only tool OR finish with the situation JSON. "
                "Prefer finish when observations already identify fraud_loss amount. "
                "Never invent amounts. Never choose workflow/next_phase."
            ),
        }
        data = await complete_json(SEMANTIC_TOOL_LOOP_SYSTEM, json.dumps(payload, ensure_ascii=False))
        if not isinstance(data, dict):
            break

        action = str(data.get("action") or data.get("type") or "").lower().strip()
        trace.steps.append({"step": step_i, "raw_action": action, "keys": list(data.keys())[:12]})

        if action in {"finish", "done", "answer"} or "situation_summary" in data or "amount_per_transaction" in data:
            # Treat as finish payload (some models skip action=finish).
            finish_body = data.get("result") if isinstance(data.get("result"), dict) else data
            if action in {"call_tool", "tool"} and data.get("tool"):
                pass  # fall through to tool call
            else:
                finished = _finish_from_observations(transcript, observations, finish_body)
                log_event("SEMANTIC_TOOL", "loop_finish", steps=step_i + 1, tools=list(tools_called))
                return finished, trace

        if action in {"call_tool", "tool"} or data.get("tool"):
            tool_name = str(data.get("tool") or "")
            args = data.get("args") if isinstance(data.get("args"), dict) else {}
            if tool_name in tools_called and tool_name != "get_known_financial":
                # Avoid infinite re-calls of the same inspect tool.
                finished = _finish_from_observations(transcript, observations, None)
                return finished, trace
            result = run_semantic_tool(tool_name, args, ctx)
            tools_called.add(tool_name)
            obs = {"tool": tool_name, "ok": result.ok, "result": result.data, "error": result.error}
            observations.append(obs)
            trace.observations.append(obs)
            continue

        # Unknown shape → finish from what we have
        break

    finished = _finish_from_observations(transcript, observations, None)
    log_event("SEMANTIC_TOOL", "loop_exhausted", tools=list(tools_called))
    return finished, trace


def should_run_tool_loop(transcript: str, last_field: str | None = None) -> bool:
    """Gate: multi-amount, references, or long narrative."""
    t = (transcript or "").strip()
    if len(t) < 12:
        return False
    amounts = []
    for m in _DIGIT_RE.finditer(t):
        try:
            v = float(m.group(1))
        except ValueError:
            continue
        if 100 <= v <= 100_000_000 and v not in amounts:
            amounts.append(v)
    if len(amounts) >= 2:
        return True
    if _REF_RE.search(t):
        return True
    if len(t) > 60 and last_field in {
        "financial_loss.occurred",
        "financial_loss.amount",
        "incident.description",
        None,
    }:
        return True
    return False
