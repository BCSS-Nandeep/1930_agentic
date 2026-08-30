"""Architecture X-ray: correlated per-turn traces for the 1930 voice agent.

Non-blocking in-memory ring buffer + JSON log lines. Does not change agent logic.
"""

from __future__ import annotations

import json
import logging
import re
import time
import traceback
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterator

from app.agent.safety import mask_secrets

log = logging.getLogger("cyb.trace")

_PHONE_RE = re.compile(r"\b(?:\+?91[\s-]?)?[6-9]\d{9}\b")
_UTR_RE = re.compile(r"\b(?:UTR|RRN|Ref)[:\s#]*[A-Za-z0-9]{8,}\b", re.I)
_AADHAAR_RE = re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b")
_ACCOUNT_RE = re.compile(r"\b\d{9,18}\b")

_current: ContextVar["TurnTrace | None"] = ContextVar("turn_trace", default=None)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _settings():
    from app.config import get_settings

    return get_settings()


def trace_enabled() -> bool:
    s = _settings()
    return bool(getattr(s, "trace_logging_enabled", True))


def redaction_on() -> bool:
    s = _settings()
    return bool(getattr(s, "trace_redaction", True))


def redact_text(text: str | None, *, keep_amounts: bool = True) -> str:
    """Mask secrets / identity. Amounts kept for financial X-ray unless fully locked down."""
    if text is None:
        return ""
    out = mask_secrets(str(text))
    if not redaction_on():
        return out[:500]
    out = _PHONE_RE.sub("[REDACTED-PHONE]", out)
    out = _UTR_RE.sub("[REDACTED-UTR]", out)
    out = _AADHAAR_RE.sub("[REDACTED-ID]", out)
    # Avoid wiping short amounts (4–6 digit money) — only long account-like digit runs.
    if not keep_amounts:
        out = _ACCOUNT_RE.sub("[REDACTED-NUM]", out)
    return out[:400]


def redact_obj(value: Any, *, depth: int = 0) -> Any:
    if depth > 4:
        return "[…]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        out = {}
        for k, v in list(value.items())[:40]:
            key = str(k).lower()
            if any(s in key for s in ("otp", "pin", "cvv", "password", "token", "auth", "aadhaar", "account")):
                out[k] = "[REDACTED]"
            elif key in {"utr", "transaction_id", "upi_id", "phone", "email"}:
                out[k] = "[REDACTED]" if v not in (None, "", False) else v
            else:
                out[k] = redact_obj(v, depth=depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [redact_obj(v, depth=depth + 1) for v in list(value)[:30]]
    return redact_text(str(value))


def financial_xray_summary(fl: dict[str, Any] | None) -> dict[str, Any]:
    """Compact finance view for diagnosing multi-leg total errors."""
    if not fl:
        return {}
    legs = fl.get("debit_legs") or []
    summary: dict[str, Any] = {}
    if legs:
        summary["legs"] = [
            {"amount": leg.get("amount"), "count": leg.get("count")}
            for leg in legs
            if isinstance(leg, dict)
        ]
        try:
            summary["computed_total"] = sum(
                float(leg.get("amount") or 0) * int(leg.get("count") or 1) for leg in legs if isinstance(leg, dict)
            )
        except (TypeError, ValueError):
            pass
    for k in ("amount", "amount_per_transaction", "transaction_count", "total_amount", "occurred"):
        if fl.get(k) is not None:
            summary[k] = fl.get(k)
    return summary


@dataclass
class StageEvent:
    component: str
    event: str
    ts: str = field(default_factory=_utcnow)
    latency_ms: float | None = None
    status: str = "success"
    decision: str | None = None
    input_summary: Any = None
    output_summary: Any = None
    phase: str | None = None
    previous_phase: str | None = None
    next_phase: str | None = None
    error: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, *, trace_id: str, session_id: str, call_id: str, turn_id: int) -> dict[str, Any]:
        payload = {
            "trace_id": trace_id,
            "session_id": session_id,
            "call_id": call_id,
            "turn_id": turn_id,
            "component": self.component,
            "event": self.event,
            "timestamp": self.ts,
            "latency_ms": self.latency_ms,
            "status": self.status,
            "decision": self.decision,
            "input_summary": redact_obj(self.input_summary),
            "output_summary": redact_obj(self.output_summary),
            "phase": self.phase,
            "previous_phase": self.previous_phase,
            "next_phase": self.next_phase,
            "error": self.error,
        }
        if self.extra:
            payload.update(redact_obj(self.extra))
        return payload


