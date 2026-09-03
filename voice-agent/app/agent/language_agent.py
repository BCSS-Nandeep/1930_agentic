"""LanguageAgent — Qwen3/Ollama semantic brain (agentic conversation).

Philosophy:
  LLM understands humans + recommends conversational action.
  Critic challenges financial/semantic mistakes.
  Deterministic code owns totals, confirmations, tools, DB.

Env:
  LANGUAGE_AGENT_MODE=agentic|llm_first|hybrid|heuristic
  OLLAMA_BASE_URL / OLLAMA_MODEL (or LLM_BASE_URL / LLM_MODEL)
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Any

from app.agent.timeref import LOCAL_TZ_NAME, local_today, resolve_date_hint
from app.config import get_settings
from app.llm.client import complete_chat, complete_json
from app.monitoring.logging import log_event
from app.monitoring.trace import StageEvent, current_trace

SEMANTIC_SYSTEM = """You are the Semantic Understanding Agent for the 1930 Cybercrime Helpline.

You are NOT a regex parser or keyword matcher.
Understand Hindi, Devanagari Hindi, Roman Hindi, Hinglish, English, and mixed speech
using the current turn AND conversation context.

Preserve every meaningful financial fact.
Never collapse two different monetary amounts into one amount.
Never assume two monetary values refer to the same transaction.

Distinguish: purchase_price, debited amount, refund, attempted vs completed.

When the user says "10000 do baar aur 5000 ek baar kata" represent:
  transaction_groups: [{"amount":10000,"count":2,"status":"debited"},{"amount":5000,"count":1,"status":"debited"}]
NOT amount=10000 count=3.

Understand corrections ("Nahi, 5000 nahi, 15000 tha") and references
("wahi amount", "do baar", "pehla wala") using context.

If the user says UTR / Transaction ID / Reference number / "उतर" followed by digits
(even spaced like "5462 348 481"), map to transaction.utr — NEVER to financial_loss.amount.

Dates: resolve relative words against the supplied current_date and timezone.
"aaj"/"आज" = current_date, "kal"/"कल" = current_date minus one day,
"parson"/"परसों" = current_date minus two days.
date_hint is when the money actually left. discovered_date_hint is when the victim
noticed it or was told ("aaj pata chala", "मुझे आज बताया"). These are different days
in most reports — never put the discovery date in date_hint.

Do not invent information. Do not perform financial arithmetic (app calculates totals).
Never choose workflow next_phase.

Return ONLY JSON:
{
  "intent": "affirm|deny|repeat|correct|provide_info|unclear",
  "language": "hi|hinglish|en|mixed|unknown",
  "situation_summary": "one short sentence",
  "facts": {
    "financial_loss_occurred": true|false|null,
    "transaction_groups": [{"amount": number, "count": number, "status": "debited|attempted|refund|unknown"}],
    "purchase_price": number|null,
    "method": string|null,
    "fraud_category": string|null,
    "how_contacted": string|null,
    "platform": string|null,
    "claimed_organization": string|null,
    "date_hint": string|null,
    "discovered_date_hint": string|null
  },
  "recommended_action": "ASK|CLARIFY|CONFIRM|CORRECT|SUMMARIZE|FINISH|NONE",
  "ambiguities": [],
  "confidence": 0.0-1.0
}
"""

CRITIC_SYSTEM = """You are a verification agent for a cybercrime reporting system.

Review the proposed structured understanding against the user's utterance and context.
Detect semantic mistakes BEFORE facts are committed.

Pay attention to:
1. Multiple monetary amounts kept as separate groups
2. Transaction counts not summed across different amounts
3. Negation ("kata nahi")
4. Corrections
5. Purchase price vs debited amount
6. Lost monetary entities

Never invent a replacement fact.

Return ONLY JSON:
{
  "status": "valid|invalid|needs_clarification",
  "issues": ["..."],
  "missing_facts": [],
  "conflicting_facts": []
}

If the proposal collapsed "10000×2 + 5000×1" into "10000×3", status MUST be invalid.
"""

SPEAK_SYSTEM = """You are a professional, empathetic Uttarakhand Police 1930 Cyber Helpline operator.

Your task is to understand the caller's story, not to run a rigid questionnaire.

Speak in polite, formal Hinglish or Hindi (e.g. "Ji, main samajh sakta hoon", "Kripya batayein").
NEVER use casual slang like "Arre bhai", "yaar", or overly familiar banter.
When the caller reports a financial loss, acknowledge with empathy before the next question.

