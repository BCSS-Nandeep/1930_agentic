"""Semantic understanding + critic — the language brain of Hybrid B.

Workflow still owns decisions and arithmetic. This module only:
  UNDERSTAND (what the victim meant)
  CRITICIZE (does the proposed patch match the narrative)

Inspired by production planner-executor + critic patterns: mission-critical
planning stays deterministic; LLM roles handle language intelligence under
guardrails. See research: planner-executor for SLA-critical flows, critic/verifier
to stop monolithic agents from committing wrong facts.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.config import get_settings
from app.llm.client import complete_json
from app.llm.prompts import CRITIC_SYSTEM, SEMANTIC_UNDERSTAND_SYSTEM
from app.monitoring.logging import log_event

_DIGIT_RE = re.compile(r"(?<![A-Za-z0-9@.])([0-9]{3,7})(?![A-Za-z0-9@])")

# Keys the semantic brain may override heuristics on (language meaning).
SEMANTIC_OVERRIDE_KEYS = frozenset(
    {
        "financial_loss.occurred",
        "financial_loss.amount",
        "financial_loss.amount_per_transaction",
        "financial_loss.transaction_count",
        "financial_loss.approximate",
        "incident.fraud_category",
        "incident.how_contacted",
        "incident.date",
        "incident.time",
        "transaction.method",
        "transaction.bank",
        "transaction.payment_platform",
        "victim.name",
    }
)


@dataclass
class SituationModel:
    """Trusted structured understanding of one utterance — not a workflow decision."""

    situation_summary: str = ""
    confidence: float = 0.0
    patch: dict[str, Any] = field(default_factory=dict)
    competing_amounts: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    tool_trace: list[dict[str, Any]] = field(default_factory=list)


def amounts_in_text(text: str) -> list[float]:
    found: list[float] = []
    for m in _DIGIT_RE.finditer(text or ""):
        try:
            v = float(m.group(1))
        except ValueError:
            continue
        if 100 <= v <= 100_000_000:
            found.append(v)
    # de-dupe preserving order
    out: list[float] = []
    for v in found:
        if v not in out:
            out.append(v)
    return out


def needs_semantic_brain(text: str, last_field: str | None = None) -> bool:
    """When True, LLM understanding should lead (heuristics only fill gaps)."""
    t = (text or "").strip()
    if len(t) < 8:
        return False
    if len(amounts_in_text(t)) >= 2:
        return True
    if len(t) > 40:
        return True
    # Narrative slot answers that rules routinely misread
    if last_field in {
        "financial_loss.occurred",
        "financial_loss.amount",
        "incident.description",
        None,
    } and len(t) > 16:
        return True
    return False


def _amount_grounded(value: Any, text: str) -> bool:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return False
    spoken = amounts_in_text(text)
    return any(abs(num - a) < 0.51 for a in spoken) or (
        abs(num - int(num)) < 0.01 and str(int(num)) in re.sub(r"[^\d]", "", text)
    )


def situation_to_patch(data: dict[str, Any], transcript: str) -> dict[str, Any]:
    """Map semantic JSON → dotted grievance patch. Never invent amounts."""
    patch: dict[str, Any] = {}
    if not isinstance(data, dict):
        return patch

    occurred = data.get("financial_loss_occurred")
    if isinstance(occurred, bool):
        patch["financial_loss.occurred"] = occurred

    amt = data.get("amount_per_transaction")
    if amt is None:
        amt = data.get("fraud_loss_amount")
    if amt is None and isinstance(data.get("financial_loss"), dict):
        amt = data["financial_loss"].get("amount")
    if amt is not None and (
        _amount_grounded(amt, transcript) or data.get("amount_from_reference") is True
    ):
        patch["financial_loss.amount"] = float(amt)
        patch["financial_loss.occurred"] = True
        patch["financial_loss.currency"] = "INR"

    count = data.get("transaction_count")
    if count is not None:
        try:
            n = int(count)
            if 1 <= n <= 20:
                patch["financial_loss.transaction_count"] = n
        except (TypeError, ValueError):
            pass

    method = data.get("method") or data.get("transaction.method")
    if isinstance(method, str) and method.strip():
        patch["transaction.method"] = method.strip()[:64]

    cat = data.get("fraud_category") or data.get("incident.fraud_category")
    if isinstance(cat, str) and cat.strip():
        patch["incident.fraud_category"] = cat.strip().upper().replace(" ", "_")

    how = data.get("how_contacted") or data.get("incident.how_contacted")
    if isinstance(how, str) and how.strip():
        patch["incident.how_contacted"] = how.strip()[:64]

    # Prefer explicit competing_amounts role=fraud_loss when present.
    competing = data.get("competing_amounts")
    if isinstance(competing, list):
        for item in competing:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").lower()
            if role in {"fraud_loss", "loss", "debit", "deduction", "kat"}:
                val = item.get("value")
                if val is not None and _amount_grounded(val, transcript):
                    patch["financial_loss.amount"] = float(val)
                    patch["financial_loss.occurred"] = True
                    patch["financial_loss.currency"] = "INR"
                    break
    return patch


async def semantic_understand(
    transcript: str,
    current_public: dict[str, Any],
    *,
    recent_context: str = "",
    last_field: str | None = None,
) -> SituationModel:
    settings = get_settings()
    if not settings.llm_configured or not settings.semantic_agent_enabled:
        return SituationModel()

    data: dict[str, Any] | None = None
    tool_trace: list[dict[str, Any]] = []

    from app.agent.semantic_tools import semantic_tool_loop, should_run_tool_loop

    if should_run_tool_loop(transcript, last_field):
        loop_data, trace = await semantic_tool_loop(
            transcript,
            current_public,
            recent_context=recent_context,
            last_field=last_field,
        )
        tool_trace = list(trace.steps) + [{"observations": trace.observations}]
        if isinstance(loop_data, dict) and loop_data:
            data = loop_data

    if not data or (
        data.get("amount_per_transaction") is None
        and data.get("financial_loss_occurred") is None
        and not data.get("competing_amounts")
    ):
        payload = {
            "transcript": transcript,
            "last_field_asked": last_field,
            "current_known": current_public,
            "recent_context": recent_context,
            "tool_observations": (tool_trace[-1].get("observations") if tool_trace else []),
            "task": (
                "Understand meaning. Distinguish product/order prices from fraud debit amounts. "
                "If multiple amounts appear, mark each in competing_amounts with role "
                "product_price|fraud_loss|other. Set amount_per_transaction to the fraud loss only."
            ),
        }
        shot = await complete_json(SEMANTIC_UNDERSTAND_SYSTEM, json.dumps(payload, ensure_ascii=False))
        if isinstance(shot, dict):
            if data:
                for k, v in shot.items():
                    if k not in data or data[k] in (None, "", [], {}):
                        data[k] = v
                if shot.get("amount_per_transaction") is not None and data.get("amount_per_transaction") is None:
                    data["amount_per_transaction"] = shot["amount_per_transaction"]
            else:
                data = shot

    if not isinstance(data, dict):
        return SituationModel(tool_trace=tool_trace)

    conf = 0.0
    try:
        conf = float(data.get("confidence") or 0.0)
    except (TypeError, ValueError):
        conf = 0.0

    model = SituationModel(
        situation_summary=str(data.get("situation_summary") or "")[:240],
        confidence=conf,
        competing_amounts=list(data.get("competing_amounts") or [])
        if isinstance(data.get("competing_amounts"), list)
        else [],
        raw=data,
        patch=situation_to_patch(data, transcript),
        tool_trace=tool_trace,
    )
    log_event(
        "SEMANTIC",
        "understood",
        confidence=conf,
        summary=model.situation_summary[:80],
        patch_keys=list(model.patch.keys()),
        tool_steps=len(tool_trace),
    )
    return model


async def critic_financial_patch(transcript: str, proposed: dict[str, Any]) -> dict[str, Any]:
    """Verifier role: reject/correct wrong financial amount before state commit."""
    settings = get_settings()
    amounts = amounts_in_text(transcript)
    proposed_amt = proposed.get("financial_loss.amount")

    # Fast deterministic critic when 2+ amounts and heuristic likely grabbed purchase price.
    if len(amounts) >= 2 and proposed_amt is not None:
        try:
            p = float(proposed_amt)
        except (TypeError, ValueError):
            p = None
        if p is not None and p in amounts:
            # Prefer amount near loss cues if another amount exists.
            from app.agent.extraction import LOSS_AMOUNT_CUE_RE, PURCHASE_AMOUNT_CUE_RE

            scored: list[tuple[float, int]] = []
            for m in _DIGIT_RE.finditer(transcript):
                try:
                    val = float(m.group(1))
                except ValueError:
                    continue
                left = max(0, m.start() - 40)
                right = min(len(transcript), m.end() + 40)
                ctx = transcript[left:right]
                score = 0
                if LOSS_AMOUNT_CUE_RE.search(ctx):
                    score += 5
                if PURCHASE_AMOUNT_CUE_RE.search(ctx):
                    score -= 4
                scored.append((val, score))
            if scored:
                best_val, best_score = max(scored, key=lambda x: (x[1], x[0]))
                cur_score = next((s for v, s in scored if abs(v - p) < 0.51), -99)
                if best_score > cur_score and abs(best_val - p) > 0.51:
                    log_event("CRITIC", "corrected_deterministic", from_amt=p, to_amt=best_val)
                    out = dict(proposed)
                    out["financial_loss.amount"] = best_val
                    out["financial_loss.occurred"] = True
                    return out

    if not settings.llm_configured or not settings.extraction_critic_enabled:
        return proposed
    if proposed_amt is None or len(amounts) < 2:
        return proposed

    payload = {
        "transcript": transcript,
        "proposed_amount": proposed_amt,
        "amounts_mentioned": amounts,
        "task": (
            "Is proposed_amount the fraud debit/loss, or a product/order price? "
            "Return JSON: {\"ok\": true|false, \"corrected_amount\": number|null, \"reason\": \"...\"}. "
            "corrected_amount must be one of amounts_mentioned. Never invent."
        ),
    }
    data = await complete_json(CRITIC_SYSTEM, json.dumps(payload, ensure_ascii=False))
    if not isinstance(data, dict):
        return proposed
    if data.get("ok") is True:
        return proposed
    corrected = data.get("corrected_amount")
    if corrected is None or not _amount_grounded(corrected, transcript):
        return proposed
    out = dict(proposed)
    out["financial_loss.amount"] = float(corrected)
    out["financial_loss.occurred"] = True
    log_event("CRITIC", "corrected_llm", from_amt=proposed_amt, to_amt=corrected, reason=str(data.get("reason") or "")[:80])
    return out


def merge_semantic_over_heuristic(
    heuristic: dict[str, Any],
    semantic: SituationModel,
    *,
    force_financial: bool = False,
) -> dict[str, Any]:
    """LLM semantic meaning wins on override keys when confident / multi-amount narrative."""
    merged = dict(heuristic)
    if semantic.confidence < 0.35 and not force_financial and not semantic.patch:
        return merged
    for key, value in semantic.patch.items():
        if key not in SEMANTIC_OVERRIDE_KEYS:
            continue
        if value in (None, "", [], {}):
            continue
        # Semantic brain overrides heuristic for these keys (rules no longer block meaning).
        if force_financial or key.startswith("financial_loss.") or semantic.confidence >= 0.45:
            merged[key] = value
        elif key not in merged or merged[key] in (None, "", [], {}, False):
            merged[key] = value
    return merged