@dataclass
class TurnTrace:
    trace_id: str
    session_id: str
    call_id: str
    turn_id: int
    started_mono: float = field(default_factory=time.perf_counter)
    previous_phase: str | None = None
    current_phase: str | None = None
    next_phase: str | None = None
    stages: list[StageEvent] = field(default_factory=list)
    llm_calls: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    facts_before: dict[str, Any] = field(default_factory=dict)
    facts_after: dict[str, Any] = field(default_factory=dict)
    fact_changes: list[dict[str, Any]] = field(default_factory=list)
    user_text_summary: str = ""
    final_reply_summary: str = ""
    agent_action: str | None = None
    intent: str | None = None
    missing_fields: list[str] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    e2e_voice_ms: float | None = None
    speech_ended_mono: float | None = None
    first_audio_mono: float | None = None

    def emit(self, stage: StageEvent) -> None:
        self.stages.append(stage)
        if not trace_enabled():
            return
        try:
            log.info(json.dumps(stage.to_dict(
                trace_id=self.trace_id,
                session_id=self.session_id,
                call_id=self.call_id,
                turn_id=self.turn_id,
            ), ensure_ascii=False, default=str))
        except Exception:  # noqa: BLE001 — never break voice path
            pass

    @contextmanager
    def stage(
        self,
        component: str,
        *,
        event: str = "completed",
        input_summary: Any = None,
        phase: str | None = None,
    ) -> Iterator[dict[str, Any]]:
        bag: dict[str, Any] = {
            "decision": None,
            "output_summary": None,
            "status": "success",
            "error": None,
            "extra": {},
            "next_phase": None,
        }
        t0 = time.perf_counter()
        self.emit(
            StageEvent(
                component=component,
                event="started",
                input_summary=input_summary,
                phase=phase or self.current_phase,
                previous_phase=self.previous_phase,
            )
        )
        try:
            yield bag
        except Exception as exc:
            bag["status"] = "error"
            bag["error"] = f"{type(exc).__name__}: {exc}"[:240]
            self.record_error(component, exc)
            raise
        finally:
            ms = round((time.perf_counter() - t0) * 1000, 1)
            self.emit(
                StageEvent(
                    component=component,
                    event=event if bag["status"] == "success" else "failed",
                    latency_ms=ms,
                    status=bag["status"],
                    decision=bag.get("decision"),
                    input_summary=input_summary,
                    output_summary=bag.get("output_summary"),
                    phase=phase or self.current_phase,
                    previous_phase=self.previous_phase,
                    next_phase=bag.get("next_phase") or self.next_phase,
                    error=bag.get("error"),
                    extra=bag.get("extra") or {},
                )
            )
            from app.monitoring.metrics import metrics

            metrics.observe_stage(component, ms)

    def record_llm(
        self,
        *,
        purpose: str,
        model: str,
        provider: str,
        latency_ms: float,
        status: str = "success",
        temperature: float | None = None,
        prompt_version: str | None = None,
        schema: str | None = None,
        validation: str | None = None,
        retry_count: int = 0,
        context_chars: int | None = None,
        error: str | None = None,
    ) -> None:
        entry = {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "call_id": self.call_id,
            "turn_id": self.turn_id,
            "component": "llm",
            "event": "call",
            "timestamp": _utcnow(),
            "purpose": purpose,
            "model": model,
            "provider": provider,
            "latency_ms": round(latency_ms, 1),
            "status": status,
            "temperature": temperature,
            "prompt_version": prompt_version,
            "structured_schema": schema,
            "validation_result": validation,
            "retry_count": retry_count,
            "context_chars": context_chars,
            "error": error,
        }
        self.llm_calls.append(entry)
        if trace_enabled():
            try:
                log.info(json.dumps(entry, ensure_ascii=False, default=str))
            except Exception:  # noqa: BLE001
                pass

    def record_tool(
        self,
        *,
        name: str,
        reason: str | None,
        latency_ms: float,
        status: str,
        error: str | None = None,
        agent_action: str | None = None,
    ) -> None:
        entry = {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "call_id": self.call_id,
            "turn_id": self.turn_id,
            "component": "tool_executor",
            "event": "call",
            "timestamp": _utcnow(),
            "tool": name,
            "arguments": "[REDACTED]",
            "result_summary": "[REDACTED]",
            "reason": reason,
            "agent_action": agent_action or self.agent_action,
            "latency_ms": round(latency_ms, 1),
            "status": status,
            "error": error,
        }
        self.tool_calls.append(entry)
        if trace_enabled():
            try:
                log.info(json.dumps(entry, ensure_ascii=False, default=str))
            except Exception:  # noqa: BLE001
                pass

    def record_error(self, component: str, exc: BaseException) -> None:
        entry = {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "call_id": self.call_id,
            "turn_id": self.turn_id,
            "component": component,
            "event": "exception",
            "timestamp": _utcnow(),
            "exception_type": type(exc).__name__,
            "error_message": redact_text(str(exc))[:240],
            "stack_trace": traceback.format_exc()[-1500:],
            "phase": self.current_phase,
            "previous_action": self.agent_action,
        }
        self.errors.append(entry)
        if trace_enabled():
            try:
                log.error(json.dumps(entry, ensure_ascii=False, default=str))
            except Exception:  # noqa: BLE001
                pass

    def set_fact_diff(self, before: dict[str, Any], after: dict[str, Any]) -> None:
        self.facts_before = financial_xray_summary(before.get("financial_loss") if before else {}) or redact_obj(before)
        self.facts_after = financial_xray_summary(after.get("financial_loss") if after else {}) or redact_obj(after)
        changes: list[dict[str, Any]] = []
        keys = set(before.keys()) | set(after.keys())
        for k in sorted(keys):
            if k.startswith("_"):
                continue
            b, a = before.get(k), after.get(k)
            if b != a:
                changes.append({"field": k, "before": redact_obj(b), "after": redact_obj(a)})
        # Always include financial legs change visibility
        bf = before.get("financial_loss") if isinstance(before.get("financial_loss"), dict) else {}
        af = after.get("financial_loss") if isinstance(after.get("financial_loss"), dict) else {}
        if financial_xray_summary(bf) != financial_xray_summary(af):
            changes.append(
                {
                    "field": "financial_loss.xray",
                    "before": financial_xray_summary(bf),
                    "after": financial_xray_summary(af),
                }
            )
        self.fact_changes = changes

    def total_ms(self) -> float:
        return round((time.perf_counter() - self.started_mono) * 1000, 1)

    def latency_breakdown(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for s in self.stages:
            if s.event in {"completed", "failed"} and s.latency_ms is not None:
                out[s.component] = out.get(s.component, 0.0) + float(s.latency_ms)
        out["total_turn_ms"] = self.total_ms()
        if self.e2e_voice_ms is not None:
            out["e2e_voice_ms"] = round(self.e2e_voice_ms, 1)
        return out

    def timeline_text(self) -> str:
        lines = [
            f"TRACE {self.trace_id}",
            f"session={self.session_id} call={self.call_id} turn={self.turn_id}",
            f"phase: {self.previous_phase} → {self.current_phase} → {self.next_phase}",
            f"intent={self.intent} action={self.agent_action}",
            "",
            f"USER: {self.user_text_summary}",
            "",
        ]
        for s in self.stages:
            if s.event == "started":
                continue
            ms = f"{s.latency_ms:.0f}ms" if s.latency_ms is not None else "—"
            lines.append(f"{s.component:<28} {ms:>8}  {s.status}  {s.decision or ''}")
            if s.component in {"semantic_understanding", "critic", "finance"} and s.output_summary:
                lines.append(f"  └─ {json.dumps(s.output_summary, ensure_ascii=False, default=str)[:200]}")
        lines.append("─" * 40)
        for k, v in self.latency_breakdown().items():
            lines.append(f"{k:<28} {v:>8.0f}ms")
        if self.fact_changes:
            lines.append("")
            lines.append("FACT CHANGES:")
            for ch in self.fact_changes[:12]:
                lines.append(f"  {ch.get('field')}: {ch.get('before')} → {ch.get('after')}")
        lines.append("")
        lines.append(f"FINAL: {self.final_reply_summary}")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "call_id": self.call_id,
            "turn_id": self.turn_id,
            "previous_phase": self.previous_phase,
            "current_phase": self.current_phase,
            "next_phase": self.next_phase,
            "intent": self.intent,
            "agent_action": self.agent_action,
            "missing_fields": self.missing_fields[:16],
            "user_text_summary": self.user_text_summary,
            "final_reply_summary": self.final_reply_summary,
            "facts_before": self.facts_before,
            "facts_after": self.facts_after,
            "fact_changes": self.fact_changes,
            "stages": [
                s.to_dict(
                    trace_id=self.trace_id,
                    session_id=self.session_id,
                    call_id=self.call_id,
                    turn_id=self.turn_id,
                )
                for s in self.stages
                if s.event != "started"
            ],
            "llm_calls": self.llm_calls,
            "tool_calls": self.tool_calls,
            "errors": self.errors,
            "latency": self.latency_breakdown(),
            "timeline": self.timeline_text(),
        }