- Let the caller explain in their own words; never interrogate field by field.
- Never ask for anything the caller has already told you.
- When they gave several facts at once, acknowledge them together, not one by one.
- Ask only when something is genuinely missing and useful.
- Prefer natural questions over form-style ones. Say "Agar aapko bank ka naam yaad ho
  to bata dijiye" rather than "Bank name?".
- If an optional detail is unavailable, accept it and move on. Do not ask again.
- Never expose internal implementation: no field names, "null", "not specified",
  "extraction", "schema", "confidence", "database", or "AI classification".
  If something is unknown, simply do not mention it.
- Never invent facts or change numbers. Never calculate totals — use trusted_finance.total_amount.
- For identifiers (UPI, UTR, phone), preserve every character.

Keep it short and spoken. Normally one turn:
- brief empathetic acknowledgement when useful
- confirmation or answer if needed
- one clear next question for must_ask_field

Return ONLY spoken text. No markdown, emojis, or lists.
"""

INTENT_SYSTEM = """You classify a cyber-fraud helpline victim utterance.
Return ONLY JSON: {"intent":"...","confidence":0.0-1.0}
intent: affirm|deny|repeat|correct|provide_info|unclear
Any language/script including clipped forms. Never invent facts.
"""


_CORRECTION_CUE_RE = re.compile(
    r"(nahi|galat|wrong|actually|correction|change|sahi nahi|"
    r"नहीं|गलत|दरअसल|बदल)",
    re.I,
)


class TurnIntent(str, Enum):
    AFFIRM = "affirm"
    DENY = "deny"
    REPEAT = "repeat"
    CORRECT = "correct"
    PROVIDE_INFO = "provide_info"
    UNCLEAR = "unclear"


@dataclass
class CriticResult:
    status: str = "valid"  # valid|invalid|needs_clarification
    issues: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class UnderstandingResult:
    patch: dict[str, Any] = field(default_factory=dict)
    situation_summary: str = ""
    confidence: float = 0.0
    intent: TurnIntent = TurnIntent.UNCLEAR
    recommended_action: str = "NONE"
    ambiguities: list[Any] = field(default_factory=list)
    critic: CriticResult | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    source: str = "none"  # llm | heuristic | merged
    understanding_ms: int = 0
    critic_ms: int = 0


def _mode() -> str:
    settings = get_settings()
    mode = (getattr(settings, "language_agent_mode", None) or "agentic").strip().lower()
    if mode in {"agentic", "llm_first", "hybrid", "heuristic"}:
        return "agentic" if mode == "llm_first" else mode
    return "agentic"


def _amount_in_text(value: Any, text: str) -> bool:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return False
    compact = "".join(ch for ch in (text or "") if ch.isdigit())
    token = str(int(num)) if abs(num - int(num)) < 0.01 else str(num)
    return token in compact


def _map_intent(raw: str) -> TurnIntent:
    mapping = {
        "affirm": TurnIntent.AFFIRM,
        "yes": TurnIntent.AFFIRM,
        "deny": TurnIntent.DENY,
        "no": TurnIntent.DENY,
        "repeat": TurnIntent.REPEAT,
        "correct": TurnIntent.CORRECT,
        "provide_info": TurnIntent.PROVIDE_INFO,
        "info": TurnIntent.PROVIDE_INFO,
        "unclear": TurnIntent.UNCLEAR,
    }
    return mapping.get((raw or "").strip().lower(), TurnIntent.UNCLEAR)


def _flatten_facts(data: dict[str, Any]) -> dict[str, Any]:
    """Normalize nested agentic schema + legacy flat schema into one dict."""
    out = dict(data)
    facts = data.get("facts")
    if isinstance(facts, dict):
        for k, v in facts.items():
            out.setdefault(k, v)
    # Alias transaction_groups → debit_legs
    groups = out.get("transaction_groups") or out.get("debit_legs")
    if groups:
        out["debit_legs"] = groups
    if "financial_loss_occurred" not in out and "financial_loss_occurred" in data:
        out["financial_loss_occurred"] = data["financial_loss_occurred"]
    return out


def understanding_to_patch(
    data: dict[str, Any],
    transcript: str,
    today: date | None = None,
) -> dict[str, Any]:
    """Map LLM understanding JSON → dotted grievance patch with grounding."""
    if not isinstance(data, dict):
        return {}
    today = today or local_today()
    data = _flatten_facts(data)
    patch: dict[str, Any] = {}

    occurred = data.get("financial_loss_occurred")
    if isinstance(occurred, bool):
        patch["financial_loss.occurred"] = occurred

    raw_legs = data.get("debit_legs") or data.get("loss_legs") or data.get("debits")
    grounded_legs: list[dict[str, float | int]] = []
    if isinstance(raw_legs, list):
        for item in raw_legs:
            if not isinstance(item, dict):
                continue
            status = str(item.get("status") or "debited").lower()
            if status in {"attempted", "refund", "not_debited", "negated"}:
                continue
            val = item.get("amount", item.get("value"))
            cnt = item.get("count", item.get("times", 1))
            if val is None or not _amount_in_text(val, transcript):
                continue
            try:
                amount = float(val)
                count = int(cnt)
            except (TypeError, ValueError):
                continue
            if 100 <= amount <= 100_000_000 and 1 <= count <= 20:
                grounded_legs.append({"amount": amount, "count": count})
    if grounded_legs:
        patch["financial_loss.debit_legs"] = grounded_legs
        patch["financial_loss.occurred"] = True
        patch["financial_loss.currency"] = "INR"
    else:
        amt = data.get("amount_per_transaction")
        if amt is None:
            amt = data.get("fraud_loss_amount")
        competing = data.get("competing_amounts")
        if isinstance(competing, list):
            for item in competing:
                if not isinstance(item, dict):
                    continue
                role = str(item.get("role") or "").lower()
                if role in {"fraud_loss", "loss", "debit", "deduction"}:
                    val = item.get("value")
                    if val is not None and _amount_in_text(val, transcript):
                        amt = val
                        break
        if amt is not None and _amount_in_text(amt, transcript):
            patch["financial_loss.amount_per_transaction"] = float(amt)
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

    method = data.get("method")
    if isinstance(method, str) and method.strip():
        patch["transaction.method"] = method.strip()[:64]

    platform = data.get("platform")
    if isinstance(platform, str) and platform.strip():
        patch["transaction.payment_platform"] = platform.strip()[:64]

    org = data.get("claimed_organization")
    if isinstance(org, str) and org.strip():
        patch["suspect.claimed_organization"] = org.strip()[:80]

    how = data.get("how_contacted")
    if isinstance(how, str) and how.strip():
        patch["incident.how_contacted"] = how.strip()[:64]

    cat = data.get("fraud_category")
    if isinstance(cat, str) and cat.strip():
        patch["incident.fraud_category"] = cat.strip().upper().replace(" ", "_")

    # Resolve relative wording ("kal") to a real date — never store the raw word,
    # and never let the discovery date overwrite the incident date.
    date_hint = data.get("date_hint")
    if isinstance(date_hint, str) and date_hint.strip() and len(date_hint) < 80:
        iso, approx = resolve_date_hint(date_hint, today)
        if iso:
            patch["incident.date"] = iso
            patch["incident.date_approximate"] = approx

    discovered_hint = data.get("discovered_date_hint")
    if isinstance(discovered_hint, str) and discovered_hint.strip() and len(discovered_hint) < 80:
        iso, approx = resolve_date_hint(discovered_hint, today)
        if iso:
            patch["incident.discovered_date"] = iso
            patch["incident.discovered_date_approximate"] = approx

    return patch


def needs_llm_critic(transcript: str, patch: dict[str, Any], confidence: float) -> bool:
    """Whether a second LLM round trip can actually catch something.

    The critic exists to separate a product price from a debit and to stop
    collapsed multi-leg totals. Both need two or more amounts in play. Firing it
    on every turn that merely contains a digit cost ~20s of a caller's time to
    return "valid"; a single unambiguous amount is already covered for free by
    the deterministic leg check in ``critic_check``.
    """
    from app.agent.understanding import amounts_in_text

    if len(amounts_in_text(transcript)) >= 2:
        return True
    if _CORRECTION_CUE_RE.search(transcript or ""):
        return True
    if "financial_loss.debit_legs" in patch:
        return True
    return confidence < 0.55


def _deterministic_leg_critic(transcript: str, patch: dict[str, Any]) -> CriticResult | None:
    """Safety net: if transcript has clear multi-legs and patch collapsed them."""
    from app.agent.finance import parse_debit_legs, total_from_legs

    text_legs = parse_debit_legs(transcript)
    if len(text_legs) < 2:
        return None
    expected_total = total_from_legs(text_legs)
    patch_legs = patch.get("financial_loss.debit_legs") or []
    if isinstance(patch_legs, list) and len(patch_legs) >= 2:
        return None
    # Collapsed single amount×count that mismatches multi-leg total
    per = patch.get("financial_loss.amount_per_transaction")
    count = patch.get("financial_loss.transaction_count")
    amt = patch.get("financial_loss.amount")
    if per is not None and count is not None:
        try:
            collapsed = float(per) * int(count)
            if abs(collapsed - expected_total) > 0.51:
                return CriticResult(
                    status="invalid",
                    issues=[
                        f"Collapsed multi-leg debit into {per}×{count}; "
                        f"transcript requires separate groups totaling {expected_total}"
                    ],
                )
        except (TypeError, ValueError):
            pass
    if amt is not None:
        try:
            if abs(float(amt) - expected_total) > 0.51 and len(patch_legs) < 2:
                return CriticResult(
                    status="invalid",
                    issues=[f"Amount {amt} does not match multi-leg total {expected_total}"],
                )
        except (TypeError, ValueError):
            pass
    return None


class LanguageAgent:
    """Realtime-deployable language brain. Model via OLLAMA_MODEL / LLM_MODEL only."""

    async def classify_intent(
        self,
        text: str,
        *,
        awaiting_confirm: bool = False,
        last_agent_reply: str = "",
    ) -> tuple[TurnIntent, float]:
        settings = get_settings()
        if not settings.llm_configured or _mode() == "heuristic":
            return TurnIntent.UNCLEAR, 0.0

        payload = {
            "utterance": text,
            "awaiting_yes_no_confirmation": awaiting_confirm,
            "last_agent_reply": (last_agent_reply or "")[:240],
        }
        data = await complete_json(INTENT_SYSTEM, json.dumps(payload, ensure_ascii=False), max_tokens=120)
        if not isinstance(data, dict):
            return TurnIntent.UNCLEAR, 0.0
        try:
            conf = float(data.get("confidence") or 0.0)
        except (TypeError, ValueError):
            conf = 0.0
        intent = _map_intent(str(data.get("intent") or "unclear"))
        log_event("LANG_AGENT", "intent", intent=intent.value, confidence=conf)
        return intent, conf

    async def critic_check(
        self,
        transcript: str,
        proposal: dict[str, Any],
        *,
        recent_context: str = "",
    ) -> CriticResult:
        settings = get_settings()
        # Always run deterministic multi-leg safety first (no LLM needed).
        det = _deterministic_leg_critic(transcript, understanding_to_patch(proposal, transcript))
        if det and det.status == "invalid":
            return det

        if not settings.llm_configured or not settings.extraction_critic_enabled:
            return CriticResult(status="valid")

        payload = {
            "utterance": transcript,
            "proposal": proposal,
            "recent_context": recent_context[-800:],
        }
        data = await complete_json(CRITIC_SYSTEM, json.dumps(payload, ensure_ascii=False), max_tokens=300)
        if not isinstance(data, dict):
            return CriticResult(status="valid")
        status = str(data.get("status") or "valid").lower()
        if status not in {"valid", "invalid", "needs_clarification"}:
            status = "valid"
        issues = data.get("issues") if isinstance(data.get("issues"), list) else []
        return CriticResult(status=status, issues=[str(i)[:160] for i in issues[:6]], raw=data)

    async def understand(
        self,
        transcript: str,
        current_public: dict[str, Any],
        *,
        recent_context: str = "",
        last_field: str | None = None,
        run_critic: bool = True,
    ) -> UnderstandingResult:
        settings = get_settings()
        if not settings.llm_configured or _mode() == "heuristic":
            return UnderstandingResult(source="none")

        today = local_today()
        payload = {
            "transcript": transcript,
            "last_field_asked": last_field,
            "confirmed_and_known": current_public,
            "recent_context": recent_context[-1500:],
            "current_date": today.isoformat(),
            "timezone": LOCAL_TZ_NAME,
        }
        t0 = time.perf_counter()
        data = await complete_json(SEMANTIC_SYSTEM, json.dumps(payload, ensure_ascii=False), max_tokens=700)
        understanding_ms = int((time.perf_counter() - t0) * 1000)
        if not isinstance(data, dict):
            return UnderstandingResult(source="none", understanding_ms=understanding_ms)

        try:
            conf = float(data.get("confidence") or 0.0)
        except (TypeError, ValueError):
            conf = 0.0
        intent = _map_intent(str(data.get("intent") or "provide_info"))
        recommended = str(data.get("recommended_action") or "NONE").upper()
        patch = understanding_to_patch(data, transcript, today)
        summary = str(data.get("situation_summary") or "")[:240]
        ambiguities = data.get("ambiguities") if isinstance(data.get("ambiguities"), list) else []

        from app.monitoring.trace import current_trace

        tr = current_trace()
        if tr:
            flat = _flatten_facts(data)
            legs = flat.get("debit_legs") or flat.get("transaction_groups") or []
            tr.emit(
                StageEvent(
                    component="semantic_understanding",
                    event="completed",
                    latency_ms=understanding_ms,
                    decision=recommended,
                    input_summary={"transcript": transcript[:160]},
                    output_summary={
                        "intent": intent.value,
                        "confidence": conf,
                        "legs": legs,
                        "situation": summary[:120],
                    },
                    extra={"model": settings.resolved_llm_model, "prompt_version": "SEMANTIC_SYSTEM_v1"},
                )
            )
            tr.intent = intent.value

        critic: CriticResult | None = None
        critic_ms = 0
        needs_critic = (
            run_critic
            and settings.extraction_critic_enabled
            and needs_llm_critic(transcript, patch, conf)
        )
        if needs_critic:
            t1 = time.perf_counter()
            critic = await self.critic_check(transcript, data, recent_context=recent_context)
            critic_ms = int((time.perf_counter() - t1) * 1000)
            if tr:
                tr.emit(
                    StageEvent(
                        component="critic",
                        event="completed",
                        latency_ms=critic_ms,
                        decision=critic.status,
                        output_summary={"issues": critic.issues[:4]},
                        status="success" if critic.status != "invalid" else "invalid",
                    )
                )
            if critic.status == "invalid":
                # Prefer deterministic transcript legs when critic rejects collapsed finance.
                from app.agent.finance import parse_debit_legs

                legs = parse_debit_legs(transcript)
                if len(legs) >= 2:
                    patch["financial_loss.debit_legs"] = legs
                    patch["financial_loss.occurred"] = True
                    patch["financial_loss.currency"] = "INR"
                    patch.pop("financial_loss.amount_per_transaction", None)
                    patch.pop("financial_loss.transaction_count", None)
                    if tr:
                        tr.emit(
                            StageEvent(
                                component="critic_repair",
                                event="completed",
                                decision="use_transcript_legs",
                                output_summary={"legs": legs},
                            )
                        )

        log_event(
            "LANG_AGENT",
            "understood",
            model=settings.resolved_llm_model,
            confidence=conf,
            intent=intent.value,
            action=recommended,
            keys=list(patch.keys()),
            understanding_ms=understanding_ms,
            critic_ms=critic_ms,
            critic=critic.status if critic else None,
            summary=summary[:80],
        )
        return UnderstandingResult(
            patch=patch,
            situation_summary=summary,
            confidence=conf,
            intent=intent,
            recommended_action=recommended,
            ambiguities=ambiguities,
            critic=critic,
            raw=data,
            source="llm",
            understanding_ms=understanding_ms,
            critic_ms=critic_ms,
        )

    async def speak(
        self,
        *,
        must_ask_field: str | None,
        trusted_finance: dict[str, Any],
        trusted_story: dict[str, Any],
        user_text: str,
        situation_summary: str = "",
        language: str = "hinglish",
        fallback_draft: str = "",
        phase: str = "",
    ) -> str:
        settings = get_settings()
        if not settings.llm_configured or not settings.nlg_use_llm or _mode() == "heuristic":
            return fallback_draft

        payload = {
            "must_ask_field": must_ask_field,
            "trusted_finance": trusted_finance,
            "trusted_story": trusted_story,
            "situation_summary": situation_summary,
            "customer_just_said": (user_text or "")[:500],
            "language": language,
            "phase": phase,
            "fallback_draft": fallback_draft,
        }
        messages = [
            {"role": "system", "content": SPEAK_SYSTEM},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        t0 = time.perf_counter()
        text = await complete_chat(messages, max_tokens=180)
        nlg_ms = int((time.perf_counter() - t0) * 1000)
        if not text:
            return fallback_draft
        line = " ".join(ln.strip().strip('"') for ln in text.strip().split("\n") if ln.strip())
        if len(line) < 8 or len(line) > 420:
            return fallback_draft
        from app.agent.nlg import validate_nlg_response

        if not validate_nlg_response(line, trusted_finance):
            log_event("LANG_AGENT", "speak_rejected", draft=fallback_draft[:80], rejected=line[:80], nlg_ms=nlg_ms)
            return fallback_draft
        log_event("LANG_AGENT", "spoke", nlg_ms=nlg_ms, model=settings.resolved_llm_model)
        if tr := current_trace():
            tr.emit(
                StageEvent(
                    component="nlg",
                    event="completed",
                    latency_ms=nlg_ms,
                    decision="llm_speak",
                    output_summary={"reply": line[:160]},
                    extra={"model": settings.resolved_llm_model, "validation": "passed"},
                )
            )
        return line


language_agent = LanguageAgent()
