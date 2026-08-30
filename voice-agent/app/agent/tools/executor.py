"""Controlled tool executor — workflow/actions only; never LLM-direct."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any

from app.agent.state import ConversationPhase
from app.agent.tools import REGISTRY
from app.monitoring.logging import log_event
from app.monitoring.trace import current_trace


@dataclass
class ToolResult:
    ok: bool
    name: str
    data: dict[str, Any]
    error: str | None = None


class ToolExecutor:
    def __init__(self, registry=REGISTRY) -> None:
        self.registry = registry

    async def execute(
        self,
        name: str,
        args: dict[str, Any],
        *,
        phase: ConversationPhase,
        state: Any,
        authorized: bool = True,
        reason: str | None = None,
    ) -> ToolResult:
        t0 = time.perf_counter()
        tr = current_trace()
        spec = self.registry.get(name)
        if spec is None:
            log_event("TOOL", "rejected_unknown", tool=name)
            if tr:
                tr.record_tool(name=name, reason=reason, latency_ms=(time.perf_counter() - t0) * 1000, status="rejected_unknown")
            return ToolResult(False, name, {}, error="unknown_tool")
        if not authorized:
            log_event("TOOL", "rejected_auth", tool=name)
            if tr:
                tr.record_tool(name=name, reason=reason, latency_ms=(time.perf_counter() - t0) * 1000, status="rejected_auth")
            return ToolResult(False, name, {}, error="unauthorized")
        if phase not in spec.allowed_phases:
            log_event("TOOL", "rejected_phase", tool=name, phase=phase.value)
            if tr:
                tr.record_tool(name=name, reason=reason, latency_ms=(time.perf_counter() - t0) * 1000, status="rejected_phase")
            return ToolResult(False, name, {}, error="phase_not_allowed")
        if not isinstance(args, dict):
            return ToolResult(False, name, {}, error="invalid_args")
        allowed_keys = set((spec.input_schema.get("properties") or {}).keys())
        cleaned = {k: v for k, v in args.items() if k in allowed_keys} if allowed_keys else dict(args)
        handler = self.registry.handler(name)
        if handler is None:
            return ToolResult(False, name, {}, error="no_handler")
        try:
            result = handler(cleaned, state)
            if asyncio.iscoroutine(result):
                data = await asyncio.wait_for(result, timeout=spec.timeout_seconds)
            else:
                data = result
            if not isinstance(data, dict):
                return ToolResult(False, name, {}, error="invalid_result")
            ms = (time.perf_counter() - t0) * 1000
            log_event("TOOL", "executed", tool=name, ok=True)
            if tr:
                tr.record_tool(name=name, reason=reason or "planner", latency_ms=ms, status="success")
            return ToolResult(True, name, data)
        except asyncio.TimeoutError:
            log_event("TOOL", "timeout", tool=name)
            if tr:
                tr.record_tool(
                    name=name,
                    reason=reason,
                    latency_ms=(time.perf_counter() - t0) * 1000,
                    status="timeout",
                    error="timeout",
                )
            return ToolResult(False, name, {}, error="timeout")
        except Exception as exc:  # noqa: BLE001 — isolate tool failures
            log_event("TOOL", "error", tool=name, error=str(exc)[:160])
            if tr:
                tr.record_tool(
                    name=name,
                    reason=reason,
                    latency_ms=(time.perf_counter() - t0) * 1000,
                    status="error",
                    error=str(exc)[:160],
                )
            return ToolResult(False, name, {}, error="execution_failed")


EXECUTOR = ToolExecutor()