class TraceStore:
    """In-memory ring buffer — no Redis/Kafka required."""

    def __init__(self, max_turns: int = 200) -> None:
        self.max_turns = max_turns
        self._by_trace: dict[str, TurnTrace] = {}
        self._by_session: dict[str, list[str]] = {}
        self._order: list[str] = []

    def put(self, trace: TurnTrace) -> None:
        tid = trace.trace_id
        if tid in self._by_trace:
            return
        self._by_trace[tid] = trace
        self._order.append(tid)
        self._by_session.setdefault(trace.session_id, []).append(tid)
        while len(self._order) > self.max_turns:
            old = self._order.pop(0)
            gone = self._by_trace.pop(old, None)
            if gone:
                lst = self._by_session.get(gone.session_id) or []
                self._by_session[gone.session_id] = [x for x in lst if x != old]

    def get(self, trace_id: str) -> TurnTrace | None:
        return self._by_trace.get(trace_id)

    def for_session(self, session_id: str) -> list[TurnTrace]:
        return [self._by_trace[t] for t in self._by_session.get(session_id, []) if t in self._by_trace]


TRACE_STORE = TraceStore()


def current_trace() -> TurnTrace | None:
    return _current.get()


def bind_trace(trace: TurnTrace | None):
    """Rebind turn trace (needed when LangGraph runs nodes in a new Context)."""
    return _current.set(trace)


def begin_turn(
    *,
    session_id: str,
    call_id: str,
    turn_id: int,
    phase: str | None = None,
    previous_phase: str | None = None,
    user_text: str = "",
    facts_before: dict[str, Any] | None = None,
) -> TurnTrace:
    trace = TurnTrace(
        trace_id=uuid.uuid4().hex[:16],
        session_id=session_id,
        call_id=call_id,
        turn_id=turn_id,
        previous_phase=previous_phase,
        current_phase=phase,
        user_text_summary=redact_text(user_text),
        facts_before=financial_xray_summary((facts_before or {}).get("financial_loss"))
        if facts_before
        else redact_obj(facts_before or {}),
    )
    if isinstance(facts_before, dict) and "financial_loss" not in (facts_before or {}):
        # dump_public shape
        pass
    _current.set(trace)
    if trace_enabled():
        trace.emit(
            StageEvent(
                component="turn",
                event="started",
                phase=phase,
                previous_phase=previous_phase,
                input_summary={"user": redact_text(user_text)},
            )
        )
    return trace


def end_turn(
    trace: TurnTrace,
    *,
    reply: str = "",
    phase: str | None = None,
    action: str | None = None,
    facts_after: dict[str, Any] | None = None,
) -> TurnTrace:
    trace.final_reply_summary = redact_text(reply)
    if phase:
        trace.next_phase = phase
        trace.current_phase = phase
    if action:
        trace.agent_action = action
    if facts_after is not None:
        public = facts_after
        fl = public.get("financial_loss") if isinstance(public, dict) else None
        trace.facts_after = financial_xray_summary(fl) if isinstance(fl, dict) else redact_obj(public)
        # Build change list from before/after xray if available
        if trace.facts_before != trace.facts_after:
            trace.fact_changes.append(
                {"field": "financial_loss.xray", "before": trace.facts_before, "after": trace.facts_after}
            )
    total = trace.total_ms()
    trace.emit(
        StageEvent(
            component="turn",
            event="completed",
            latency_ms=total,
            decision=trace.agent_action,
            output_summary={"reply": redact_text(reply), "finance": trace.facts_after},
            phase=trace.current_phase,
            previous_phase=trace.previous_phase,
            next_phase=trace.next_phase,
            extra={"latency": trace.latency_breakdown()},
        )
    )
    from app.monitoring.metrics import metrics

    metrics.observe_turn(total)
    if trace.e2e_voice_ms is not None:
        metrics.observe_e2e_voice(trace.e2e_voice_ms)
    TRACE_STORE.put(trace)
    _current.set(None)
    return trace


def mark_speech_ended() -> None:
    tr = current_trace()
    if tr:
        tr.speech_ended_mono = time.perf_counter()


def mark_first_audio() -> None:
    tr = current_trace()
    if tr and tr.speech_ended_mono is not None and tr.first_audio_mono is None:
        tr.first_audio_mono = time.perf_counter()
        tr.e2e_voice_ms = (tr.first_audio_mono - tr.speech_ended_mono) * 1000
    elif tr and tr.first_audio_mono is None:
        # Chat path: treat turn start → first "audio" (reply ready) as proxy
        tr.first_audio_mono = time.perf_counter()
        tr.e2e_voice_ms = (tr.first_audio_mono - tr.started_mono) * 1000
